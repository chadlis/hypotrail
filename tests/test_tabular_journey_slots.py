"""Verify the framing slots against Development aggregate Exploration records."""

import json
from functools import reduce
from operator import getitem

from _study_helpers import ROOT
from test_explore import exploration_study, explore_cli, target_analysis_study

from hypotrail.core import artifacts, canonical, cite


CONTENT = ROOT / "src/hypotrail/ml/tabular/journey"


def test_development_exploration_slots_resolve_verified_aggregate_fields(target_analysis_study):
    study, _ = target_analysis_study
    slots = json.loads((CONTENT / "slots.json").read_bytes())
    assert {slot: entry["analysis"] for slot, entry in slots.items()} == {
        "split": "split", "eda.target_summary": "target_summary",
    }
    steps = json.loads((CONTENT / "steps.json").read_bytes())["data"]["steps"]
    for sequence, (step, slot, expected) in enumerate((
        ("split", "split", {"folds": "values.folds", "n_rows": "values.n_rows"}),
        ("train_eda", "eda.target_summary", {"mean": "values.mean", "sd": "values.sd"}),
    ), start=1):
        entry = slots[slot]
        assert entry["read"] == "explore" and entry["partition"] == "dev" and entry["paths"] == expected
        code, output, err = explore_cli(study, entry["analysis"], sequence=2 * sequence, request_id=f"synthetic-slot-{sequence}")
        assert code == 0 and err == "", output
        receipt = output["exploration"]
        assert "values" not in receipt
        record = canonical.loads(artifacts.read_verified(study, receipt["artifact"]))
        assert record["partition"] == entry["partition"] and record["analysis"] == entry["analysis"]

        def resolve(kind, name, old_path):
            assert kind == "slot" and name == slot
            path = entry["paths"][old_path]
            value = reduce(getitem, cite.parse_path(path), record)
            return cite.CitedValue(value, path, receipt["exploration_id"])

        segments = cite.fill(steps[step]["interpretation"], resolve, slots=slots)
        cited = [segment for segment in segments if "record_id" in segment]
        assert {segment["path"] for segment in cited} == set(expected.values())
        assert all(segment["record_id"] == receipt["exploration_id"] for segment in cited)
