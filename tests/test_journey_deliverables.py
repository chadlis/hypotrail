"""T19e derives the public delivery state from a completed, verified receipt."""

from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import artifacts, canonical, study_write


def plant(study, kind, files, *, stale_source=False):
    preceding = sequence(study)
    receipt = {"kind": kind, "write_sequence": preceding - stale_source, "files": files}
    digest = canonical.digest(receipt)
    with study_write.locked(study, study_write.REPORT) as write:
        write.begin()
        artifacts.publish_record(study, f"deliverables/{digest}.json", receipt, role="deliverable")
        write.wrote("deliverable", digest)
    return sequence(study)


def test_deliverables_report_their_source_and_age(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    path = lambda: command("journey", "--study", study, "--part", "path")
    empty = path()
    assert empty["deliverables"] == []
    assert "deliverables_empty" not in empty
    assert empty["after"] is None
    assert "deliverables_empty" not in command("journey", "--study", study, "--part", "all")
    panel = command("journey", "--study", study, "--part", "all", "--opening-history")
    assert panel["deliverables_empty"] == "Not generated yet: the study produces them later in the journey."

    files = [{"name": "lesson.html", "sha256": canonical.sha256_hex(b"invented lesson")}]
    receipt_source = sequence(study)
    completed = plant(study, "lesson", files)
    current = path()["deliverables"][0]
    assert current == {
        "name": "lesson", "write_sequence": receipt_source, "completed_sequence": completed,
        "status": "current", "files": files,
    }

    handoff = [{"name": "handoff.md", "sha256": canonical.sha256_hex(b"invented handoff")}]
    handoff_completed = plant(study, "handoff", handoff)
    later = path()
    assert later["deliverables"][0] == {**current, "status": "stale", "stale_since_sequence": completed + 1}
    assert later["deliverables"][1]["completed_sequence"] == handoff_completed
    assert later["deliverables"][1]["status"] == "current"
    assert later["after"]["handoff"] == later["deliverables"][1]
    pause = command("journey", "--study", study, "--part", "pause")
    assert pause["deliverables"] == []
    assert pause["todo"][0]["artifacts"][0]["name"] == "lesson"


def test_an_old_source_sequence_cannot_promote_a_later_receipt(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    files = [{"name": "lesson.html", "sha256": canonical.sha256_hex(b"valid")}]
    valid = plant(study, "lesson", files)
    plant(study, "lesson", [{"name": "wrong.html", "sha256": canonical.sha256_hex(b"wrong")}], stale_source=True)
    view = command("journey", "--study", study, "--part", "path")["deliverables"]
    assert view[0]["completed_sequence"] == valid
    assert view[0]["files"] == files
    assert view[0]["status"] == "stale"
