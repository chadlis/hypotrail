import csv
import io
import json
import math

import pytest
from _study_helpers import EXAMPLES, run_json
from test_tabular_init import initialize

from hypotrail.core import artifacts, attempts, canonical, explorations, revisions, study as layout, study_write, write_journal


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
    # The target is read for the eight sampled rows only; the structure reads every row without it.
    assert calls == [(ids, ("target", "power", "mass", "origin", "group", "period")),
                     (tuple(rows), ("power", "mass", "origin", "group", "period"))]
    assert result["rows_read"] == 8 and result["reads_target"] is True
    sample = result["values"]["rows"]
    assert sample["target_shown"] and sample["n_rows"] == 8 and sample["seed"] == seed
    assert [(item["row_key"], item["values"]["target"]) for item in sample["items"]] == [
        (key, rows[key]["target"]) for key in ids
    ]


def test_data_card_counts_the_repeated_groups_and_duplicates_of_every_development_row_without_the_target():
    from hypotrail.ml.tabular.explore import compute, sample_seed

    declaration = {**DECLARATION, "columns": {**DECLARATION["columns"], "group": {"role": "group_id", "type": "string"}}}
    names = ["a", "a", "b", "c", "c", "c", "d", "e", "f", "g"]
    rows = {f"L{i}": dict(power=i, mass=2, origin="x", group=name, period=1, target=i) for i, name in enumerate(names, 1)}
    # L11 repeats L1 on every column but the target; L12 repeats L2 on every feature only.
    rows["L11"] = {**rows["L1"], "target": 99}
    rows["L12"] = {**rows["L2"], "period": 2}
    source, calls = projected(rows, target_allowed=True)
    result = compute("data_card", declaration, source, seed=sample_seed("synthetic", "2030-01-01T00:00:00Z", "0" * 64))

    assert calls[1] == (tuple(rows), ("power", "mass", "origin", "group", "period"))
    assert result["values"]["structure"] == {
        "duplicates": {"rows": 1, "identical_feature_rows": 2},
        "groups": [{"column": "group", "groups": 7, "rows_in_repeated_groups": 7}],
    }
    assert compute("data_card", DECLARATION, source, seed="0" * 16)["values"]["structure"]["groups"] == []


def test_data_card_lists_the_development_rows_with_a_declared_special_value_without_the_target():
    from hypotrail.ml.tabular.explore import compute

    marked = {"role": "feature", "type": "numeric", "special_missing": {"value": "?", "meaning": "Missing value."}}
    declaration = {**DECLARATION, "columns": {**DECLARATION["columns"], "power": marked}}
    rows = {f"L{i}": dict(power=float(i), mass=2, origin="x", group="g", period=1, target=i) for i in range(1, 13)}
    # A special value is read as a missing cell and stays empty, as in the old Data view; a missing cell of an unmarked
    # column is not special.
    rows["L10"] = {**rows["L10"], "power": None}
    rows["L2"] = {**rows["L2"], "power": None}
    rows["L5"] = {**rows["L5"], "mass": None}
    source, _ = projected(rows, target_allowed=True)
    special = compute("data_card", declaration, source, seed="0" * 16)["values"]["special_rows"]

    assert special == {
        "columns": ["power", "mass", "origin", "group", "period"], "n_rows": 2,
        "items": [
            {"row_key": "L2", "values": {"power": None, "mass": 2, "origin": "x", "group": "g", "period": 1}},
            {"row_key": "L10", "values": {"power": None, "mass": 2, "origin": "x", "group": "g", "period": 1}},
        ],
    }
    assert compute("data_card", DECLARATION, source, seed="0" * 16)["values"]["special_rows"]["n_rows"] == 0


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


