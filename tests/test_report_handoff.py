"""Publish the two handoff formats with the exact words and one delivery receipt."""

import json
from pathlib import Path

import pytest

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import artifacts, canonical, exposure, write_journal
from hypotrail.core import study as layout


def test_a_handoff_keeps_the_persons_words_and_publishes_both_files(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="step-one-done")[0] == 0
    words = "  I adopt this.\nKeep this wording, please.  "
    assert answer(study, read_pause(study), option="adopt", words=[words], request_id="adopt-prediction")[0] == 0
    before = sequence(study)
    output = tmp_path / "handoff"
    command("report", "--study", study, "--handoff", "--out", output, "--read-sequence", str(before))
    data = json.loads((output / "handoff.json").read_bytes())
    adopted = next(row for row in data["decisions"] if row["question_id"] == "journey:prediction_time")
    assert adopted["words"]["texts"] == [words]
    assert adopted["level"] == "relayed"
    assert words in (output / "handoff.md").read_text()
    receipt = command("journey", "--study", study, "--part", "path")["deliverables"][0]
    assert receipt["status"] == "current"
    assert receipt["files"] == [
        {"name": file.name, "sha256": canonical.sha256_hex(file.read_bytes())}
        for file in sorted(output.iterdir())
    ]
    assert exposure.entries(study) == []
    after = sequence(study)
    code, refused, _ = run_json("report", "--study", study, "--handoff", "--out", output, "--read-sequence", str(after))
    assert code != 0 and refused["error"]["code"] == "REPORT_OUTPUT_INVALID"
    assert sequence(study) == after


def test_the_handoff_includes_a_recorded_decision_without_a_journey_question_id(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    spec = layout.read_spec(study)
    workload = layout.tabular_workload_ref(spec)
    workload_id = next(item["artifact_id"] for item in spec["artifacts"] if item["ref"] == workload)
    question = "Should the Study retain a data note?\nKeep the second line of the question."
    words = "  Yes, preserve the note.\nThese are my words.  "
    decision = command(
        "decide", "--study", study, "--question", question, "--option", "Retain the note", "--author", "human",
        "--artifact", workload_id, "--words", words, "--request-id", "record-data-note",
        "--read-sequence", str(sequence(study)),
    )["decision"]
    output = tmp_path / "handoff"
    command("report", "--study", study, "--handoff", "--out", output, "--read-sequence", str(sequence(study)))
    [exported] = json.loads((output / "handoff.json").read_bytes())["decisions"]
    assert exported["decision_id"] == decision["decision_id"]
    assert exported["question_id"] is None and exported["question"] == question
    assert exported["level"] == "relayed" and exported["words"]["texts"] == [words]
    assert exported["author"] == "human" and exported["cited_ids"] == [workload_id]
    markdown = (output / "handoff.md").read_text()
    assert decision["decision_id"] in markdown and "relayed" in markdown
    assert question in markdown and words in markdown and workload_id in markdown


@pytest.mark.parametrize("competing_file", [False, True])
def test_handoff_refuses_a_directory_created_during_publication(tmp_path, monkeypatch, competing_file):
    study, _ = _development_study(tmp_path, monkeypatch)
    output = tmp_path / "handoff"
    replace = artifacts.replace_atomically
    exists = Path.exists

    def stage_and_compete(path, data):
        replace(path, data)
        if path.name == "handoff.md":
            output.mkdir()
            if competing_file:
                (output / "existing.txt").write_text("Preserve the other writer's file.")

    monkeypatch.setattr(artifacts, "replace_atomically", stage_and_compete)
    # All preliminary observations are stale by the time publication starts.
    monkeypatch.setattr(Path, "exists", lambda path: path != output and exists(path))
    code, refused, _ = run_json("report", "--study", study, "--handoff", "--out", output, "--read-sequence", str(sequence(study)))
    assert code != 0 and refused["error"]["code"] == "REPORT_OUTPUT_INVALID"
    assert sorted(path.name for path in output.iterdir()) == (["existing.txt"] if competing_file else [])
    assert write_journal.entries(study)[-1]["outcome"] == "refused"
    assert command("journey", "--study", study, "--part", "path")["deliverables"] == []


def test_handoff_includes_automatic_options_and_cites_interval_ends_and_derived_bound():
    from hypotrail.report import handoff

    record_id = "comparison-for-rendering"
    records = {record_id: {"tabular": {"models": {"control": {"mae": 5},
               "candidate": {"mae": 3, "intervals": {"mae": {"low": 2.5, "high": 3.5}}}}},
               "derived": {"criterion_bound": 4}}}
    model = {"record_id": record_id, "path": "tabular.models.candidate.mae",
             "text": "3.00 [2.50 ; 3.50]", "value": 3, "low": 2.5, "high": 3.5}
    bound = {"record_id": record_id, "path": "tabular.models.control.mae",
             "text": "4.00", "value": 4, "reference": 5, "minimum": 0.2}
    files, cited = handoff.render({
        "journey": {"write_sequence": 30, "steps": {"list": []}, "cards": {"steps": []},
                    "pills": {"defensible": {}}, "claims": {"configuration": model, "criterion": {"bound": bound}}},
        "evidence": {"values": {"byId": records}},
        "decisions": {"decisions": [{"decision_id": "decision-1", "question_id": "journey:decision",
                                    "option": "Keep the recorded choice", "option_id": "keep", "level": "automatic"}]},
    })
    markdown = files["handoff.md"].decode()
    assert "Keep the recorded choice" in markdown and "keep" in markdown
    citations = {item["path"]: item["value"] for item in json.loads(files["handoff.json"])["citations"]}
    assert citations == {"tabular.models.candidate.mae": 3, "tabular.models.candidate.intervals.mae.low": 2.5,
                         "tabular.models.candidate.intervals.mae.high": 3.5, "derived.criterion_bound": 4}
    assert cited == {record_id}


@pytest.mark.parametrize("warning", ["Conclusion: exploratory", "criterion revised after the final test was opened"])
def test_handoff_keeps_the_late_criterion_limits_in_both_formats(warning):
    from hypotrail.report.handoff import render

    words = "Keep the conclusion as I wrote it."
    journey = {"write_sequence": 30, "steps": {"list": []}, "cards": {"steps": []},
               "pills": {"defensible": {"items": [{"text": "Existing limit."}]}}}
    reads = {
        "journey": journey, "evidence": {"values": {"byId": {}}},
        "decisions": {"decisions": [{"decision_id": "decision-1", "question_id": "journey:conclusion",
                                    "level": "relayed", "words": {"texts": [words]}}]},
    }
    files, _ = render(reads)
    assert json.loads(files["handoff.json"])["limits"] == ["Existing limit."]
    assert warning.encode() not in files["handoff.md"]

    journey["claims"] = {"conclusion": {"status": "exploratory"}}
    journey["criterion_revision"] = {
        "note": "criterion revised after the final test was opened", "status": "exploratory",
    }
    files, _ = render(reads)
    pack = json.loads(files["handoff.json"])
    assert pack["decisions"][0]["words"]["texts"] == [words]
    assert words.encode() in files["handoff.md"]
    assert warning in pack["limits"]
    assert warning.encode() in files["handoff.md"]
