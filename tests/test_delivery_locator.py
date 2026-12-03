"""Open only the bytes identified by a verified, completed delivery receipt."""

from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import write_journal


def test_the_delivery_locator_checks_receipt_identity_name_digest_and_file_type(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    output = tmp_path / "lesson.html"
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
