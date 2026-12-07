"""The Decisions chapter of the Study notebook and the lesson page (chadlis/hypotrail#627), written without a model.

The automatic Study of `test_journey_audit` is walked once: `init --automation until_final_test` records the journey's defaults as proxy
Decisions. Each test reads a copy of it, writes the notebook and the lesson page with `report`, and checks the chapter against the audit
read (`journey --part audit`), the read the chapter is written from.
"""

import json
import re
from html import unescape
from pathlib import Path

from _study_helpers import run_cli
from test_journey_audit import ok, review_first_default, study, walked  # noqa: F401 (study and walked are fixtures)
from test_report_notebook import _frozen_study, kept, run_with_fake_marimo

from hypotrail.core import canonical, decisions
from hypotrail.core import study as layout
from hypotrail.ml.tabular.journey import lesson_catalog
from hypotrail.report import lesson, notebook

GUIDE = "cd" * 32
DECLARED = f"declared, not authenticated: client vscode, version 0.0.1, model declared-model, guide sha256 {GUIDE}"
NONE_DECLARED = "declared, not authenticated: client not declared, version not declared, model not declared, guide sha256 not declared"
ROW = re.compile(r'<tr data-decision-id="([^"]+)" data-write-sequence="(\d+)">(.*?)</tr>', re.S)


def write(study, folder: Path, kind: str) -> Path:
    """The notebook or the lesson page, written by `report` at the Study's current Write sequence."""
    folder.mkdir(exist_ok=True)
    out = folder / ("notebook.py" if kind == "notebook" else "lesson.html")
    ok("report", "--study", study, f"--{kind}", "--out", out, "--read-sequence", ok("status", "--study", study)["write_sequence"])
    return out


def audited(study) -> list[tuple[int, dict]]:
    """Each Decision of the audit read with the write sequence of the write that recorded it, in write order."""
    return [(line["write_sequence"], decision) for line in ok("journey", "--study", study, "--part", "audit")["audit"]
            for decision in line["decisions"]]


def page_rows(page: str, section: str) -> list[tuple[str, int, str]]:
    """The rows of one section of the lesson page: decision id, write sequence and the row's text."""
    found = re.search(rf'<section id="{section}">(.*?)</section>', page, re.S)
    assert found, section
    return [(identifier, int(at), unescape(re.sub(r"<[^>]+>", " ", cells))) for identifier, at, cells in ROW.findall(found.group(1))]


def test_the_decisions_chapter_shows_who_what_why_and_the_defaults_waiting_for_review_each_pointing_to_its_record(study, tmp_path, monkeypatch):
    monkeypatch.setenv("HYPOTRAIL_AGENT_CLIENT", "vscode")
    monkeypatch.setenv("HYPOTRAIL_AGENT_VERSION", "0.0.1")
    monkeypatch.setenv("HYPOTRAIL_AGENT_MODEL", "declared-model")
    monkeypatch.setenv("HYPOTRAIL_AGENT_GUIDE_SHA256", GUIDE)
    human = review_first_default(study)
    read = audited(study)
    waiting = [decision["decision_id"] for _, decision in read if decision["automation_review"] == "waiting"]
    assert waiting and human["decision_id"] not in waiting and read[0][1]["decision_id"] not in waiting

    path = write(study, tmp_path / "out", "notebook")
    frozen = _frozen_study(path)["decisions"]
    # Each row is the audit's Decision, in write order, with the write sequence and the Decision id the audit prints.
    assert [(row["write_sequence"], row["decision_id"]) for row in frozen["rows"]] == [(at, d["decision_id"]) for at, d in read]
    for row, (_, decision) in zip(frozen["rows"], read, strict=True):
        assert (row["author"], row["option"], row["decision_authority"]) == (decision["author"], decision["option"], decision["authority"])
        assert row["question_id"] == decision["question_id"] and row["step"]
        assert row["guidance_depth"] == "not recorded"  # null until the Study holds one: never a value made up
        assert (row["rationale_origin"], row["rationale"]) == (decision["rationale"]["origin"], " ".join(decision["rationale"]["texts"]))
        assert row["agent"] == (DECLARED if row["decision_id"] == human["decision_id"] else NONE_DECLARED)
    assert [row["decision_id"] for row in frozen["waiting"]] == waiting
    assert all(row["review"] == "waiting" for row in frozen["waiting"])
    text = path.read_text(encoding="utf-8")
    assert "## Decisions" in text and "### Engine defaults waiting for your review" in text
    done = run_with_fake_marimo(path, tmp_path)
    assert done.returncode == 0, done.stderr

    page = write(study, tmp_path / "out", "lesson").read_text(encoding="utf-8")
    rows = page_rows(page, "decisions")
    assert [(identifier, at) for identifier, at, _ in rows] == [(d["decision_id"], at) for at, d in read]
    for (identifier, _, cells), (_, decision) in zip(rows, read, strict=True):
        assert decision["author"] in cells and decision["option"] in cells and decision["authority"] in cells
        assert "not recorded" in cells and decision["rationale"]["texts"][0] in cells
        assert (DECLARED if identifier == human["decision_id"] else NONE_DECLARED) in cells
    assert [identifier for identifier, _, _ in page_rows(page, "review-queue")] == waiting
    # The same write sequences head the audit's own lines for a person.
    code, printed, err = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0, err
    heads = {int(head.split(".")[0]) for head in printed.splitlines()[1:] if not head.startswith(" ")}
    assert {at for _, at, _ in rows} <= heads


