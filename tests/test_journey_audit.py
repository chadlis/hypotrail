"""The audit read, `journey --study DIR --part audit` (chadlis/hypotrail#626), and the declared time of each write-journal entry (#623).

One automatic Study is walked once, without a model: `init --automation until_final_test` records the journey's defaults as proxy Decisions
and runs the work between them. Each test reads a copy of it.
"""

import csv
import datetime
import json
import shutil
from pathlib import Path

import pytest
from _parity_late_walk import FOLDS, _rows
from _study_helpers import EXAMPLES, init_study, run_cli, run_json
from test_final_test_gate import _development_study
from test_tabular_run import authorize_export

from hypotrail.core import attempts, audit as audit_read, canonical, decisions, write_journal

SEALED = ("sealed-a", "sealed-b")
LINE_KEYS = {"write_sequence", "end_sequence", "recorded_at", "command", "request_id", "outcome", "written", "decisions"}
DECISION_KEYS = {
    "decision_id", "question_id", "option", "option_id", "author", "source", "level", "channel", "words", "by",
    "authority", "guidance", "rationale", "agent", "cited_ids", "applies", "step_applies", "automation_review",
}
ENGINE_REASON = (
    "Recorded by the automatic mode with the value the engine drafts or recommends, or by its fixed rule where it recommends nothing; "
    "never the junior's words."
)
NOT_DECLARED = {"client": None, "version": None, "model": None, "guide_sha256": None, "authenticated": False}


def ok(*args) -> dict:
    code, payload, err = run_json(*args)
    assert code == 0, (args, payload, err)
    return payload


def files(study) -> dict:
    return {path.relative_to(study).as_posix(): path.read_bytes() for path in sorted(Path(study).rglob("*")) if path.is_file()}


def audit(study, *more) -> dict:
    return ok("journey", "--study", study, "--part", "audit", *more)


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    """An automatic Study stopped before its final test, with its export authorized while it is walked."""
    folder = tmp_path_factory.mktemp("audit")
    rows = _rows()
    directory = folder / "examples" / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    roster = ("row_id,partition,fold\n" + "".join(f"{row['row_id']},dev,{row['fold']}\n" for row in rows)
              + "".join(f"{row_id},public_check,\n" for row_id in SEALED)).encode()
    assignment = folder / "assignment.csv"
    assignment.write_bytes(roster)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(roster), "dev": len(rows), "public_check": len(SEALED), "folds": FOLDS}
    (directory / "workload.json").write_bytes(canonical.dumps(declaration))
    development = folder / "development.csv"
    with development.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    study = folder / "study"
    with pytest.MonkeyPatch.context() as patch:
        authorize_export(patch, development)
        patch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE", raising=False)
        patch.delenv("HYPOTRAIL_TABULAR_FINAL_SHA256", raising=False)
        ok("init", "--workload", "auto_mpg", "--examples-dir", folder / "examples", "--study", study,
           "--memberships-file", assignment, "--automation", "until_final_test")
    return study, development


@pytest.fixture
def study(walked, tmp_path, monkeypatch):
    """A copy of the walked Study, its export authorized again for a write."""
    copy = tmp_path / "study"
    shutil.copytree(walked[0], copy)
    authorize_export(monkeypatch, walked[1])
    return copy


def review_first_default(study) -> dict:
    """Adopt the first waiting default in the person's own words, through `journey answer`: the Decision it records."""
    pause = ok("journey", "--study", study, "--part", "pause")
    return ok(
        "journey", "answer", "--study", study, "--pause", pause["pause"]["id"], "--option", "adopt", "--channel", "chat_relayed",
        "--words", "I reviewed this default and keep it.", "--read-sequence", pause["write_sequence"], "--request-id", "audit-review",
    )["decision"]


# --- one line per write, in write order ------------------------------------------------------------------------------------------


def test_the_audit_gives_each_write_of_the_journal_once_in_write_order_with_its_command_outcome_time_and_what_it_wrote(study):
    journal = write_journal.entries(study)
    read = audit(study)
    lines = read["audit"]
    assert read["write_sequence"] == len(journal)
    assert all(set(line) == LINE_KEYS for line in lines)
    covered = [position for line in lines for position in (line["write_sequence"], line["end_sequence"])]
    assert covered == list(range(1, len(journal) + 1))
    for line in lines:
        begin, end = journal[line["write_sequence"] - 1], journal[line["end_sequence"] - 1]
        assert (begin["phase"], end["phase"]) == ("begin", "end")
        assert line["command"] == begin["command"] == end["command"] and line["request_id"] == end["request_id"]
        assert (line["outcome"], line["written"], line["recorded_at"]) == (end["outcome"], end["written"], end["recorded_at"])
    named = [decision["decision_id"] for line in lines for decision in line["decisions"]]
    assert named == [record["decision_id"] for record in decisions.records(study)]