@pytest.mark.parametrize(("power", "declared", "bound", "outside"), [
    ((2, 3, 9), {"min": 3, "max": 8}, 26.64, 2),
    ((2, 3, 9), {"max": 9}, 26.64, 0),
    ((2, 3, 9), None, 26.64, None),
    ((-3, -2, 0), None, None, None),
    ((0, 0, 0), None, None, None),
    ((None, None, None), {"min": 1}, None, 0),
])
def test_quality_records_citable_preparation_numbers(power, declared, bound, outside):
    from hypotrail.ml.tabular.explore import compute

    columns = {name: {**column} for name, column in DECLARATION["columns"].items()}
    if declared is not None:
        columns["power"]["range"] = declared
    rows = {
        f"L{index}": dict(power=value, mass=1, origin="rare" if index == 1 else "usual", group="usual", period=1)
        for index, value in enumerate(power, 1)
    }
    source, calls = projected(rows)
    result = compute("quality", {**DECLARATION, "columns": columns}, source)

    assert calls == [(tuple(rows), ("power", "mass", "origin", "group", "period"))]
    assert result["reads_target"] is False
    quality = result["values"]
    assert quality["preparation_rules"] == {
        "missing_min_share": 0.05, "skew_log_min": 1, "extreme_tail_ratio": 3, "extreme_tail_quantile": 0.99,
    }
    power_range, = (item for item in quality["ranges"] if item["column"] == "power")
    assert power_range["extreme_tail_bound"] == (None if bound is None else pytest.approx(bound))
    assert power_range["n_outside"] == outside
    origin, = (item for item in quality["cardinality"] if item["column"] == "origin")
    assert origin["n_rare"] == len(origin["rare"]) == 2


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


def test_declared_missing_marker_keeps_the_old_structural_counts_and_distribution():
    from hypotrail.ml.tabular.explore import compute

    declaration = {
        **DECLARATION,
        "columns": {"power": {**DECLARATION["columns"]["power"], "special_missing": {"value": "?", "meaning": "Missing value."}}},
    }
    source, _ = projected({"L1": {"power": None}, "L2": {"power": 20.0}, "L3": {"power": None}})
    quality = compute("quality", declaration, source)["values"]
    assert quality["missing"][0]["n_missing"] == quality["ranges"][0]["n_special"] == 2
    distribution = compute("distribution", declaration, source, column="power")["values"]
    assert distribution["n_missing"] == 0
    assert distribution["special_values"] == [{"value": "?", "meaning": "Missing value.", "n_rows": 2, "share": 2 / 3}]
    assert distribution["question"] == "How are the values of power distributed among the training rows?"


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


@pytest.fixture
def exploration_study(tmp_path, monkeypatch, request):
    examples = tmp_path / "examples"
    workload = examples / "auto_mpg" / "workload.json"
    workload.parent.mkdir(parents=True)
    declared = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    declared.pop("split_order_column", None)
    if getattr(request, "param", False):
        declared["split_order_column"] = "model_year"
    membership = tmp_path / "assignment.csv"
    membership.write_bytes(("row_id,partition,fold\n" + "".join(
        f"L{item},dev,{1 + item % 2}\n" for item in range(1, 11)
    ) + "synthetic-final,public_check,\n").encode())
    declared["memberships"] = {
        "sha256": canonical.sha256_hex(membership.read_bytes()), "dev": 10, "public_check": 1, "folds": 2,
    }
    workload.write_text(json.dumps(declared), encoding="utf-8")
    monkeypatch.setattr(attempts, "now", lambda: "2030-01-01T00:00:00+00:00")
    study = tmp_path / "study"
    initialize((examples, workload, membership), study)

    exported = io.StringIO(newline="")
    writer = csv.DictWriter(exported, ["row_id", "fold", *declared["columns"]], lineterminator="\n")
    writer.writeheader()
    for item in range(1, 11):
        writer.writerow({
            "row_id": f"L{item}", "fold": 1 + item % 2, "mpg": f"{item}.5" if item != 3 else "BAD_TARGET",
            "cylinders": 4, "displacement": 100, "horsepower": item if item != 3 else "", "weight": 2000 + item,
            "acceleration": 10 + item, "model_year": 70 + 8 * (item % 2) + (item > 5),
            "origin": "1", "car_name": 'café, "synthetic"\ncar',
        })
    export = tmp_path / "export.csv"
    raw = exported.getvalue().encode().replace(b"BAD_TARGET", b"\xff")
    if getattr(request, "param", False):
        raw = raw.replace("café".encode(), b"caf\xff")
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_FILE", str(export))
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(export.read_bytes()))
    return study, export


def explore_cli(study, analysis, *, sequence, column=None, request_id=None):
    options = ("--column", column) if column is not None else ()
    return run_json(
        "explore", "--study", study, "--analysis", analysis, "--read-sequence", sequence,
        "--request-id", request_id or f"synthetic-{analysis}", *options,
    )


