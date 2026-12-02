"""Lesson publication from a sealed Study records a receipt without opening a dataset."""

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import canonical, exposure


def test_the_lesson_command_publishes_the_guided_page_and_a_current_receipt(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="step-one-done")[0] == 0
    before = sequence(study)
    output = tmp_path / "lesson.html"
    command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    page = output.read_text()
    for title in ("Why this chart", "How to read it", "What we conclude", "Watch out"):
        assert title in page
    for chapter in range(1, 10):
        assert f'id="ch{chapter}"' in page
    assert "The question and the data" in page
    assert "<table" in page
    assert 'data-result-id="' in page and 'data-path="' in page
    assert exposure.entries(study) == []
    receipt = command("journey", "--study", study, "--part", "path")["deliverables"][0]
    assert receipt["status"] == "current"
    assert receipt["write_sequence"] == before
    assert receipt["files"] == [{"name": "lesson.html", "sha256": canonical.sha256_hex(output.read_bytes())}]

    code, refused, _ = run_json("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    assert code != 0 and refused["error"]["code"] == "STUDY_CHANGED"
    assert sequence(study) == before + 2


def test_a_lesson_after_the_opening_records_one_exposure_without_final_values(tmp_path, monkeypatch):
    from hypotrail.ml.tabular import final_test

    study, _ = _development_study(tmp_path, monkeypatch)
    monkeypatch.setattr(final_test, "has_opened_before", lambda path: path == study)
    before = sequence(study)
    output = tmp_path / "lesson.html"
    published = command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    entries = exposure.entries(study)
    assert len(entries) == 1
    assert published["report"]["exposure"] == {"recorded": True, "entry_id": entries[0]["entry_id"]}
    assert entries[0]["comparison_ids"] == []
    assert output.is_file()