def test_a_write_with_no_end_entry_yet_is_one_line_with_no_outcome_told_as_still_running_or_killed(study):
    begin = {"phase": "begin", "command": "explore", "request_id": "unfinished-explore"}
    write_journal._append(study, begin)  # a writer still running, or one killed before its end entry: the journal cannot tell them apart
    last = audit(study)["audit"][-1]
    assert (last["write_sequence"], last["end_sequence"], last["outcome"], last["written"]) == (len(write_journal.entries(study)), None, None, [])
    assert last["recorded_at"] == write_journal.entries(study)[-1]["recorded_at"]
    code, out, _ = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0 and " · explore · no end entry yet (still running, or killed) · " in out.splitlines()[-1]


def test_since_keeps_the_lines_of_the_writes_that_ended_after_it(study):
    lines = audit(study)["audit"]
    middle = lines[3]["end_sequence"]
    assert audit(study, "--since", middle)["audit"] == lines[4:]


# --- the automation mode the Study recorded at its creation -------------------------------------------------------------------


def test_the_audit_gives_the_automation_mode_the_study_recorded_and_null_for_a_study_created_without_one(study, tmp_path, monkeypatch):
    plain, _ = _development_study(tmp_path / "plain", monkeypatch)
    assert (audit(study).get("automation_mode", "absent"), audit(plain).get("automation_mode", "absent")) == ("until_final_test", None)
    in_force = [(audit(each).get("decision_authority"), audit(each).get("guidance_depth", "absent")) for each in (study, plain)]
    assert in_force == [("automatic", None), ("accompanied", None)]
    texts = [run_cli("journey", "--study", each, "--part", "audit")[1].splitlines()[0] for each in (study, plain)]
    assert texts == ["Automation mode: until_final_test", "Automation mode: none recorded"]


# --- the Decisions: author, source, level, words, cited ids, whether each applies, the automation review queue -------------------


def test_the_audit_tells_a_proxy_default_waiting_for_review_from_the_human_decision_that_reviewed_it(study):
    defaults = [decision for line in audit(study)["audit"] for decision in line["decisions"]]
    assert defaults and all(set(decision) == DECISION_KEYS for decision in defaults)
    assert {(d["author"], d["source"], d["level"], d["channel"], d["words"], d["automation_review"]) for d in defaults} == {
        ("proxy", "journey default", None, None, None, "waiting"),
    }
    assert all(d["applies"] is True and d["cited_ids"] for d in defaults)
    assert all((d["authority"], d["guidance"], d["agent"]) == ("automatic", None, NOT_DECLARED) for d in defaults)
    assert all(d["rationale"] == {"origin": "engine", "texts": [ENGINE_REASON]} for d in defaults)

    recorded = review_first_default(study)
    lines = audit(study)["audit"]
    reviewed = next(d for line in lines for d in line["decisions"] if d["decision_id"] == defaults[0]["decision_id"])
    assert reviewed["automation_review"] == "reviewed"
    assert [d["automation_review"] for line in lines for d in line["decisions"]][1:len(defaults)] == ["waiting"] * (len(defaults) - 1)
    (human,) = lines[-1]["decisions"]
    assert lines[-1]["command"] == "decide" and lines[-1]["request_id"] == "audit-review"  # `journey answer` journals as `decide`
    assert (human["decision_id"], human["author"], human["level"], human["channel"]) == (recorded["decision_id"], "human", "relayed", "chat_relayed")
    assert human["words"] == ["I reviewed this default and keep it."] and human["automation_review"] is None
    assert defaults[0]["decision_id"] in human["cited_ids"] and human["question_id"] == defaults[0]["question_id"]
    assert (human["authority"], human["rationale"]) == ("accompanied", {"origin": "person", "texts": ["I reviewed this default and keep it."]})


def test_the_audit_gives_the_agent_the_client_declared_and_says_it_is_not_authenticated(study, monkeypatch):
    monkeypatch.setenv("HYPOTRAIL_AGENT_CLIENT", "vscode")
    monkeypatch.setenv("HYPOTRAIL_AGENT_VERSION", "0.0.1")
    monkeypatch.setenv("HYPOTRAIL_AGENT_GUIDE_SHA256", "cd" * 32)
    monkeypatch.delenv("HYPOTRAIL_AGENT_MODEL", raising=False)
    recorded = review_first_default(study)
    (human,) = audit(study)["audit"][-1]["decisions"]
    assert human["decision_id"] == recorded["decision_id"]
    assert human.get("agent") == {"client": "vscode", "version": "0.0.1", "model": None, "guide_sha256": "cd" * 32, "authenticated": False}
    code, out, err = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0, err
    assert out.splitlines()[-1] == (
        "    Provenance: decision authority accompanied, guidance depth not declared, rationale in the person's words; agent declared, "
        f"not authenticated: client vscode, version 0.0.1, model not declared, guide sha256 {'cd' * 32}"
    )


def test_a_decision_written_before_its_provenance_was_recorded_reads_as_not_declared(study):
    path = sorted((study / "decisions").glob("*.json"))[0]
    record = json.loads(path.read_bytes())
    path.write_bytes(canonical.dumps({**{key: value for key, value in record.items() if key not in decisions.PROVENANCE_FIELDS},
                                      "schema_version": "decision/2"}))
    first = audit(study)["audit"]
    (old,) = [d for line in first for d in line["decisions"] if d["decision_id"] == record["decision_id"]]
    assert tuple(old.get(key, "absent") for key in ("authority", "guidance", "rationale", "agent")) == (None, None, None, None)
    code, out, err = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0, err
    assert (
        "    Provenance: decision authority not declared, guidance depth not declared, rationale not declared; agent declared, "
        "not authenticated: client not declared, version not declared, model not declared, guide not declared"
    ) in out.splitlines()


