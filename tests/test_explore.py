import csv
import io
import json
import math

import pytest
from _study_helpers import EXAMPLES, run_json
from test_tabular_init import initialize

from hypotrail.core import artifacts, attempts, canonical, study as layout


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
    assert distribution["column"] == "horsepower" and distribution["n_groups"] == 9
    assert distribution["special_values"] == [{"value": "?", "meaning": "Missing value.", "n_rows": 1, "share": 0.1}]
    assert correlation["n_flagged"] >= 1 and "mpg" not in correlation["order"]
    code, status, _ = run_json("status", "--study", study, "--since", "2")
    assert code == 0 and status["write_sequence"] == 12
    assert status["exposures"]["recorded_in_this_study"] == 0 and not status["attempts"]
    assert [entry["phase"] for entry in status["writes_since"]] == ["begin", "end"] * 5
    assert all(entry["command"] == "explore" for entry in status["writes_since"])
    assert [entry["written"] for entry in status["writes_since"][1::2]] == [
        [{"kind": "exploration", "id": identifier}] for identifier in identifiers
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
