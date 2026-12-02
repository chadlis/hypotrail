"""Publish the two handoff formats with the exact words and one delivery receipt."""

import json

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import canonical, exposure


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