def test_a_decision_recorded_after_the_journal_was_listed_is_left_out_of_that_read(study, monkeypatch):
    listed = write_journal.write_sequence(study)
    real = decisions.history

    def history_after_a_later_write(folder, **kwargs):
        # A writer records a Decision between the read's listing of the journal and its reading of the Decisions.
        rows = real(folder, **kwargs)
        later = {**rows[-1], "decision_id": "decided-after-the-listing", "write_sequence": listed + 1, "read_sequence": listed}
        return [*rows, later]

    monkeypatch.setattr(audit_read.decisions, "history", history_after_a_later_write)
    read = audit_read.read(study)
    assert read["write_sequence"] == listed
    named = [decision["decision_id"] for line in read["audit"] for decision in line["decisions"]]
    assert "decided-after-the-listing" not in named
    assert named == [record["decision_id"] for record in real(study)]


# --- the read writes nothing, and shows no held-out row ------------------------------------------------------------------------


def test_the_audit_read_writes_nothing_counts_no_look_and_names_no_sealed_row(study):
    before = files(study)
    status = ok("status", "--study", study)
    read = run_cli("journey", "--study", study, "--part", "audit", "--json")
    text = run_cli("journey", "--study", study, "--part", "audit")
    assert read[0] == text[0] == 0, (read, text)
    assert files(study) == before
    after = ok("status", "--study", study)
    assert (after["write_sequence"], after["exposures"]) == (status["write_sequence"], status["exposures"])
    assert not any(row_id in read[1] or row_id in text[1] for row_id in SEALED)


def test_the_human_readable_audit_has_one_line_per_write_and_the_decision_under_its_write(study):
    lines = audit(study)["audit"]
    code, out, err = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0, err
    heads = [row for row in out.splitlines()[1:] if not row.startswith("  ")]
    assert len(heads) == len(lines)
    assert all(head.startswith(f"{line['write_sequence']}. ") and line["command"] in head for head, line in zip(heads, lines))
    assert out.count("  Decision ") == sum(len(line["decisions"]) for line in lines)


# --- an old Study, a Track without a journey ------------------------------------------------------------------------------------


def test_a_journal_written_before_entries_carried_a_time_reads_with_null_times(study):
    timed = audit(study)["audit"]
    assert timed and all(line["recorded_at"] for line in timed)
    for path in sorted((study / "write_journal").glob("*.json")):
        entry = json.loads(path.read_bytes())
        del entry["recorded_at"]
        path.write_bytes(canonical.dumps(entry))
    untimed = audit(study)["audit"]
    assert [line["recorded_at"] for line in untimed] == [None] * len(timed)
    assert [{**line, "recorded_at": None} for line in timed] == untimed
    assert ok("status", "--study", study, "--since", "0")["writes_since"] == write_journal.entries(study)


def test_a_track_without_a_journey_refuses_the_audit_read_as_the_other_parts_do(tmp_path):
    bike, _ = init_study(tmp_path)
    for part in ("audit", "path"):
        code, payload, _ = run_json("journey", "--study", bike, "--part", part)
        assert (code, payload.get("error", {}).get("code")) == (2, "UNSUPPORTED_CAPABILITY"), part


# --- #623: the declared time of each entry --------------------------------------------------------------------------------------


def test_each_journal_entry_carries_the_utc_time_its_writer_declared_from_the_records_clock(tmp_path, monkeypatch):
    instant = datetime.datetime(2026, 12, 6, 12, 0, tzinfo=datetime.timezone.utc).isoformat()
    monkeypatch.setattr(attempts, "now", lambda: instant)
    bike, _ = init_study(tmp_path)
    journal = write_journal.entries(bike)
    assert journal and [entry.get("recorded_at") for entry in journal] == [instant] * len(journal)


def test_a_replay_under_another_clock_is_a_replay_the_time_is_outside_the_decision_s_identity(tmp_path, monkeypatch):
    bike, _ = init_study(tmp_path)
    run = ok("run", "ml", "--study", bike, "--config", "seasonal_7", "--partition", "dev", "--request-id", "audit-run")
    sequence = ok("status", "--study", bike)["write_sequence"]
    arguments = ("decide", "--study", bike, "--question", "Keep it?", "--option", "yes", "--author", "human",
                 "--artifact", run["attempt"]["attempt_id"], "--request-id", "audit-decide", "--read-sequence", sequence)
    first = ok(*arguments)
    journal = files(bike)
    monkeypatch.setattr(attempts, "now", lambda: "2001-01-01T00:00:00+00:00")
    again = ok(*arguments)
    assert again.get("replayed") is True and again["decision"] == first["decision"]
    assert files(bike) == journal