def study_bytes(study):
    return {file.relative_to(study): file.read_bytes() for file in study.rglob("*") if file.is_file()}


def test_cli_records_steps_one_four_and_seven_from_projected_development_cells(exploration_study, monkeypatch):
    study, export = exploration_study
    monkeypatch.setattr(attempts, "now", lambda: "2040-01-01T00:00:00+00:00")
    records = []
    identifiers = []
    for index, (analysis, column, count) in enumerate((
        ("data_card", None, 8), ("split", None, 0), ("quality", None, 10),
        ("distribution", "horsepower", 10), ("correlation", None, 10),
    )):
        code, payload, err = explore_cli(study, analysis, sequence=2 + 2 * index, column=column)
        assert code == 0, (payload, err)
        assert payload["ok"] and not payload["replayed"]
        receipt = payload["exploration"]
        assert receipt["analysis"] == analysis and receipt["rows_read"] == count
        assert receipt["reads_target"] is (analysis == "data_card")
        assert "values" not in receipt and "synthetic-final" not in json.dumps(payload) + err
        assert str(export) not in json.dumps(payload) + err
        record = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
        assert receipt["exploration_id"] == f"exploration-{canonical.digest(record)}"
        assert (record["analysis"], record["rows_read"], record["reads_target"]) == (analysis, count, analysis == "data_card")
        records.append(record)
        identifiers.append(receipt["exploration_id"])

    sample, split, quality, distribution, correlation = (record["values"] for record in records)
    assert sample["rows"]["seed"] == "64c090cb3470d574"
    assert sample["rows"]["columns"] == [
        "mpg", "cylinders", "displacement", "horsepower", "weight", "acceleration", "model_year", "origin", "car_name",
    ]
    assert [row["row_key"] for row in sample["rows"]["items"]] == ["L1", "L2", "L4", "L5", "L6", "L7", "L8", "L10"]
    assert sample["rows"]["items"][0]["values"]["car_name"] == 'café, "synthetic"\ncar'
    assert split == {"n_rows": 10, "folds": 2, "fold_rows": [{"fold": 1, "n_rows": 5}, {"fold": 2, "n_rows": 5}], "public_check_rows": 1}
    assert quality["n_rows"] == 10 and quality["target_read"] is False
    assert quality["preparation_rules"]["extreme_tail_quantile"] == 0.99
    horsepower, = (item for item in quality["ranges"] if item["column"] == "horsepower")
    assert horsepower["extreme_tail_bound"] == 3 * horsepower["quantiles"]["0.99"]
    for group in quality["cardinality"]:
        assert group["n_rare"] == len(group["rare"])
    assert distribution["column"] == "horsepower" and distribution["n_groups"] == 9
    assert distribution["special_values"] == [{"value": "?", "meaning": "Missing value.", "n_rows": 1, "share": 0.1}]
    assert correlation["n_flagged"] >= 1 and "mpg" not in correlation["order"]
    code, status, _ = run_json("status", "--study", study, "--since", "2")
    assert code == 0 and status["write_sequence"] == 12
    assert status["exposures"]["recorded_in_this_study"] == 0 and not status["attempts"]
    assert [entry["phase"] for entry in status["writes_since"]] == ["begin", "end"] * 5
    assert all(entry["command"] == "explore" for entry in status["writes_since"])
    assert [entry["written"] for entry in status["writes_since"][1::2]] == [
        [
            {"kind": "exploration", "id": identifier},
            {"kind": "target_look" if record["reads_target"] else "exploration_without_target", "id": identifier},
        ]
        for identifier, record in zip(identifiers, records, strict=True)
    ]


def test_cli_explore_refuses_private_membership_before_publishing_values(exploration_study, monkeypatch):
    study, export = exploration_study
    sentinel = b"private-test-value-sentinel"
    raw = export.read_bytes().replace(b"L3,2,", b"synthetic-final,2,").replace(b"\xff", sentinel)
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(raw))
    before = study_bytes(study)
    code, payload, err = explore_cli(study, "data_card", sequence=2)
    assert code != 0 and payload["error"]["code"] == "DATA_INTEGRITY"
    assert sentinel not in (json.dumps(payload) + err).encode()
    assert study_bytes(study) == before and all(sentinel not in content for content in before.values())


