"""Walk the declared feature choice with only synthetic proxy Decisions."""

import json

import pytest
from _study_helpers import ROOT, run_cli, run_json
from test_tabular_init import inputs, members_ref
from test_tabular_prediction_time import _continue_from_data_card, _prediction_time_arguments

from hypotrail.core import artifacts, canonical, decisions, lock, write_journal
from hypotrail.core.errors import EXIT_INTEGRITY_REFUSED, IntegrityError
from hypotrail.core.study import tabular_workload_ref
from hypotrail.ml.tabular import journey


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/03-feature_availability-pause.json"


@pytest.fixture
def at_features(tmp_path, inputs):
    study = tmp_path / "study"
    spec = _continue_from_data_card(study, inputs)
    code, second, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    code, output, err = run_json(*_prediction_time_arguments(study, second))
    assert code == 0 and err == ""
    assert output["decision"]["author"] == "proxy"
    return study, spec


def _read(study, part="pause", *selectors):
    code, response, err = run_json("journey", "--study", study, "--part", part, *selectors)
    assert code == 0 and err == ""
    return response


def _feature_arguments(study, read, **overrides):
    pause = read["pause"]
    fields = {
        "question-id": "journey:feature_availability", "option-id": "keep:[]", "question": pause["question"],
        "option": "I adopt this decision", "artifact": pause["cited_ids"][0],
        "request-id": "synthetic-feature-default", "read-sequence": read["write_sequence"],
    }
    fields.update(overrides)
    return (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        *(arg for name, value in fields.items() for arg in (f"--{name}", value)),
    )


