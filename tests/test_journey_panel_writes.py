"""Pass real client writes through the sealed tabular Study CLI."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from _parity_late_walk import answer, read_pause
from test_final_test_gate import command, sequence
from test_tabular_split_pause import _authorize_split, _reach_split
from test_parity_criterion_revision import opened_study  # noqa: F401 (fixture)

from hypotrail.core import exposure, write_journal
from hypotrail.ml.tabular import final_test
from hypotrail.ml.tabular.exploration_records import target_looks


CLIENT = Path(__file__).resolve().parents[1] / "clients" / "vscode"
HARNESS = CLIENT / "out" / "test" / "journey-writes-e2e.js"


def test_the_panel_writers_keep_the_final_test_sealed_and_refuse_stale_writes(tmp_path, monkeypatch):
    node = shutil.which("node")
    assert node is not None and HARNESS.is_file(), "Build the VS Code client before testing its CLI writers."
    for name in ("HP_KEY", "HYPOTRAIL_ANTHROPIC_API_KEY", "HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256"):
        monkeypatch.delenv(name, raising=False)
    study, _ = _reach_split(tmp_path)
    _authorize_split(tmp_path, monkeypatch, target_values=(18, 19, 20, 21, 22))
    read = read_pause(study)
    code, split = answer(study, read, option="adopt", request_id="panel-test-confirm-split")
    assert code == 0, split
    command("journey", "advance", "--study", study, "--read-sequence", str(split["write_sequence"]),
            "--request-id", "panel-test-compute-split")
    before = sequence(study)
    run = subprocess.run(
        [node, str(HARNESS), str(study), str(tmp_path)],
        cwd=CLIENT, capture_output=True, text=True, timeout=300,
    )
    assert run.returncode == 0, run.stderr
    results = json.loads(run.stdout)
    assert len(results) == 3
    for offset, (op, result) in enumerate(zip(("W4", "W5", "W7"), results, strict=True)):
        seen = before + offset * 2
        assert result["sequence"] == seen
        assert (result["success"]["op"], result["success"]["kind"]) == (op, "ok")
        refusal = result["refusal"]
        assert (refusal["op"], refusal["kind"], refusal["refusal"]["code"]) == (op, "refused", "STUDY_CHANGED")
        assert refusal["refusal"]["engineMessage"] == write_journal.study_changed(seen, seen + 2, []).message
    assert sequence(study) == before + 6
    entries = write_journal.entries(study)
    assert target_looks(study, entries) == 1
    assert final_test.recorded_opening(entries) is None
    assert (tmp_path / "lesson.html").is_file()
    assert {file.name for file in (tmp_path / "handoff").iterdir()} == {"handoff.json", "handoff.md"}
    assert not (tmp_path / "stale-lesson.html").exists()
    assert not (tmp_path / "stale-handoff").exists()


@pytest.mark.parametrize("opened_study", ["event"], indirect=True)
def test_panel_delivery_uses_an_existing_opening_without_a_final_export(opened_study, tmp_path, monkeypatch):  # noqa: F811
    for name in ("HP_KEY", "HYPOTRAIL_ANTHROPIC_API_KEY", "HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256"):
        monkeypatch.delenv(name, raising=False)
    node = shutil.which("node")
    assert node is not None and HARNESS.is_file()
    study, _, _ = opened_study
    opening = final_test.recorded_opening(write_journal.entries(study))
    assert opening is not None
    run = subprocess.run(
        [node, str(HARNESS), str(study), str(tmp_path), "delivery-only"],
        cwd=CLIENT, capture_output=True, text=True, timeout=300,
    )
    assert run.returncode == 0, run.stderr
    lesson, handoff = json.loads(run.stdout)
    assert lesson["success"]["kind"] == handoff["success"]["kind"] == "ok", (lesson, handoff)
    assert len(exposure.entries(study)) == 1
    assert final_test.recorded_opening(write_journal.entries(study)) == opening
