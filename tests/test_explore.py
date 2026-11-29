import math

import pytest


DECLARATION = {
    "columns": {
        "power": {"role": "feature", "type": "numeric"},
        "mass": {"role": "feature", "type": "integer"},
        "origin": {"role": "feature", "type": "category"},
        "group": {"role": "feature", "type": "category"},
        "period": {"role": "time", "type": "integer"},
        "target": {"role": "target", "type": "numeric"},
    },
    "target_column": "target",
    "memberships": {"public_check": 3},
}


def projected(rows, *, folds=None, target_allowed=False):
    from hypotrail.ml.tabular.explore import DevelopmentView

    calls = []

    def read(ids, columns):
        assert target_allowed or "target" not in columns
        calls.append((tuple(ids), tuple(columns)))
        return [{column: rows[key][column] for column in columns} for key in ids]

    return DevelopmentView(tuple(rows), folds or (1,) * len(rows), read), calls


def test_data_card_only_reads_the_seeded_development_sample_and_counts_one_look():
    from hypotrail.ml.tabular.explore import compute, sample_seed

    rows = {f"L{i}": dict(power=i, mass=2, origin="a", group="x", period=i, target=2 * i) for i in range(1, 15)}
    source, calls = projected(rows, target_allowed=True)
    seed = sample_seed("synthetic", "2030-01-01T00:00:00Z", "0" * 64)
    assert seed == "b3b399f8a9b315d0"
    result = compute("data_card", DECLARATION, source, seed=seed)

    ids = ("L3", "L4", "L6", "L7", "L8", "L10", "L13", "L14")
    assert calls == [(ids, ("target", "power", "mass", "origin", "group", "period"))]
    assert result["rows_read"] == 8 and result["reads_target"] is True
    sample = result["values"]["rows"]
    assert sample["target_shown"] and sample["n_rows"] == 8 and sample["seed"] == seed
    assert [(item["row_key"], item["values"]["target"]) for item in sample["items"]] == [
        (key, rows[key]["target"]) for key in ids
    ]


def test_split_uses_only_assignments_and_the_sealed_count():
    from hypotrail.ml.tabular.explore import compute

    source, calls = projected({f"L{i}": {} for i in range(4)}, folds=(1, 2, 1, 2))
    result = compute("split", DECLARATION, source)

    assert calls == [] and result["rows_read"] == 0 and result["reads_target"] is False
    assert result["values"] == {
        "n_rows": 4, "folds": 2, "fold_rows": [{"fold": 1, "n_rows": 2}, {"fold": 2, "n_rows": 2}],
        "public_check_rows": 3,
    }


def test_quality_counts_non_target_duplicates_missing_patterns_and_quantiles():
    from hypotrail.ml.tabular.explore import compute

    shared = dict(power=2, mass=1, origin="a", group="x", period=1)
    rows = {
        "L1": {**shared, "target": 11}, "L2": {**shared, "target": 20},
        "L3": {**shared, "power": 3, "mass": None, "origin": "b"},
        "L4": {**shared, "power": 9, "mass": None, "origin": None},
    }
    source, calls = projected(rows)
    result = compute("quality", DECLARATION, source)

    assert calls == [(tuple(rows), ("power", "mass", "origin", "group", "period"))]
    assert result["rows_read"] == 4 and result["reads_target"] is False
    values = result["values"]
    assert values["duplicates"]["n_rows"] == values["duplicates"]["n_groups"] == 1
    assert values["n_rows_with_missing"] == 2
    assert values["co_missing"] == [
        {"columns": ["mass"], "n_rows": 1, "share": 0.25},
        {"columns": ["mass", "origin"], "n_rows": 1, "share": 0.25},
    ]
    power = next(column for column in values["ranges"] if column["column"] == "power")
    assert power["quantiles"] == pytest.approx({"0.01": 2, "0.5": 2.5, "0.99": 8.82})
    assert power["skewness"] == pytest.approx(1.8871047289673084)
    mass = next(column for column in values["ranges"] if column["column"] == "mass")
    assert mass["skewness"] is None
    origin = next(column for column in values["cardinality"] if column["column"] == "origin")
    assert origin["rare"] == [{"value": "b", "n_rows": 1}, {"value": "a", "n_rows": 2}]