def test_current_default_feature_pause_matches_the_approved_read_and_fits(at_features, monkeypatch):
    study, spec = at_features
    (study / members_ref(spec)["path"]).unlink()
    entries = write_journal.entries(study)

    def fail_lock(*_args, **_kwargs):
        pytest.fail("Reading feature availability must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == ""
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "feature_availability", "n": 3}
    assert read["steps"]["recap"] == expected["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 3}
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
    assert pause["value"]["id"] == "keep:[]"
    assert "".join(segment["text"] for segment in pause["value"]["words"]) == old_pause["proposal_text"]
    transcript = json.loads(REFERENCE.with_name("03-feature_availability.chat.json").read_bytes())
    proposal, = (part["text"] for turn in transcript for part in turn.get("parts", [])
                 if part.get("text", "").startswith("Proposal on the "))
    assert pause["proposal"] == [{"text": proposal}]
    assert proposal == expected["junior_digest"]
    evidence, = [part["text"] for part in transcript[0]["parts"][1:] if part["k"] == "eng"]
    assert "".join(segment["text"] for segment in pause["digest"]) == evidence
    source, = (entry for entry in spec["artifacts"] if entry["ref"]["role"] == "tabular_feature_availability")
    counts = canonical.loads(artifacts.read_verified(study, source["ref"]))
    assert counts == {"available": 5, "unavailable": 0, "uncertain": 1, "doubtful_columns": ["acceleration"]}
    assert [segment for segment in pause["digest"] if "record_id" in segment] == [
        {"text": str(counts[key]), "value": counts[key], "path": key, "record_id": source["artifact_id"], "format": "int"}
        for key in ("available", "unavailable", "uncertain")
    ]
    picker, = (turn for turn in transcript if turn.get("kind") == "decision")
    paragraphs = [part["text"] for part in picker["explain"] if part["k"] == "eng"]
    assert "".join(segment["text"] for segment in pause["explain"]) == "\n\n".join(paragraphs)
    assert pause["cited_ids"] == [spec["revision"]]
    assert len(output.encode("utf-8")) <= 6000

    reached = read["steps"]
    assert [(item["step"], item["name"], item["state"]) for item in reached["list"]] == [
        ("discover_data", "Data", "done"),
        ("prediction_time", "Prediction moment", "done"),
        ("feature_availability", "Available variables", "current"),
    ]
    for part in ("path", "all"):
        complete = _read(study, part)["steps"]
        assert len(complete["list"]) == complete["total"] == 14
        assert reached == {**complete, "list": complete["list"][:3]}
    assert write_journal.entries(study) == entries


def test_availability_counts_cover_undocumented_features_outside_the_choice_list(tmp_path, inputs):
    _, workload, _ = inputs
    altered = json.loads(workload.read_bytes())
    altered["columns"]["undocumented"] = altered["columns"]["acceleration"]
    assert "undocumented" not in altered["uncertain_columns"]
    workload.write_text(json.dumps(altered), encoding="utf-8")
    study = tmp_path / "study"
    _continue_from_data_card(study, inputs)
    second = _read(study)
    code, recorded, err = run_json(*_prediction_time_arguments(study, second))
    assert code == 0 and err == "", recorded
    pause = _read(study)["pause"]
    assert pause["value"]["id"] == "keep:[]"
    evidence = "".join(segment["text"] for segment in pause["digest"])
    assert evidence.endswith("From the case: 5 columns available, 0 not available, 2 doubtful. Doubtful: acceleration, undocumented.")


def test_current_feature_choice_records_only_the_exact_declared_alternate(at_features):
    study, spec = at_features
    before = write_journal.entries(study)
    current = _read(study)
    selected = 'keep:["acceleration"]'
    preview = _read(study, "pause", "--step", "feature_availability", "--value", selected)
    common = {"option-id": selected, "request-id": "synthetic-feature-alternate"}
    code, denied, _ = run_json(*_feature_arguments(study, current, **common))
    assert code != 0 and denied["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.entries(study) == before

    arguments = _feature_arguments(study, preview, **common)
    code, accepted, err = run_json(*arguments)
    assert code == 0 and not err, accepted
    kept = accepted["decision"]
    assert kept["option_id"] == selected and kept["question"] == preview["pause"]["question"]
    assert kept["cited_ids"] == [spec["revision"]]
    after = _read(study)
    features = next(row for row in after["steps"]["list"] if row["step"] == "feature_availability")
    assert features["state"] == "done" and features["decision"]["decision_id"] == kept["decision_id"]
    code, replay, err = run_json(*arguments)
    assert code == 0 and not err and replay["replayed"] and replay["decision"] == kept
    assert len(write_journal.entries(study)) == len(before) + 2


def test_feature_counts_are_unavailable_without_a_source_and_refuse_a_corrupt_one(at_features):
    study, spec = at_features
    role = "tabular_feature_availability"
    legacy = {**spec, "artifacts": [entry for entry in spec["artifacts"] if entry["ref"]["role"] != role]}
    result = journey.read(study, legacy, tabular_workload_ref(legacy), part="pause", since=None, language="en")
    digest = result["pause"]["digest"]
    assert "Not executed yet." in "".join(segment["text"] for segment in digest)
    assert all("record_id" not in segment for segment in digest)

    record, = (entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == role)
    (study / record["path"]).write_text("{}", encoding="utf-8")
    before = write_journal.entries(study)
    code, response, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == EXIT_INTEGRITY_REFUSED and response["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert err.startswith("ARTIFACT_INTEGRITY")
    assert write_journal.entries(study) == before


def test_feature_counts_reject_a_mislabeled_ref_before_reading_it(at_features, monkeypatch):
    study, spec = at_features
    role = "tabular_feature_availability"
    altered = {
        **spec,
        "artifacts": [
            {**entry, "ref": {**entry["ref"], "path": "artifacts/unrelated.json"}}
            if entry["ref"]["role"] == role else entry
            for entry in spec["artifacts"]
        ],
    }
    read_verified = artifacts.read_verified

    def guarded_read(folder, ref):
        assert ref["role"] != role, "The mismatched reference must be rejected before opening it"
        return read_verified(folder, ref)

    monkeypatch.setattr(artifacts, "read_verified", guarded_read)
    with pytest.raises(IntegrityError) as caught:
        journey.read(study, altered, tabular_workload_ref(altered), part="pause", since=None, language="en")
    assert caught.value.code == "ARTIFACT_INTEGRITY"


def test_feature_counts_reject_an_internal_link_to_another_artifact(at_features):
    study, spec = at_features
    feature, = (entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "tabular_feature_availability")
    file = study / feature["path"]
    unrelated = study / "artifacts" / "synthetic-unrelated.json"
    unrelated.write_bytes(file.read_bytes())
    file.unlink()
    file.symlink_to(unrelated)
    code, response, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == EXIT_INTEGRITY_REFUSED and response["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert err.startswith("ARTIFACT_INTEGRITY")


def test_feature_explanation_uses_the_fallback_for_a_different_declared_source(tmp_path, inputs):
    _, workload, _ = inputs
    altered = json.loads(workload.read_bytes())
    altered["data_source"]["dataset_id"] = "synthetic-different-dataset"
    workload.write_text(json.dumps(altered), encoding="utf-8")
    study = tmp_path / "study"
    _continue_from_data_card(study, inputs)
    code, recorded, err = run_json(*_prediction_time_arguments(study, _read(study)))
    assert code == 0 and err == "" and recorded["decision"]["author"] == "proxy"
    before = write_journal.entries(study)
    explanation = "".join(segment["text"] for segment in _read(study)["pause"]["explain"])
    assert "The case describes one row as: not stated by the case." in explanation
    assert "A vehicle model for a model year" not in explanation
    assert write_journal.entries(study) == before


def test_step_two_receipt_keeps_its_name_when_the_current_pause_is_step_three(at_features, monkeypatch):
    study, _ = at_features
    prior, = (record for record in decisions.records(study) if record["question_id"] == "journey:prediction_time")
    entries = write_journal.entries(study)
    reference = REFERENCE.with_name("02-prediction_time.chat.json")
    approved = json.loads(reference.read_bytes())[-1]["record"]

    def capture_only(_study, *, prepare_answer, **_):
        prepared = prepare_answer(prior)
        assert prepared["option_id"] == prior["option_id"] == "declared"
        return {**prior, **prepared}, True

    monkeypatch.setattr(decisions, "decide", capture_only)
    code, reply, err = run_json(
        "journey", "answer", "--study", study, "--pause", "prediction_time", "--option", "adopt",
        "--channel", "chat_choice", "--request-id", "synthetic-step-two-receipt",
        "--read-sequence", prior["read_sequence"],
    )
    assert code == 0 and err == ""
    assert reply["replayed"] and reply["pause"]["id"] == "feature_availability"
    assert reply["recorded"] == (
        f'Recorded · Prediction moment · {approved["value"]} · your words: "{approved["capturedWords"]}" · '
        "endorsed · guided · picked in the chat, relayed, not authenticated"
    )
    assert write_journal.entries(study) == entries


def test_default_feature_choice_uses_the_existing_proxy_writer(at_features):
    study, spec = at_features
    read = _read(study)
    args = _feature_arguments(study, read)
    before = write_journal.entries(study)

    code, output, err = run_json(*args)
    assert code == 0 and err == ""
    recorded = output["decision"]
    assert not output["replayed"]
    assert {
        key: recorded[key]
        for key in ("author", "question_id", "option_id", "question", "option", "cited_ids", "revision", "words")
    } == {
        "author": "proxy", "question_id": "journey:feature_availability", "option_id": "keep:[]",
        "question": read["pause"]["question"], "option": "I adopt this decision",
        "cited_ids": [spec["revision"]], "revision": spec["revision"], "words": None,
    }
    written = write_journal.entries(study)
    assert written[:-2] == before
    assert [entry["phase"] for entry in written[-2:]] == ["begin", "end"]
    assert all(entry["command"] == "decide" for entry in written[-2:])

    current = _read(study)
    assert current["steps"]["list"][2]["state"] == "done"
    assert current["steps"]["list"][2]["decision"]["decision_id"] == recorded["decision_id"]
    assert current["steps"]["current"] == {"step": "split", "n": 4}
    assert current["pause"]["id"] == "split" and current["pause"]["kind"] == "blocked"

    code, replay, err = run_json(*args)
    assert code == 0 and err == ""
    assert replay == {**output, "replayed": True}
    code, off_current, _ = run_json(*_feature_arguments(study, read, **{
        "request-id": "synthetic-features-off-current", "read-sequence": current["write_sequence"],
    }))
    assert code != 0 and "current journey step" in off_current["error"]["message"]
    assert write_journal.entries(study) == written


def test_feature_choice_refuses_unbound_alternate_and_changed_identifiers(at_features):
    study, spec = at_features
    read = _read(study)
    before = write_journal.entries(study)
    workload_id = next(item["artifact_id"] for item in spec["artifacts"] if item["ref"]["role"] == "tabular_workload")

    for fields, message in (
        ({"option-id": 'keep:["mpg"]'}, "recordable option"),
        ({"option-id": 'keep:["acceleration"]'}, "text of the current journey question"),
        ({"question": "Synthetic changed question"}, "text of the current journey question"),
        ({"option": "Synthetic changed label"}, "label of the current journey option"),
        ({"artifact": workload_id}, "must cite the current journey proposal"),
    ):
        code, reply, _ = run_json(*_feature_arguments(study, read, **fields))
        assert code != 0 and reply["error"]["code"] == "INVALID_ARGUMENTS"
        assert message in reply["error"]["message"]
        assert write_journal.entries(study) == before

    code, reply, _ = run_json(*_feature_arguments(study, read, **{"read-sequence": read["write_sequence"] - 2}))
    assert code != 0 and reply["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == before
