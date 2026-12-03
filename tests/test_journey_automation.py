"""Exercise the automatic tabular Journey using only a Development export."""

import csv
import json

import pytest

from _parity_late_walk import FOLDS, _rows
from _study_helpers import EXAMPLES, run_json
from test_final_test_gate import _development_study, command
from test_tabular_run import authorize_export

from hypotrail.core import canonical, decisions, write_journal
from hypotrail.ml.tabular import final_test, journey


@pytest.mark.parametrize("changes", [False, True])
def test_an_automatic_walk_stops_sealed_and_each_default_can_be_reviewed(tmp_path, monkeypatch, changes):
    rows = _rows()
    examples = tmp_path / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    roster = ("row_id,partition,fold\n" + "".join(f"{row['row_id']},dev,{row['fold']}\n" for row in rows)
              + "sealed-a,public_check,\nsealed-b,public_check,\n").encode()
    assignment = tmp_path / "assignment.csv"
    assignment.write_bytes(roster)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(roster), "dev": len(rows), "public_check": 2, "folds": FOLDS}
    (directory / "workload.json").write_bytes(canonical.dumps(declaration))
    development = tmp_path / "development.csv"
    with development.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, development)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE", raising=False)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_SHA256", raising=False)

    study = tmp_path / "study"
    command("init", "--workload", "auto_mpg", "--examples-dir", examples, "--study", study,
            "--memberships-file", assignment, "--automation", "until_final_test")
    view = command("journey", "--study", study, "--part", "all")
    assert view["steps"]["current"]["step"] == "final_test"
    assert any(item["id"] == "automatic_decisions_to_review" for item in view["pills"]["defensible"]["items"])
    automated = decisions.history(study)
    assert len(automated) >= 8
    assert all(row["author"] == "proxy" and row["source"] == "journey default" for row in automated)
    assert not any(row["question_id"] in ("journey:final_test", "journey:conclusion") for row in automated)
    assert final_test.recorded_opening(write_journal.entries(study)) is None

    for index, proxy in enumerate(automated):
        current = command("journey", "--study", study, "--part", "pause")
        pause = current["pause"]
        assert pause["kind"] == "decision"
        assert proxy["decision_id"] in pause["cited_ids"]
        assert not any(option["recommended"] for option in pause["options"])
        words = f"I reviewed the recorded choice for {proxy['question_id']}."
        arguments = ("--option", "adopt")
        if proxy["question_id"] == "journey:prediction_time":
            question = pause["question"]
            code, refusal, _ = run_json(
                "decide", "--study", study, "--question", question, "--option", pause["options"][0]["label"],
                "--author", "human", "--question-id", proxy["question_id"], "--option-id", pause["value"]["id"],
                "--request-id", "untyped-automatic-review", "--read-sequence", str(current["write_sequence"]),
                *(argument for identifier in pause["cited_ids"] for argument in ("--artifact", identifier)),
            )
            assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"
            code, refusal, _ = run_json(
                "journey", "answer", "--study", study, "--pause", pause["id"], "--option", "adopt",
                "--channel", "chat_relayed", "--words", " \t\n", "--request-id", "blank-automatic-review",
                "--read-sequence", str(current["write_sequence"]),
            )
            assert code != 0 and refusal["error"]["code"] == "OPTION_NOT_OFFERED"
        if changes and proxy["question_id"] == "journey:error_metric":
            arguments = ("--option", "adopt", "--value", "rmse")
        if changes and proxy["question_id"] == "journey:success_criterion":
            assert {choice["value"]["metric"] for choice in pause["choice_options"]} == {"rmse_reduction"}
            arguments = ("--option", "adopt", "--value", "0.2")
        if changes and proxy["question_id"] == "journey:model_choice":
            arguments = ("--option", "adopt", "--value", "mean_baseline")
        before = ("journey", "answer", "--study", study, "--pause", pause["id"])
        confirmation = ("--channel", "chat_relayed", "--words", words, "--read-sequence", str(current["write_sequence"]))
        if len(arguments) > 2:
            code, refusal, _ = run_json(*before, "--option", "change", *arguments[2:], *confirmation, "--request-id", f"pick-{index}")
            assert code != 0 and refusal["error"]["code"] == "OPTION_RECORDS_NOTHING"
            selected = command("journey", "--study", study, "--part", "pause", "--step", "current", "--value", arguments[-1])
            assert selected["write_sequence"] == current["write_sequence"]
            assert selected["pause"]["kind"] == "decision" and selected["pause"]["automatic_review"]
            assert selected["pause"]["position"] == pause["position"]
            assert selected["steps"]["total"] == current["steps"]["total"]
            assert not any(option["recommended"] for option in selected["pause"]["options"])
            assert proxy["decision_id"] in selected["pause"]["cited_ids"]
        result = command(*before, *arguments, *confirmation, "--request-id", f"review-{index}")
        record = result["decision"]
        assert record["author"] == "human" and record["question_id"] == proxy["question_id"]
        assert record["words"]["texts"] == [words] and proxy["decision_id"] in record["cited_ids"]
        if len(arguments) > 2:
            assert record["option_id"] != proxy["option_id"]
        if changes and proxy["question_id"] == "journey:model_choice":
            assert record["option_id"] == "mean_baseline"
            assert record["question"] == "Choose the mean baseline.\n\nDo you adopt this decision?"
            assert pause["value"]["id"] == proxy["option_id"]
            assert "mean_baseline" in {choice["id"] for choice in pause["choice_options"]}

    final = command("journey", "--study", study, "--part", "all")
    assert final["automation"]["to_review"] == []
    if not changes:
        assert final["steps"]["current"]["step"] == "final_test"
    assert final["pills"]["final_test"]["state"] == "sealed"
    assert final_test.recorded_opening(write_journal.entries(study)) is None


def test_automatic_preparation_selection_reads_the_evidence_the_writer_can_use(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    calls = []

    def read(_study, _spec, _workload, *, step="current", value=None, marked_preparation=False, **_kwargs):
        calls.append((step, value, marked_preparation))
        row = {"step": "preprocessing"}
        return {"write_sequence": 0, "steps": {"recap": "", "total": 14, "current": row, "list": [row]}, "pause": {
            "id": "preprocessing", "kind": "decision", "automatic_review": step == "current" or marked_preparation,
            "cited_ids": ["reviewed-decision"] if step == "current" else ["quality", "distribution"],
            "choice_options": [{"id": "default"}], "value": {"id": value or "draft"},
            "position": {"step_id": "preprocessing", "n": 8, "total": 14, "completed": 7},
        }}

    monkeypatch.setattr(journey, "read", read)
    selectors = ("journey", "--study", study, "--part", "pause")
    current = command(*selectors, "--step", "current")
    assert command(*selectors, "--step", "preprocessing") == current
    calls.clear()
    selected = command(*selectors, "--step", "current", "--value", "default")
    assert calls == [("current", None, False), ("preprocessing", "default", True)]
    calls.clear()
    assert command(*selectors, "--step", "preprocessing", "--value", "default") == selected
    assert calls == [("preprocessing", None, False), ("current", None, False), ("preprocessing", "default", True)]
