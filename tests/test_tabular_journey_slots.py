import json
from math import sqrt
from pathlib import Path

import pytest
from _study_helpers import run_json
from test_explore import explore_cli
from test_tabular_run import development_study

from hypotrail.core import artifacts, canonical
from hypotrail.core.cite import Unavailable, fill
from hypotrail.core.errors import IntegrityError


_CATALOG = Path(__file__).resolve().parents[1] / "src" / "hypotrail" / "ml" / "tabular" / "journey"


def _slots():
    return json.loads((_CATALOG / "slots.json").read_bytes())


def test_early_slots_only_name_paths_used_by_the_pinned_catalog():
    slots = _slots()
    assert {key: tuple(item["paths"]) for key, item in slots.items()} == {
        "split": ("folds", "n_rows"), "eda.target_summary": ("mean", "sd"),
    }
    catalog = (_CATALOG / "steps.json").read_text(encoding="utf-8")
    for legacy, selector in slots.items():
        assert selector.keys() == {"read", "analysis", "column", "record_id", "paths"}
        assert selector["read"] == "explore"
        assert selector["column"] is None
        for path in selector["paths"]:
            assert f"{{{{slot:{legacy}:{path}|" in catalog
    assert "partitions.train.n_rows" not in slots["split"]["paths"]
    assert "partitions.validation.n_rows" not in slots["split"]["paths"]


def test_slots_bind_completed_cli_artifacts_to_their_record_ids(development_study):
    from hypotrail.ml.tabular.journey_slots import exploration_resolver

    study, _ = development_study
    slots = _slots()
    records = {}
    for index, (legacy, selector) in enumerate(slots.items()):
        code, payload, err = explore_cli(study, selector["analysis"], column=selector["column"], sequence=2 + index * 2)
        assert code == 0, (payload, err)
        receipt = payload["exploration"]
        artifact = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
        assert (artifact["analysis"], artifact["column"], artifact["partition"]) == (selector["analysis"], None, "dev")
        assert receipt[selector["record_id"]] == f"exploration-{canonical.digest(artifact)}"
        records[legacy] = (receipt, artifact)

    code, status, err = run_json("status", "--study", study, "--since", "2")
    assert code == 0, (status, err)
    journal_ids = [record["id"] for entry in status["writes_since"] if entry.get("outcome") == "completed"
                   for record in entry["written"] if record["kind"] == "exploration"]
    assert journal_ids == [receipt["exploration_id"] for receipt, _ in records.values()]

    resolve = exploration_resolver(status["study"]["revision"], records)

    static = json.loads((_CATALOG / "steps.json").read_bytes())["data"]["steps"]
    for step, legacy, paths, readings in (
        ("split", "split", ["values.folds", "values.n_rows"], [("2", 2), ("6", 6)]),
        ("train_eda", "eda.target_summary", ["values.mean", "values.sd"], [("8.00", 8.0), ("3.74", sqrt(14))]),
    ):
        text = fill(static[step]["interpretation"], resolve, slots=slots)
        cited = [segment for segment in text if "record_id" in segment]
        assert [segment["path"] for segment in cited] == paths
        assert [segment["text"] for segment in cited] == [shown for shown, _ in readings]
        assert [segment["value"] for segment in cited] == pytest.approx([value for _, value in readings])
        assert {segment["record_id"] for segment in cited} == {records[legacy][0]["exploration_id"]}

    assert fill("{{slot:split:partitions.train.n_rows|int}}", resolve, slots=slots) == [{"text": "Not executed yet."}]
    assert fill("{{slot:fit.linear:validation.mae|f2}}", resolve, slots=slots) == [{"text": "Not executed yet."}]


def test_resolver_distinguishes_missing_current_stale_and_unsupported_evidence(development_study):
    from hypotrail.ml.tabular.journey_slots import exploration_resolver

    study, _ = development_study
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code == 0, (payload, err)
    receipt = payload["exploration"]
    record = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
    revision = record["study_revision"]
    candidates = {"split": (receipt, record)}
    assert exploration_resolver(revision, {})("slot", "split", "folds") is Unavailable.MISSING
    stale = exploration_resolver("f" * 64, candidates)
    assert fill("{{slot:split:folds|int}}", stale) == [{"text": "Stale, not cited."}]
    current = exploration_resolver(revision, candidates)
    assert current("slot", "split", "folds").record_id == receipt["exploration_id"]
    assert current("slot", "split", "values.folds") is Unavailable.MISSING
    assert current("slot", "split", "../values.folds") is Unavailable.MISSING
    assert current("r", receipt["exploration_id"], "values.folds") is Unavailable.MISSING
    protected = exploration_resolver(revision, {"split": ({}, {"partition": "public_check"})})
    assert protected("slot", "split", "folds") is Unavailable.MISSING


def test_resolver_refuses_inconsistent_or_nonnumeric_exploration_records(development_study):
    from hypotrail.ml.tabular.journey_slots import exploration_resolver

    def selected(receipt, record):
        return exploration_resolver(revision, {"split": (receipt, record)})("slot", "split", "folds")

    study, _ = development_study
    code, payload, err = explore_cli(study, "split", sequence=2)
    assert code == 0, (payload, err)
    receipt = payload["exploration"]
    record = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
    revision = record["study_revision"]
    with pytest.raises(IntegrityError, match="selected exploration"):
        selected(receipt, {**record, "values": {**record["values"], "folds": 3}})
    wrong_analysis = {**record, "analysis": "quality"}
    with pytest.raises(IntegrityError, match="selected exploration"):
        selected({**receipt, "exploration_id": f"exploration-{canonical.digest(wrong_analysis)}"}, wrong_analysis)
    for bad in (float("nan"), float("inf")):
        with pytest.raises(IntegrityError, match="selected exploration"):
            selected(receipt, {**record, "values": {"folds": bad}})
    for values in ({"folds": True}, {"folds": "2"}, {"folds": None}, {}, {"partition": "public_check", "folds": 2}):
        altered = {**record, "values": values}
        assert selected({**receipt, "exploration_id": f"exploration-{canonical.digest(altered)}"}, altered) is Unavailable.MISSING