def test_cli_split_needs_no_export_and_stale_requests_refuse_before_reading_it(exploration_study):
    study, export = exploration_study
    export.unlink()
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code == 0, (payload, err)
    before = study_bytes(study)
    for analysis, sequence, fault in (("quality", 2, "STUDY_CHANGED"), ("quality", 4, "DATA_MISSING")):
        code, payload, err = explore_cli(study, analysis, sequence=sequence)
        assert code != 0 and payload["error"]["code"] == fault, (payload, err)
        assert study_bytes(study) == before


@pytest.mark.parametrize("exploration_study", [True], indirect=True)
def test_cli_temporal_split_records_each_fold_range_without_reading_targets(exploration_study, monkeypatch):
    study, export = exploration_study
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code == 0, (payload, err)
    receipt = payload["exploration"]
    assert receipt["rows_read"] == 10 and receipt["reads_target"] is False
    record = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
    assert record["development_sha256"] == canonical.sha256_hex(export.read_bytes())
    assert record["values"] == {
        "n_rows": 10, "folds": 2, "fold_rows": [{"fold": 1, "n_rows": 5}, {"fold": 2, "n_rows": 5}],
        "public_check_rows": 1, "order_column": "model_year",
        "fold_ranges": [{"fold": 1, "min": 70, "max": 71}, {"fold": 2, "min": 78, "max": 79}],
    }
    before = study_bytes(study)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", "1" * 64)
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code != 0 and payload["error"]["code"] == "REQUEST_CONFLICT", (payload, err)
    assert payload["error"]["details"]["differs"] == ["development_sha256"]
    assert study_bytes(study) == before


@pytest.mark.parametrize("exploration_study", [True], indirect=True)
def test_cli_temporal_split_refuses_wrong_membership_without_writing(exploration_study, monkeypatch):
    study, export = exploration_study
    sentinel = b"synthetic-private-time-sentinel"
    raw = export.read_bytes().replace(b"L3,2,", b"synthetic-final,2,").replace(b"\xff", sentinel)
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(raw))
    before = study_bytes(study)
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code != 0 and payload["error"]["code"] == "DATA_INTEGRITY", (payload, err)
    assert sentinel not in (json.dumps(payload) + err).encode()
    assert study_bytes(study) == before and all(sentinel not in content for content in before.values())


def test_cli_replays_the_same_analysis_and_refuses_request_reuse(exploration_study, monkeypatch):
    study, export = exploration_study
    raw = export.read_bytes().replace(b"\xff", b"3.5")
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(raw))
    code, first, err = explore_cli(study, "quality", sequence=2, request_id="same")
    assert code == 0, (first, err)
    export.unlink()
    before = study_bytes(study)
    code, repeated, err = explore_cli(study, "quality", sequence=2, request_id="same")
    assert code == 0 and repeated["replayed"], (repeated, err)
    assert repeated["exploration"] == first["exploration"] and study_bytes(study) == before
    code, conflict, err = explore_cli(study, "split", sequence=4, request_id="same")
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT", (conflict, err)
    export.write_bytes(raw)
    code, conflict, err = run_json(
        "run", "ml", "--study", study, "--config", "linear", "--partition", "dev",
        "--request-id", "same", "--read-sequence", "4",
    )
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT", (conflict, err)
    assert layout.attempt_ids(study) == [] and study_bytes(study) == before


STEP_NINE = (
    ("target_summary", None), ("special_values", None),
    ("mean_by", "cylinders"), ("mean_by", "displacement"), ("mean_by", "horsepower"),
    ("mean_by", "weight"), ("mean_by", "origin"), ("correlation", None),
    ("distribution", "cylinders"), ("distribution", "displacement"), ("distribution", "weight"),
    ("distribution", "origin"),
)


@pytest.fixture
def target_analysis_study(exploration_study, monkeypatch):
    study, export = exploration_study
    raw = export.read_bytes().replace(b"\xff", b"3.5")
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(raw))
    return study, export


