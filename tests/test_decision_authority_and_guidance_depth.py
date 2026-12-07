"""The decision authority and the guidance depth of a tabular Study (chadlis/hypotrail#628): chosen by `init`, changed by a recorded act
with the person's words, and kept by each Decision at its write. A journey test without a model: every write goes through the CLI.
"""

import json
from pathlib import Path

import pytest
from _study_helpers import init_study, run_cli, run_json
from test_tabular_init import init_arguments, tabular_inputs

from hypotrail import cli
from hypotrail.core import decisions, write_journal
from hypotrail.core import study as layout

ROOT = Path(__file__).resolve().parent.parent
KEPT_CAMPAIGN = ROOT / "docs" / "handbook" / "traces" / "campaign-chinook-dev"


def files(study) -> dict:
    return {path.relative_to(study).as_posix(): path.read_bytes() for path in sorted(Path(study).rglob("*")) if path.is_file()}


def create(tmp_path, *flags):
    """A tabular Study created with `flags` added to `init`: (the Study, the payload `init` printed)."""
    inputs = tabular_inputs(tmp_path)
    study = tmp_path / "study"
    code, payload, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2], *flags)
    assert code == 0, (payload, err)
    return study, payload


def in_force(study) -> tuple:
    read = run_json("journey", "--study", study, "--part", "audit")[1]
    return read.get("decision_authority", "absent"), read.get("guidance_depth", "absent")


def decide(study, author, request_id):
    """A Decision recorded through `decide`, citing the Study's revision: a proxy one states its rule."""
    sequence = write_journal.write_sequence(study)
    rule = ("--source", "rule: the engine's default") if author == "proxy" else ()
    code, payload, err = run_json(
        "decide", "--study", study, "--question", "Keep the declared split?", "--option", "yes", "--author", author, *rule,
        "--artifact", layout.read_spec(study)["revision"], "--request-id", request_id, "--read-sequence", sequence,
    )
    assert code == 0, (payload, err)
    return payload["decision"]


def change(study, axis, value, *words, request_id, sequence=None):
    """The act that changes one axis, as the chat relays it: `journey answer` with the axis as its pause and the person's words."""
    sequence = write_journal.write_sequence(study) if sequence is None else sequence
    relayed = [part for text in words for part in ("--words", text)]
    return run_json(
        "journey", "answer", "--study", study, "--pause", axis, "--option", value, *relayed,
        "--channel", "chat_relayed" if words else "chat_choice", "--read-sequence", sequence, "--request-id", request_id,
    )


def provenance(record) -> tuple:
    return record["decision_authority"], record["guidance_depth"]


def test_init_stores_the_decision_authority_and_the_guidance_depth_and_each_new_decision_keeps_them(tmp_path):
    study, _ = create(tmp_path, "--decision-authority", "accompanied", "--guidance-depth", "senior")
    assert in_force(study) == ("accompanied", "senior")
    assert provenance(decide(study, "human", "d-human")) == ("accompanied", "senior")
    assert provenance(decide(study, "proxy", "d-proxy")) == ("accompanied", "senior")


def test_a_study_created_without_them_is_accompanied_and_declares_no_guidance_depth(tmp_path):
    study, _ = create(tmp_path)
    assert in_force(study) == ("accompanied", None)
    assert provenance(decide(study, "proxy", "d-proxy")) == ("accompanied", None)