def test_decision_1_and_decision_2_records_read_as_not_recorded_in_the_chapter(study, tmp_path):
    attempt = sorted(layout.attempt_ids(study))[0]
    at = ok("status", "--study", study)["write_sequence"]
    plain = ok("decide", "--study", study, "--question", "Keep it?", "--option", "yes", "--author", "human", "--artifact", attempt,
               "--request-id", "older-decide", "--read-sequence", at)["decision"]
    paths = sorted((study / "decisions").glob("*.json"))
    first = json.loads(paths[0].read_bytes())
    paths[0].write_bytes(canonical.dumps({**{key: value for key, value in first.items() if key not in decisions.PROVENANCE_FIELDS},
                                          "schema_version": "decision/2"}))
    last = json.loads(paths[-1].read_bytes())
    assert last["decision_id"] == plain["decision_id"]
    dropped = (*decisions.PROVENANCE_FIELDS, "question_id", "option_id", "words")
    paths[-1].write_bytes(canonical.dumps({**{key: value for key, value in last.items() if key not in dropped}, "schema_version": "decision/1"}))

    path = write(study, tmp_path / "out", "notebook")
    rows = {row["decision_id"]: row for row in _frozen_study(path)["decisions"]["rows"]}
    for identifier in (first["decision_id"], last["decision_id"]):
        row = rows[identifier]
        assert [row[key] for key in ("decision_authority", "guidance_depth", "rationale_origin", "rationale", "agent")] == ["not recorded"] * 5
    assert rows[last["decision_id"]]["step"] == "not recorded" and rows[last["decision_id"]]["question_id"] is None
    assert run_with_fake_marimo(path, tmp_path).returncode == 0

    page = write(study, tmp_path / "out", "lesson").read_text(encoding="utf-8")
    cells = {identifier: text for identifier, _, text in page_rows(page, "decisions")}
    assert "declared, not authenticated" not in cells[last["decision_id"]] and cells[last["decision_id"]].count("not recorded") >= 5


def test_texts_that_html_or_python_would_misread_stay_data_in_both_files_and_a_recorded_guidance_depth_is_shown(tmp_path):
    journey = kept("04-split-pause")
    awkward = ['three """ quotes and a \\ backslash', "line separator", "</td><script>alert(1)</script>"]
    decision = {
        "decision_id": "d-1", "question_id": "journey:split", "option": "<b>blocked</b>", "option_id": "default", "author": "human",
        "source": None, "level": "relayed", "channel": "chat_relayed", "words": awkward, "by": "person", "authority": "accompanied",
        "guidance": "senior", "rationale": {"origin": "person", "texts": awkward},
        "agent": {"client": None, "version": None, "model": None, "guide_sha256": None, "authenticated": False},
        "cited_ids": ["x"], "applies": True, "automation_review": None,
    }
    read = {"write_sequence": journey["write_sequence"], "automation_mode": None,
            "audit": [{"write_sequence": 7, "end_sequence": 8, "recorded_at": None, "command": "decide", "request_id": "r",
                       "outcome": "completed", "written": [], "decisions": [decision]}]}
    written, _ = notebook.render_notebook(journey, lesson_catalog(), None, audit=read)
    path = tmp_path / "notebook.py"
    path.write_bytes(written)
    (row,) = _frozen_study(path)["decisions"]["rows"]
    assert (row["guidance_depth"], row["step"], row["rationale"]) == ("senior", "Split", " ".join(awkward))
    assert run_with_fake_marimo(path, tmp_path).returncode == 0
    page, _ = lesson.render(journey, lesson_catalog(), audit=read)
    assert b"<script>" not in page and b"<b>blocked</b>" not in page
    ((identifier, at, cells),) = page_rows(page.decode("utf-8"), "decisions")
    assert (identifier, at) == ("d-1", 7) and "senior" in cells and "accompanied" in cells
    assert b'id="review-queue"' in page and b"No engine default is waiting for review." in page