def test_cli_step_nine_counts_each_look_and_replay_counts_once(target_analysis_study, monkeypatch):
    from hypotrail.ml.tabular import development

    study, export = target_analysis_study
    code, sample, err = explore_cli(study, "data_card", sequence=2)
    assert code == 0, (sample, err)
    receipts = []
    for index, (analysis, column) in enumerate(STEP_NINE):
        sequence = 4 + index * 2
        code, payload, err = explore_cli(study, analysis, sequence=sequence, column=column, request_id=f"step-9-{index}")
        assert code == 0, (payload, err)
        receipt = payload["exploration"]
        assert (receipt["analysis"], receipt["column"], receipt["reads_target"]) == (analysis, column, index < 7)
        assert "values" not in receipt and "synthetic-final" not in json.dumps(payload) + err
        receipts.append(receipt)
        before = study_bytes(study)
        with monkeypatch.context() as scope:
            def disallow_data(*args, **kwargs):
                pytest.fail("The journey ledger opened a data file")

            original_open = type(study).open

            def metadata_only(file, *args, **kwargs):
                # The ledger and "Since" may read an exploration's bounded metadata (T19d), never its values.
                handle = original_open(file, *args, **kwargs)
                if file.parent.name != "explorations":
                    return handle
                if kwargs.get("buffering") != 0:
                    handle.close()
                    disallow_data()
                with original_open(file, "rb") as whole:  # the test's own read, to know where the values start
                    values = whole.read().index(b',"values":') + len(b',"values":')

                class Header:
                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        handle.close()

                    def read(self, size):
                        if handle.tell() + size > values:
                            disallow_data()
                        return handle.read(size)

                return Header()

            scope.setattr(development, "project", disallow_data)
            scope.setattr(development, "assignments", disallow_data)
            scope.setattr(type(study), "open", metadata_only)
            scope.setattr(explorations, "verify_body", disallow_data)
            code, journey, err = run_json("journey", "--study", study, "--part", "path", "--since", sequence)
        assert code == 0, (journey, err)
        assert journey["write_sequence"] == sequence + 2 and len(journey["since"]) == 1  # one change per ended write (T19d)
        assert journey["ledger"]["target_looks"] == min(index + 2, 8)
        # T19d: each change names its analysis, read from the record's bounded metadata, and the data card's look is the sample.
        change, = journey["since"]
        assert (change["kind"], change["activity"], change["column"]) == ("result_added", f"eda.{analysis}", column)
        looks = next(line for line in journey["ledger"]["lines"] if line["id"] == "target_looks")
        assert looks == {"id": "target_looks", "eda": min(index + 1, 7), "sample": 1, "total": min(index + 2, 8)}
        assert study_bytes(study) == before

    target, specials, *rest = [canonical.loads(artifacts.read_verified(study, receipt["artifact"]))["values"] for receipt in receipts]
    assert target["mean"] == 6 and target["median"] == 6 and target["unit"] == "mpg"
    assert specials["special_values"][0]["column"] == "horsepower"
    assert specials["special_values"][0]["mean_target"] == 3.5
    assert rest[0]["groups"][0]["value"] == "4" and rest[0]["overall_mean"] == 6

    export.unlink()
    before = study_bytes(study)
    code, replay, err = explore_cli(study, "target_summary", sequence=4, request_id="step-9-0")
    assert code == 0 and replay["replayed"] and replay["exploration"] == receipts[0], (replay, err)
    _, journey, _ = run_json("journey", "--study", study, "--part", "path")
    assert journey["ledger"]["target_looks"] == 8 and study_bytes(study) == before
    _, status, _ = run_json("status", "--study", study)
    assert status["exposures"]["recorded_in_this_study"] == 0 and not status["attempts"]