def test_the_automation_option_is_still_accepted_and_means_the_automatic_decision_authority(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(cli, "_automatic_journey", lambda study: ran.append(study) or {})
    study, _ = create(tmp_path, "--automation", "until_final_test", "--guidance-depth", "junior")
    assert ran == [study]
    assert in_force(study) == ("automatic", "junior")
    assert provenance(decide(study, "proxy", "d-proxy")) == ("automatic", "junior")


def test_the_automatic_decision_authority_given_alone_runs_the_same_automation(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(cli, "_automatic_journey", lambda study: ran.append(study) or {})
    study, _ = create(tmp_path, "--decision-authority", "automatic")
    assert ran == [study]
    assert in_force(study) == ("automatic", None)


def test_a_human_decision_taken_by_the_person_in_an_automatic_study_is_recorded_as_accompanied(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_automatic_journey", lambda study: {})
    study, _ = create(tmp_path, "--automation", "until_final_test")
    assert provenance(decide(study, "proxy", "d-proxy")) == ("automatic", None)
    assert provenance(decide(study, "human", "d-human")) == ("accompanied", None)


@pytest.mark.parametrize(
    ("flags", "words"),
    [
        (("--automation", "until_final_test", "--decision-authority", "accompanied"), "automation"),
        (("--decision-authority", "neither"), "invalid choice"),
        (("--guidance-depth", "expert"), "invalid choice"),
    ],
)
def test_init_refuses_an_automation_that_contradicts_the_decision_authority_and_a_value_it_does_not_know(tmp_path, flags, words):
    inputs = tabular_inputs(tmp_path)
    study = tmp_path / "study"
    code, out, err = run_cli(*init_arguments(inputs, study), "--memberships-file", inputs[2], *flags, "--json")
    assert code == 2 and words in out + err, (out, err)
    assert not (study / "study.json").exists()


def test_init_refuses_both_axes_for_a_track_without_a_journey_and_for_a_new_revision(tmp_path):
    code, payload, _ = run_json("init", "--workload", "bike_day", "--study", tmp_path / "bike", "--guidance-depth", "junior")
    assert (code, payload.get("error", {}).get("code")) == (2, "INVALID_ARGUMENTS"), payload
    assert "--guidance-depth" in payload["error"]["message"] and "--automation" not in payload["error"]["message"]
    assert not (tmp_path / "bike" / "study.json").exists()
    bike, _ = init_study(tmp_path / "other")
    code, payload, _ = run_json("init", "--study", bike, "--new-revision", "--decision-authority", "accompanied", "--read-sequence", 1)
    assert (code, payload.get("error", {}).get("code")) == (2, "INVALID_ARGUMENTS"), payload
    assert "--decision-authority" in payload["error"]["message"] and "--automation" not in payload["error"]["message"]


def test_the_journey_takes_over_and_hands_back_by_recorded_acts_in_the_person_s_words_shown_in_the_audit_in_write_order(tmp_path):
    study, _ = create(tmp_path, "--decision-authority", "accompanied", "--guidance-depth", "junior")
    code, handed, err = change(study, "decision_authority", "automatic", "Take the decisions from here.", request_id="hand-back")
    assert code == 0, (handed, err)
    act = handed["decision"]
    assert (act["question_id"], act["option_id"], act["author"]) == ("interaction:decision_authority", "automatic", "human")
    assert act["words"] == {"texts": ["Take the decisions from here."], "channel": "chat_relayed", "by": None, "authenticated": False}
    assert "Take the decisions from here." in handed["recorded"]
    assert in_force(study) == ("automatic", "junior")
    assert provenance(decide(study, "proxy", "after-hand-back")) == ("automatic", "junior")

    code, taken, err = change(study, "decision_authority", "accompanied", "I take the decisions back.", request_id="take-over")
    assert code == 0, (taken, err)
    code, deepened, err = change(study, "guidance_depth", "senior", "Fewer explanations, please.", request_id="senior")
    assert code == 0, (deepened, err)
    assert in_force(study) == ("accompanied", "senior")
    assert provenance(decide(study, "proxy", "after-take-over")) == ("accompanied", "senior")

    lines = run_json("journey", "--study", study, "--part", "audit")[1]["audit"]
    shown = [(line["command"], d["question_id"], d["option"], d["words"]) for line in lines for d in line["decisions"]]
    assert shown == [
        ("decide", "interaction:decision_authority", "automatic", ["Take the decisions from here."]),
        ("decide", None, "yes", None),
        ("decide", "interaction:decision_authority", "accompanied", ["I take the decisions back."]),
        ("decide", "interaction:guidance_depth", "senior", ["Fewer explanations, please."]),
        ("decide", None, "yes", None),
    ]
    assert [d["decision_id"] for line in lines for d in line["decisions"]] == [r["decision_id"] for r in decisions.records(study)]


def test_the_act_replays_with_the_same_request_and_refuses_another_act_under_it(tmp_path):
    study, _ = create(tmp_path, "--guidance-depth", "junior")
    sequence = write_journal.write_sequence(study)
    code, first, err = change(study, "guidance_depth", "senior", "Go faster.", request_id="g-1", sequence=sequence)
    assert code == 0, (first, err)
    before = files(study)
    code, again, err = change(study, "guidance_depth", "senior", "Go faster.", request_id="g-1", sequence=sequence)
    assert code == 0, (again, err)
    assert again["replayed"] is True and again["decision"] == first["decision"]
    assert files(study) == before
    code, other, _ = change(study, "guidance_depth", "junior", "Go faster.", request_id="g-1", sequence=sequence)
    assert (code, other.get("error", {}).get("code")) == (6, "REQUEST_CONFLICT"), other
    assert files(study) == before


@pytest.mark.parametrize(
    ("axis", "value", "words", "code"),
    [
        ("decision_authority", "automatic", (), "ARGUMENTS_NOT_VALID"),  # a pick without the person's words
        ("decision_authority", "senior", ("Use senior.",), "OPTION_NOT_OFFERED"),
        ("guidance_depth", "junior", ("Stay junior.",), "OPTION_NOT_OFFERED"),  # the value already in force
    ],
)
def test_an_act_without_the_person_s_words_or_with_a_value_not_offered_is_refused_and_nothing_is_written(tmp_path, axis, value, words, code):
    study, _ = create(tmp_path, "--guidance-depth", "junior")
    before = files(study)
    exit_code, payload, _ = change(study, axis, value, *words, request_id="refused")
    assert (exit_code, payload.get("error", {}).get("code")) == (2, code), payload
    assert files(study) == before


def test_decide_cannot_record_the_act_only_the_journey_answer_does(tmp_path):
    study, _ = create(tmp_path)
    before = files(study)
    code, payload, _ = run_json(
        "decide", "--study", study, "--question", "Who decides?", "--option", "automatic", "--author", "human",
        "--question-id", "interaction:decision_authority", "--option-id", "automatic", "--words", "Take it.",
        "--artifact", layout.read_spec(study)["revision"], "--request-id", "d-1", "--read-sequence", write_journal.write_sequence(study),
    )
    assert (code, payload.get("error", {}).get("code")) == (2, "INVALID_ARGUMENTS"), payload
    assert files(study) == before


def test_a_kept_study_without_either_reads_as_before_accompanied_with_no_guidance_depth():
    study = KEPT_CAMPAIGN / "study"
    assert decisions.axes_in_force(study, layout.read_spec(study)) == {"decision_authority": "accompanied", "guidance_depth": None}
    [record] = decisions.records(study)
    assert record["schema_version"] == "decision/1" and json.loads(next((study / "decisions").glob("*.json")).read_bytes()) == record


def test_an_act_whose_words_are_only_blank_is_refused_and_nothing_is_written(tmp_path):
    study, _ = create(tmp_path, "--guidance-depth", "junior")
    before = files(study)
    code, payload, _ = change(study, "guidance_depth", "senior", "   ", request_id="blank")
    assert (code, payload.get("error", {}).get("code")) == (2, "ARGUMENTS_NOT_VALID"), payload
    assert files(study) == before


def test_the_audit_text_gives_the_decision_authority_and_the_guidance_depth_in_force_under_its_first_line(tmp_path):
    study, _ = create(tmp_path, "--guidance-depth", "senior")
    code, out, err = run_cli("journey", "--study", study, "--part", "audit")
    assert code == 0, err
    assert out.splitlines()[:2] == ["Automation mode: none recorded", "  In force: decision authority accompanied, guidance depth senior"]
    plain, _ = create(tmp_path / "plain")
    code, out, err = run_cli("journey", "--study", plain, "--part", "audit")
    assert out.splitlines()[1] == "  In force: decision authority accompanied, guidance depth not declared"