def test_distribution_ports_numeric_bins_and_skew_bins_without_reading_the_target():
    from hypotrail.ml.tabular.explore import compute

    sequence = (0, 0, 0, *range(1, 13), 200, None)
    rows = {f"L{i}": {"power": value} for i, value in enumerate(sequence)}
    source, calls = projected(rows)
    result = compute("distribution", DECLARATION, source, column="power")

    assert calls == [(tuple(rows), ("power",))]
    assert not result["reads_target"] and result["rows_read"] == 17
    values = result["values"]
    assert values["kind"] == "numeric" and values["n_missing"] == 1
    summary = values["numeric"]
    assert summary["median"] == 5.5 and summary["n_bins"] == 10
    assert summary["bins"][0] == {"low": 0, "high": 20, "n_rows": 15, "share": 15 / 17, "closed": "left"}
    assert summary["bins"][-1] == {"low": 180, "high": 200, "n_rows": 1, "share": 1 / 17, "closed": "both"}
    assert summary["zeros"] == {"n_rows": 3, "share": 3 / 17}
    assert summary["skewed"] is True
    assert [(part["low"], part["high"]) for part in summary["log_bins"]] == [
        (1, 3), (3, 10), (10, 30), (30, 100), (100, 200),
    ]


@pytest.mark.parametrize(("column", "sequence", "kind", "order"), [
    ("power", [4, 1, 4, None, 3], "discrete", [1, 3, 4]),
    ("origin", ["z", "a", "z", None, "b"], "categorical", ["z", "a", "b"]),
])
def test_distribution_orders_groups_and_counts_missing_separately(column, sequence, kind, order):
    from hypotrail.ml.tabular.explore import compute

    source, _ = projected({str(i): {column: value} for i, value in enumerate(sequence)})
    values = compute("distribution", DECLARATION, source, column=column)["values"]
    assert values["kind"] == kind and values["n_missing"] == 1
    assert [group["value"] for group in values["groups"]] == order
    assert math.fsum(group["share"] for group in values["groups"]) == pytest.approx(0.8)


def test_distribution_refuses_target_before_any_projection():
    from hypotrail.ml.tabular.explore import compute

    source, calls = projected({"L1": {}})
    with pytest.raises(ValueError, match="feature or time column"):
        compute("distribution", DECLARATION, source, column="target")
    assert calls == []


def test_correlation_ports_three_measures_and_excludes_time_and_target():
    from hypotrail.ml.tabular.explore import compute

    rows = {f"L{i}": dict(power=i, mass=-i, origin="a" if i < 6 else "b", group="x" if i < 6 else "y")
            for i in range(12)}
    source, calls = projected(rows)
    result = compute("correlation", DECLARATION, source)

    assert calls == [(tuple(rows), ("power", "mass", "origin", "group"))]
    assert result["reads_target"] is False and result["rows_read"] == 12
    values = result["values"]
    pairs = {(pair["a"], pair["b"]): pair for pair in values["pairs"]}
    for key, measure, value in ((("power", "mass"), "spearman", -1), (("power", "origin"), "eta", math.sqrt(108 / 143)),
                                (("origin", "group"), "cramers_v", 1)):
        assert pairs[key]["measure"] == measure and pairs[key]["flag"]
        assert pairs[key]["value"] == pytest.approx(value)
    assert set(values["order"]) == {"power", "mass", "origin", "group"}
    assert values["n_flagged"] == 6


def test_correlation_insufficient_numeric_pairs_have_no_association():
    from hypotrail.ml.tabular.explore import compute

    rows = {f"L{i}": dict(power=i, mass=-i if i < 9 else None, origin="a", group="x") for i in range(12)}
    source, _ = projected(rows)
    numeric_pair = compute("correlation", DECLARATION, source)["values"]["pairs"][0]
    assert numeric_pair == {
        "a": "power", "b": "mass", "measure": "spearman", "value": None, "n_rows": 9, "flag": False,
    }