@pytest.mark.parametrize(("ineligible", "differs"), (
    ("pin", ["development_sha256"]), ("revision", ["study_revision"]),
    ("analysis", ["analysis", "column"]), ("column", ["column"]), ("structural", ["analysis", "column"]),
    ("partition", None), ("header access", None), ("journal access", None), ("missing mark", None), ("orphaned end", None),
    ("reverse", ["analysis", "column"]), ("reverse wrong mark", None), ("reverse missing mark", None),
    ("extra written item", None), ("reordered written items", None),
))
def test_target_replay_refuses_ineligible_evidence_before_reading_its_body(target_analysis_study, monkeypatch, ineligible, differs):
    study, export = target_analysis_study
    recorded_analysis, recorded_column = ("quality", None) if ineligible == "structural" else ("mean_by", "horsepower")
    code, first, err = explore_cli(study, recorded_analysis, column=recorded_column, sequence=2, request_id="replay")
    assert code == 0, (first, err)
    record = study / first["exploration"]["artifact"]["path"]
    export.unlink()
    analysis, column = "mean_by", "horsepower"
    if ineligible == "pin":
        monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", "0" * 64)
    elif ineligible == "revision":
        earlier = study / revisions.revision_path(1)
        earlier.parent.mkdir(parents=True)
        spec = layout.read_spec(study)
        earlier.write_bytes(canonical.dumps(spec))
        (study / layout.STUDY_FILE).write_bytes(canonical.dumps({**spec, "revision_number": 2, "revision": "0" * 64}))
    elif ineligible == "analysis":
        analysis, column = "target_summary", None
    elif ineligible == "column":
        column = "weight"
    elif ineligible.startswith("reverse"):
        analysis, column = "quality", None
    elif ineligible in ("partition", "header access"):
        previous, invalid = (b'"partition":"dev"', b'"partition":"public_check"') if ineligible == "partition" else (
            b'"reads_target":true', b'"reads_target":false',
        )
        raw = record.read_bytes()
        assert previous in raw
        record.write_bytes(raw.replace(previous, invalid, 1))

    before = study_bytes(study)
    with monkeypatch.context() as scope:
        if ineligible == "orphaned end":
            journal = write_journal.entries(study)
            journal[-2] = {**journal[-2], "request_id": "another-request"}
            scope.setattr(write_journal, "entries", lambda _study: journal)
        elif ineligible in ("journal access", "missing mark", "reverse wrong mark", "reverse missing mark"):
            journal = write_journal.entries(study)
            marker = journal[-1]["written"].pop()
            assert marker["kind"] == study_write.TARGET_LOOK
            if ineligible in ("journal access", "reverse wrong mark"):
                journal[-1]["written"].append({**marker, "kind": study_write.EXPLORATION_WITHOUT_TARGET})
            scope.setattr(write_journal, "entries", lambda _study: journal)
        elif ineligible in ("extra written item", "reordered written items"):
            journal = write_journal.entries(study)
            if ineligible == "extra written item":
                journal[-1]["written"].append({"kind": "revision", "id": "synthetic-unrelated"})
            else:
                journal[-1]["written"].reverse()
            scope.setattr(write_journal, "entries", lambda _study: journal)
        read_bytes = type(record).read_bytes

        def guard(path):
            assert path != record, "An ineligible target exploration reached a full body read."
            return read_bytes(path)

        scope.setattr(type(record), "read_bytes", guard)
        code, refusal, err = explore_cli(study, analysis, column=column, sequence=2, request_id="replay")
    assert code != 0, (refusal, err)
    if differs is None:
        assert refusal["error"]["code"] == "ARTIFACT_INTEGRITY"
    else:
        assert refusal["error"]["code"] == "REQUEST_CONFLICT"
        assert refusal["error"]["details"]["differs"] == differs
    assert study_bytes(study) == before


@pytest.mark.parametrize("keep_pin", (False, True))
def test_target_replay_authenticates_a_matching_body_without_the_export(target_analysis_study, monkeypatch, keep_pin):
    study, export = target_analysis_study
    code, first, err = explore_cli(study, "target_summary", sequence=2)
    assert code == 0, (first, err)
    record = study / first["exploration"]["artifact"]["path"]
    export.unlink()
    if not keep_pin:
        monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    before = study_bytes(study)
    code, replay, err = explore_cli(study, "target_summary", sequence=2)
    assert code == 0 and replay["replayed"] and replay["exploration"] == first["exploration"], (replay, err)
    assert study_bytes(study) == before
    record.write_bytes(record.read_bytes() + b" ")
    code, refusal, err = explore_cli(study, "target_summary", sequence=2)
    assert code != 0 and refusal["error"]["code"] == "ARTIFACT_INTEGRITY", (refusal, err)
    assert write_journal.write_sequence(study) == 4


