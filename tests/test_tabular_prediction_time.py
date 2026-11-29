"""Check the prediction moment pause after a native data-card Decision."""

import json

from _study_helpers import ROOT, run_cli, run_json
from test_tabular_init import initialize, inputs, members_ref

from hypotrail.core import lock, write_journal


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/02-prediction_time-pause.json"


def _continue_from_data_card(folder, inputs):
    spec = initialize(inputs, folder)["study"]
    code, first, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert first["steps"]["current"] == {"step": "discover_data", "n": 1}
    assert first["steps"]["total"] == 1
    pause = first["pause"]
    code, response, err = run_json(
        "decide", "--study", folder, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:discover_data", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--artifact", spec["revision"],
        "--request-id", "synthetic-data-card-continue", "--read-sequence", first["write_sequence"],
    )
    assert code == 0 and err == ""
    assert response["decision"]["author"] == "proxy"
    return spec


def test_current_prediction_time_matches_the_approved_english_pause(tmp_path, inputs, monkeypatch):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    (folder / members_ref(spec)["path"]).unlink()
    entries = write_journal.entries(folder)

    def fail_lock(*_args, **_kwargs):
        raise AssertionError("Reading the prediction moment must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", folder, "--part", "pause", "--json")
    assert code == 0 and err == ""
    assert len(output.encode("utf-8")) <= 6000
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "prediction_time", "n": 2}
    assert read["steps"]["list"][0]["state"] == "done"
    assert read["steps"]["recap"] == expected["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 2}
    assert pause["kind"] == old_pause["kind"]
    assert pause["question"] == old_pause["question"]
    assert pause["options"] == [
        {
            "id": option, "label": old_pause["option_labels"][option],
            "recommended": option == old_pause["recommended_option"],
            **({"description": old_pause["proposal_text"]} if option == "adopt" else {}),
        }
        for option in old_pause["options"]
    ]
    assert pause["value"]["id"] == "declared"
    assert "".join(segment["text"] for segment in pause["value"]["words"]) == old_pause["proposal_text"]
    assert "".join(segment["text"] for segment in pause["digest"]) == expected["junior_digest"]
    assert pause["cited_ids"] == [spec["revision"]]
    assert write_journal.entries(folder) == entries


def test_prediction_time_pause_cannot_record_a_decision(tmp_path, inputs):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    pause = read["pause"]
    assert pause["id"] == "prediction_time"
    entries = write_journal.entries(folder)

    code, reply, _ = run_json(
        "decide", "--study", folder, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:prediction_time", "--option-id", pause["value"]["id"], "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--artifact", spec["revision"],
        "--request-id", "synthetic-prediction-time-decide", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and "recordable option" in reply["error"]["message"]
    code, reply, _ = run_json(
        "journey", "answer", "--study", folder, "--pause", pause["id"], "--option", "adopt", "--channel", "chat_choice",
        "--request-id", "synthetic-prediction-time-adopt", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and reply["error"]["code"] == "OPTION_NOT_OFFERED"
    assert write_journal.entries(folder) == entries


def test_unbound_prediction_moment_remains_blocked(tmp_path, inputs):
    examples, declaration, members = inputs
    payload = json.loads(declaration.read_bytes())
    payload["prediction_moment"] = "Before an unrelated synthetic observation"
    declaration.write_text(json.dumps(payload), encoding="utf-8")
    folder = tmp_path / "study"
    _continue_from_data_card(folder, (examples, declaration, members))

    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert read["pause"]["id"] == "prediction_time"
    assert read["pause"]["kind"] == "blocked"
    assert not read["pause"]["options"]
    assert read["pause"]["value"] is None
