"""Read and decide the native Auto MPG error measure using a synthetic Study."""

import json

import pytest
from _study_helpers import ROOT, run_cli, run_json, without_path_words
from test_tabular_feature_availability import _read
from test_tabular_init import members_ref
from test_tabular_split_pause import _adoption, _advance, _authorize_split, _reach_split

from hypotrail.core import decisions, lock, write_journal


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/05-error_metric-pause.json"


def _reach_error_metric(tmp_path, monkeypatch, *, metric_fields=None, **export_options):
    study, spec = _reach_split(tmp_path, metric_fields=metric_fields)
    _authorize_split(tmp_path, monkeypatch, **export_options)
    code, recorded, err = run_json(*_adoption(study, spec, _read(study)))
    assert code == 0 and err == "", recorded
    assert recorded["decision"]["author"] == "proxy"
    queued = _read(study)
    code, advanced, err = _advance(study, queued["write_sequence"])
    assert code == 0 and err == "", advanced
    assert [item["command"] for item in advanced["ran"]] == ["explore"]
    return study, spec


def test_current_error_metric_matches_the_approved_pause(tmp_path, monkeypatch):
    study, spec = _reach_error_metric(tmp_path, monkeypatch)
    (study / members_ref(spec)["path"]).unlink()
    (tmp_path / "inputs/examples/auto_mpg/workload.json").unlink()
    before = write_journal.entries(study)

    def fail_lock(*_args, **_kwargs):
        pytest.fail("Reading the error measure must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == ""
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "error_metric", "n": 5}
    assert read["steps"]["recap"] == expected["plan_recap"]
    assert read["steps"]["total"] == 14
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 5}
    assert pause["kind"] == old_pause["kind"]
    assert pause["question"] == old_pause["question"]
    assert pause["options"] == [
        {
            "id": option, "label": old_pause["option_labels"][option],
            "recommended": option == old_pause["recommended_option"],
            **({"description": old_pause["proposal_text"]} if option == "adopt" else {}),
        }
        for option in old_pause["options"]
    ]
    assert pause["value"] == {"id": "mae", "words": [{"text": old_pause["proposal_text"]}]}
    assert pause["recommended"] is None
    transcript = json.loads(REFERENCE.with_name("05-error_metric.chat.json").read_bytes())
    proposal, = (part["text"] for turn in transcript for part in turn.get("parts", [])
                 if part.get("text", "").startswith("Proposal on the "))
    assert pause["proposal"] == [{"text": proposal}]
    assert proposal == expected["junior_digest"]
    evidence, = [part["text"] for part in transcript[0]["parts"][1:] if part["k"] == "eng"]
    assert "".join(segment["text"] for segment in pause["digest"]) == evidence
    assert pause["cited_ids"] == [spec["revision"]]
    assert pause["panel_line"] is None
    assert len(output.encode("utf-8")) <= 6000
    full = _read(study, "path")["steps"]
    assert full == _read(study, "all")["steps"]
    assert len(full["list"]) == full["total"] == 14
    assert without_path_words(read["steps"]) == without_path_words({**full, "list": full["list"][:5]})
    assert write_journal.entries(study) == before


def _metric_arguments(study, proposal, **overrides):
    pause = proposal["pause"]
    fields = {
        "question-id": "journey:error_metric", "option-id": pause["value"]["id"], "question": pause["question"],
        "option": next(option["label"] for option in pause["options"] if option["id"] == "adopt"),
        "artifact": pause["cited_ids"][0], "request-id": "synthetic-error-metric",
        "read-sequence": proposal["write_sequence"],
    }
    fields.update(overrides)
    return (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        *(arg for name, value in fields.items() for arg in (f"--{name}", value)),
    )


@pytest.mark.parametrize("measure", ("mae", "rmse"))
def test_current_error_metric_adopts_only_the_exact_proposal(tmp_path, monkeypatch, measure):
    study, spec = _reach_error_metric(tmp_path, monkeypatch)
    current = _read(study)
    proposal = current if measure == "mae" else _read(study, "pause", "--step", "error_metric", "--value", measure)
    pause = proposal["pause"]
    assert pause["kind"] == "decision" and pause["value"]["id"] == measure
    before = write_journal.entries(study)
    if measure == "rmse":
        assert "(RMSE)" in pause["question"] and pause["question"] != current["pause"]["question"]
    for fields, reason in (
        ({"option-id": "synthetic-unknown"}, "recordable option"),
        ({"question": "Synthetic wrong question"}, "text of the current journey question"),
        ({"option": "Synthetic wrong option"}, "label of the current journey option"),
        ({"artifact": decisions.records(study)[0]["decision_id"]}, "current journey proposal"),
        ({"read-sequence": current["write_sequence"] - 1}, "STUDY_CHANGED"),
    ):
        code, refusal, _ = run_json(*_metric_arguments(study, proposal, **fields))
        assert code != 0 and (reason == refusal["error"]["code"] or reason in refusal["error"]["message"]), refusal
        assert write_journal.entries(study) == before

    arguments = _metric_arguments(study, proposal)
    code, record, err = run_json(*arguments)
    assert code == 0 and err == "", record
    assert not record["replayed"]
    decision = record["decision"]
    assert decision["author"] == "proxy"
    assert decision["option_id"] == measure and decision["cited_ids"] == [spec["revision"]]
    assert decision["question"] == pause["question"]
    assert decision["option"] == "I adopt this decision"
    after = write_journal.entries(study)
    assert after[:len(before)] == before and len(after) == len(before) + 2
    following = _read(study)
    completed = _read(study, "path")["steps"]["list"][4]
    assert completed["state"] == "done"
    assert completed["decision"]["option_id"] == measure
    assert following["steps"]["current"] == {"step": "success_criterion", "n": 6}
    assert following["pause"]["kind"] == "choice"

    code, replay, err = run_json(*arguments)
    assert code == 0 and err == "" and replay["replayed"]
    assert replay["decision"] == decision
    code, refusal, _ = run_json(*_metric_arguments(
        study, proposal, **{"request-id": "synthetic-off-current-metric", "read-sequence": following["write_sequence"]},
    ))
    assert code != 0 and "current journey step" in refusal["error"]["message"]
    assert write_journal.entries(study) == after


@pytest.mark.parametrize("metric_fields", ({"error_metrics": ["rmse"]}, {"target_unit": "synthetic unit"}))
def test_current_error_metric_requires_the_matching_frozen_declaration(tmp_path, monkeypatch, metric_fields):
    study, _ = _reach_error_metric(tmp_path, monkeypatch, metric_fields=metric_fields)
    before = write_journal.entries(study)
    pause = _read(study)["pause"]
    assert pause["id"] == "error_metric" and pause["kind"] == "blocked"
    assert not pause["options"] and pause["value"] is None
    assert write_journal.entries(study) == before