@pytest.mark.parametrize("analysis", ("data_card", "quality"))
def test_legacy_unmarked_exploration_receipts_still_replay(target_analysis_study, monkeypatch, analysis):
    from hypotrail.ml.tabular import explore

    study, export = target_analysis_study
    wrote = study_write.Write.wrote
    compute = explore.compute

    def compute_legacy(*args, **kwargs):
        result = compute(*args, **kwargs)
        values = result["values"]
        values.pop("preparation_rules")
        for column in values["ranges"]:
            del column["extreme_tail_bound"], column["n_outside"]
        for column in values["cardinality"]:
            del column["n_rare"]
        return result

    with monkeypatch.context() as scope:
        def write_without_access_marker(write, kind, identifier):
            if kind == study_write.EXPLORATION:
                wrote(write, kind, identifier)

        scope.setattr(study_write.Write, "wrote", write_without_access_marker)
        if analysis == "quality":
            scope.setattr(explore, "compute", compute_legacy)
        code, first, err = explore_cli(study, analysis, sequence=2)
    assert code == 0, (first, err)
    if analysis == "quality":
        record = canonical.loads(artifacts.read_verified(study, first["exploration"]["artifact"]))
        assert "preparation_rules" not in record["values"]
    export.unlink()
    before = study_bytes(study)
    code, replay, err = explore_cli(study, analysis, sequence=2)
    assert code == 0 and replay["replayed"] and replay["exploration"] == first["exploration"], (replay, err)
    assert study_bytes(study) == before


def test_journey_counts_legacy_explorations_from_a_bounded_header(exploration_study, monkeypatch):
    study, export = exploration_study
    wrote = study_write.Write.wrote
    with monkeypatch.context() as scope:
        scope.setattr(study_write.Write, "wrote", lambda write, kind, identifier: wrote(write, kind, identifier) if kind == "exploration" else None)
        for analysis, sequence in (("data_card", 2), ("quality", 4)):
            code, payload, err = explore_cli(study, analysis, sequence=sequence)
            assert code == 0, (payload, err)
    export.unlink()
    original_open = type(study).open

    def watch_legacy(file, *args, **kwargs):
        handle = original_open(file, *args, **kwargs)
        if file.parent.name != "explorations":
            return handle
        assert kwargs.get("buffering") == 0

        class Header:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                handle.close()

            def read(self, size):
                offset = handle.tell()
                assert 0 < size <= 32 and offset + size <= 37
                return handle.read(size)

        return Header()

    monkeypatch.setattr(type(study), "open", watch_legacy)
    code, journey, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and journey["ledger"]["target_looks"] == 1, (journey, err)


def test_journey_bounds_looks_to_the_captured_write_sequence(exploration_study, monkeypatch):
    study, _ = exploration_study
    code, payload, err = explore_cli(study, "data_card", sequence=2, request_id="first-sample")
    assert code == 0, (payload, err)
    captured = layout.record_names
    pending = True

    def snapshot(folder, directory):
        nonlocal pending
        names = captured(folder, directory)
        if pending and directory == write_journal.JOURNAL_DIR:
            pending = False
            code, payload, err = explore_cli(study, "data_card", sequence=4, request_id="later-sample")
            assert code == 0, (payload, err)
        return names

    monkeypatch.setattr(layout, "record_names", snapshot)
    code, journey, err = run_json("journey", "--study", study, "--part", "path", "--since", 2)
    assert code == 0 and journey["write_sequence"] == 4 and journey["ledger"]["target_looks"] == 1, (journey, err)
    assert [(entry["write_sequence"], entry["request_id"]) for entry in journey["since"]] == [(4, "first-sample")]
    code, journey, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and journey["write_sequence"] == 6 and journey["ledger"]["target_looks"] == 2, (journey, err)


def test_journey_ignores_incomplete_and_duplicate_target_look_marks(exploration_study):
    study, _ = exploration_study
    code, payload, err = explore_cli(study, "data_card", sequence=2)
    assert code == 0, (payload, err)
    identifier = payload["exploration"]["exploration_id"]
    with write_journal.writing(study, "explore", "duplicate") as writing:
        writing.begin()
        writing.wrote("exploration", identifier)
        writing.wrote("target_look", identifier)
    with pytest.raises(SystemExit), write_journal.writing(study, "explore", "unfinished") as writing:
        writing.begin()
        writing.wrote("exploration", "exploration-" + "1" * 64)
        writing.wrote("target_look", "exploration-" + "1" * 64)
        raise SystemExit
    code, journey, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and journey["write_sequence"] == 7 and journey["ledger"]["target_looks"] == 1, (journey, err)


