"""Open only the bytes identified by a verified, completed delivery receipt."""

import pytest

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import deliverables, write_journal
from hypotrail.core.errors import InvalidInputError


def test_the_delivery_locator_checks_receipt_identity_name_digest_and_file_type(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    output = tmp_path / "lesson\t{path}.html"
    write = command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(sequence(study)))
    receipt = write["report"]["receipt"]
    before = write_journal.entries(study)

    def locate(identifier=receipt, name=output.name):
        return run_json("journey", "--study", study, "--part", "delivery-file", "--receipt", identifier, "--file-name", name)

    code, payload, _ = locate()
    assert code == 0, payload
    contents = output.read_text(encoding="utf-8")
    assert payload["file"] == {"name": output.name, "language": "html", "content": contents}
    [projected] = command("journey", "--study", study, "--part", "path")["deliverables"]
    assert projected["locator"] == receipt
    assert str(tmp_path) not in str(projected)
    with monkeypatch.context() as bounds:
        bounds.setattr(deliverables, "MAX_PREVIEW_BYTES", len(contents.encode("utf-8")) - 1)
        with pytest.raises(InvalidInputError, match="The verified delivery file is unavailable"):
            deliverables.open_file(study, receipt, output.name)

    for identifier, name in (("0" * 64, output.name), (receipt, "../lesson.html")):
        code, failure, _ = locate(identifier, name)
        assert code != 0 and failure["error"]["code"] == "DELIVERY_FILE_UNAVAILABLE"

    output.write_text("The file changed after publication.", encoding="utf-8")
    code, failure, _ = locate()
    assert code != 0 and failure["error"]["code"] == "DELIVERY_FILE_UNAVAILABLE"

    another = tmp_path / "other.html"
    another.write_text(contents, encoding="utf-8")
    output.unlink()
    output.symlink_to(another)
    code, failure, _ = locate()
    assert code != 0 and failure["error"]["code"] == "DELIVERY_FILE_UNAVAILABLE"
    assert write_journal.entries(study) == before


def test_the_delivery_state_cites_the_first_later_write(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    output = tmp_path / "lesson.html"
    command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(sequence(study)))
    [current] = command("journey", "--study", study, "--part", "path")["deliverables"]
    assert current["status"] == "current" and "stale_since_sequence" not in current
    assert answer(study, read_pause(study), option="continue", request_id="later-write")[0] == 0
    [stale] = command("journey", "--study", study, "--part", "path")["deliverables"]
    later = stale["stale_since_sequence"]
    assert stale["status"] == "stale"
    assert later == current["completed_sequence"] + 1
    assert write_journal.entries(study)[later - 1]["request_id"] == "later-write"