def test_target_mean_by_replays_the_legacy_quantile_labels_intervals_and_shuffle_band():
    from hypotrail.ml.tabular.explore import compute

    declaration = {
        **DECLARATION, "target_unit": "mpg", "columns": {
            **DECLARATION["columns"], "power": {
                **DECLARATION["columns"]["power"], "unit": "synthetic units",
                "special_missing": {"value": "?", "meaning": "Missing value."},
            },
        },
    }
    rows = {f"L{i}": {"power": float(i) if i <= 15 else None, "target": float(3 * i)} for i in range(1, 18)}
    source, calls = projected(rows, target_allowed=True)
    result = compute("mean_by", declaration, source, column="power")
    assert calls == [(tuple(rows), ("target", "power"))] and result["reads_target"] is True
    values = result["values"]
    assert values["binning"] == "5 development quantile bins"
    assert [(group["value"], group["n_rows"], group["mean"]) for group in values["groups"]] == [
        ("1 to 3 synthetic units", 3, 6), ("4 to 6 synthetic units", 3, 15), ("7 to 9 synthetic units", 3, 24),
        ("10 to 12 synthetic units", 3, 33), ("13 to 15 synthetic units", 3, 42), ("? (special value)", 2, 49.5),
    ]
    assert values["groups"][0]["interval"]["method"] == "t"
    assert values["groups"][0]["interval"]["low"] == pytest.approx(-1.452413135158637)
    assert values["groups"][0]["null_band"] == {"low": 11, "high": 40}
    assert values["null_band"]["seed"] == 20261019 and values["null_band"]["shuffles"] == 19
    chart = values["null_band"]["chart"]
    assert (chart["observed"], chart["null_min"], chart["null_max"], chart["outside"]) == (43.5, 11.5, 34.5, True)


def test_cli_target_projection_refuses_non_development_membership_before_recording(target_analysis_study, monkeypatch):
    study, export = target_analysis_study
    sentinel = b"private-synthetic-target-sentinel"
    raw = export.read_bytes().replace(b"L3,2,", b"synthetic-final,2,").replace(b"3.5,", sentinel + b",")
    export.write_bytes(raw)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(raw))
    before = study_bytes(study)
    code, response, err = explore_cli(study, "target_summary", sequence=2)
    assert code != 0 and response["error"]["code"] == "DATA_INTEGRITY", (response, err)
    assert sentinel not in (json.dumps(response) + err).encode() and study_bytes(study) == before


def test_cli_target_artifacts_use_development_copy_and_preserve_values(target_analysis_study, monkeypatch):
    study, export = target_analysis_study
    with export.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fields, rows = reader.fieldnames, list(reader)
    for row in rows[::2]:
        row["origin"] = "the training rows"
    with export.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.DictWriter(destination, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(export.read_bytes()))
    results = []
    for sequence, analysis, column in ((2, "target_summary", None), (4, "special_values", None), (6, "mean_by", "origin")):
        code, payload, err = explore_cli(study, analysis, sequence=sequence, column=column)
        assert code == 0, (payload, err)
        results.append(canonical.loads(artifacts.read_verified(study, payload["exploration"]["artifact"]))["values"])
    summary, markers, means = results
    assert summary["question"] == "How is the target distributed among the development rows?"
    assert summary["note"] == "Distribution of the target on development rows, in its unit. The mean is what the baseline predicts for every row."
    assert markers["question"] == "How many development rows carry each special value, and how does the target look among them?"
    assert markers["note"] == "Counts on development rows. A missing-value marker is imputed by the model, with an indicator column for a numeric variable."
    assert means["note"] == "Mean target by group on development rows: associations, not effects of the variable."
    assert means["warnings"][1] == "origin = the development rows: only 5 development rows; its mean is too noisy to read on its own."
    assert "among the development rows 19 times" in means["null_band"]["note"]
    assert means["null_band"]["chart"]["statistic"] == "spread between the largest and the smallest group value among groups of at least 30 training rows"
    assert [(group["value"], group["mean"]) for group in means["groups"]] == [("1", 6.5), ("the training rows", 5.5)]
