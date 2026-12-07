"""The provenance of each Decision (chadlis/hypotrail#624): the decision authority and the guidance depth in force, a rationale with its
origin, and the declared agent, never authenticated. A Study written before it reads and replays as it did. No model is called.
"""

import json
import shlex
import shutil
from pathlib import Path

import pytest
from _study_helpers import before_resampling_examples, init_study, run_cli, run_json, run_ml

from hypotrail.core import contracts, decisions, write_journal
from hypotrail.core.errors import InvalidInputError

ROOT = Path(__file__).resolve().parent.parent
KEPT_CAMPAIGN = ROOT / "docs" / "handbook" / "traces" / "campaign-chinook-dev"
[KEPT_DECISION_1] = sorted((ROOT / "tests" / "fixtures" / "decision_1").glob("*.json"))
AGENT_ENVIRONMENT = {
    "HYPOTRAIL_AGENT_CLIENT": "vscode",
    "HYPOTRAIL_AGENT_VERSION": "0.0.1",
    "HYPOTRAIL_AGENT_MODEL": "a declared model name",
    "HYPOTRAIL_AGENT_GUIDE_SHA256": "ab" * 32,
}
NOT_DECLARED = {"client": None, "version": None, "model": None, "guide_sha256": None, "authenticated": False}


@pytest.fixture
def bike(tmp_path, monkeypatch):
    """A Bike Study with one Attempt, and no declared agent in the environment: (Study, the Attempt's id)."""
    for name in AGENT_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    study, _ = init_study(tmp_path)
    code, payload, err = run_ml(study, "seasonal_7", "dev", "held")
    assert code == 0, (payload, err)
    return study, payload["attempt"]["attempt_id"]


def decide(study, attempt, *more, author="human", request_id="d-1"):
    sequence = write_journal.write_sequence(study)
    return run_json(
        "decide", "--study", study, "--question", "Which Configuration do we keep?", "--option", "seasonal_7", "--author", author,
        "--artifact", attempt, "--request-id", request_id, "--read-sequence", sequence, *more,
    )


def files(study) -> dict:
    return {path.relative_to(study).as_posix(): path.read_bytes() for path in sorted(Path(study).rglob("*")) if path.is_file()}


def test_a_proxy_decision_recorded_through_decide_without_a_source_is_refused_and_nothing_is_written(bike):
    study, attempt = bike
    before = files(study)
    code, payload, _ = decide(study, attempt, author="proxy")
    assert (code, payload.get("error", {}).get("code")) == (2, "RATIONALE_REQUIRED"), payload
    assert files(study) == before
    code, payload, _ = decide(study, attempt, "--source", "", author="proxy")
    assert (code, payload.get("error", {}).get("code")) == (2, "RATIONALE_REQUIRED"), payload


def test_a_proxy_decision_whose_source_is_only_blank_is_refused_and_nothing_is_written(bike):
    study, attempt = bike
    before = files(study)
    code, payload, _ = decide(study, attempt, "--source", "   ", author="proxy")
    assert (code, payload.get("error", {}).get("code")) == (2, "RATIONALE_REQUIRED"), payload
    assert files(study) == before


def test_an_older_proxy_decision_recorded_without_a_source_still_replays_and_writes_nothing(tmp_path):
    study, _ = init_study(tmp_path, examples=before_resampling_examples(tmp_path))
    record = {**json.loads(KEPT_DECISION_1.read_text(encoding="utf-8")), "author": "proxy", "source": None}
    contracts.validate(record)
    (study / "decisions").mkdir()
    (study / "decisions" / KEPT_DECISION_1.name).write_text(json.dumps(record), encoding="utf-8")
    before = files(study)
    flags = [part for cited in record["cited_ids"] for part in ("--artifact", cited)]
    code, payload, err = run_json(
        "decide", "--study", study, "--question", record["question"], "--option", record["option"], "--author", "proxy", *flags,
        "--request-id", record["request_id"], "--read-sequence", write_journal.write_sequence(study),
    )
    assert code == 0, (payload, err)
    assert (payload["replayed"], payload["decision"]) == (True, record)
    assert files(study) == before
    code, payload, _ = run_json(
        "decide", "--study", study, "--question", record["question"], "--option", record["option"], "--author", "proxy", *flags,
        "--request-id", "a-new-one", "--read-sequence", write_journal.write_sequence(study),
    )
    assert (code, payload.get("error", {}).get("code")) == (2, "RATIONALE_REQUIRED"), payload
    assert files(study) == before


def test_a_declared_agent_value_with_a_control_character_or_over_200_characters_is_recorded_as_not_declared(bike, monkeypatch):
    study, attempt = bike
    monkeypatch.setenv("HYPOTRAIL_AGENT_CLIENT", "vscode\nDecision 9: forged")
    monkeypatch.setenv("HYPOTRAIL_AGENT_VERSION", "1" * 201)
    monkeypatch.setenv("HYPOTRAIL_AGENT_MODEL", "a\tmodel")
    code, payload, err = decide(study, attempt)
    assert code == 0, (payload, err)
    assert payload["decision"].get("agent") == NOT_DECLARED
    monkeypatch.setenv("HYPOTRAIL_AGENT_CLIENT", "c" * 200)
    code, payload, err = decide(study, attempt, request_id="d-2")
    assert code == 0, (payload, err)
    assert payload["decision"]["agent"]["client"] == "c" * 200


def test_a_proxy_decision_the_core_is_given_with_neither_a_reason_nor_a_source_is_refused(bike):
    study, attempt = bike
    answer = {
        "question": "Which Configuration do we keep?", "option": "seasonal_7", "author": "proxy", "source": None,
        "cited_ids": [attempt], "question_id": None, "option_id": None, "words": None,
    }
    before = files(study)
    with pytest.raises(InvalidInputError) as refused:
        decisions.decide(study, author="proxy", request_id="engine-1", read_sequence=write_journal.write_sequence(study),
                         prepare_answer=lambda _: answer)
    assert refused.value.code == "RATIONALE_REQUIRED"
    assert files(study) == before


def test_a_proxy_decision_through_decide_keeps_its_stated_rule_as_its_rationale(bike):
    study, attempt = bike
    code, payload, err = decide(study, attempt, "--source", "rule: the lower MAE", author="proxy")
    assert code == 0, (payload, err)
    record = payload["decision"]
    assert record["schema_version"] == "decision/3"
    assert record.get("rationale") == {"origin": "rule", "texts": ["rule: the lower MAE"]}


def test_a_human_decision_keeps_the_person_s_words_as_its_rationale_and_one_without_words_declares_none(bike):
    study, attempt = bike
    code, payload, err = decide(study, attempt, "--words", "I keep the weekly one.", "--words", "It is simpler.")
    assert code == 0, (payload, err)
    assert payload["decision"].get("rationale", "absent") == {"origin": "person", "texts": ["I keep the weekly one.", "It is simpler."]}
    code, payload, err = decide(study, attempt, request_id="d-2")
    assert code == 0, (payload, err)
    assert payload["decision"].get("rationale", "absent") is None


def test_a_decision_of_a_study_with_no_automation_setting_is_accompanied_and_declares_no_guidance_depth(bike):
    study, attempt = bike
    code, payload, err = decide(study, attempt)
    assert code == 0, (payload, err)
    assert (payload["decision"].get("decision_authority"), payload["decision"].get("guidance_depth", "absent")) == ("accompanied", None)


def test_the_declared_agent_is_read_from_the_client_s_environment_and_is_never_authenticated(bike, monkeypatch):
    study, attempt = bike
    code, payload, err = decide(study, attempt)
    assert code == 0, (payload, err)
    assert payload["decision"].get("agent") == NOT_DECLARED
    for name, value in AGENT_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    code, payload, err = decide(study, attempt, request_id="d-2")
    assert code == 0, (payload, err)
    assert payload["decision"].get("agent") == {
        "client": "vscode", "version": "0.0.1", "model": "a declared model name", "guide_sha256": "ab" * 32, "authenticated": False,
    }


def test_the_provenance_is_outside_the_identity_a_repeat_under_another_declared_agent_replays_and_writes_nothing(bike, monkeypatch):
    study, attempt = bike
    sequence = write_journal.write_sequence(study)
    arguments = ("decide", "--study", study, "--question", "Keep it?", "--option", "yes", "--author", "human",
                 "--artifact", attempt, "--request-id", "same", "--read-sequence", sequence)
    first = run_json(*arguments)[1]["decision"]
    before = files(study)
    for name, value in AGENT_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    code, again, err = run_json(*arguments)
    assert code == 0, (again, err)
    assert again["replayed"] is True and again["decision"] == first
    assert files(study) == before


def test_decide_s_text_says_the_agent_is_declared_and_not_authenticated(bike, monkeypatch):
    study, attempt = bike
    monkeypatch.setenv("HYPOTRAIL_AGENT_CLIENT", "vscode")
    sequence = write_journal.write_sequence(study)
    code, out, err = run_cli(
        "decide", "--study", study, "--question", "Keep it?", "--option", "yes", "--author", "proxy", "--source", "rule: the lower MAE",
        "--artifact", attempt, "--request-id", "text-1", "--read-sequence", sequence,
    )
    assert code == 0, err
    provenance = (out.splitlines() + [""])[1]
    assert provenance.startswith("Provenance: decision authority accompanied, guidance depth not declared, rationale by stated rule")
    assert "agent declared, not authenticated: client vscode, version not declared, model not declared, guide not declared" in provenance


def test_a_kept_study_reads_and_replays_as_before_its_decision_holds_no_provenance(tmp_path):
    study = tmp_path / "study"
    shutil.copytree(KEPT_CAMPAIGN / "study", study)
    before = files(study)
    [record] = decisions.records(study)
    assert record["schema_version"] == "decision/1" and not set(decisions.PROVENANCE_FIELDS) & set(record)
    [row] = decisions.history(study)
    assert {key: row[key] for key in record} == record and not set(decisions.PROVENANCE_FIELDS) & set(row)
    argv = shlex.split((KEPT_CAMPAIGN / "commands" / "decide-rule.argv").read_text(encoding="utf-8"))
    arguments = argv[argv.index("decide"):]
    arguments[arguments.index("--study") + 1] = str(study)
    code, payload, err = run_json(*arguments)
    assert code == 0, (payload, err)
    assert payload["replayed"] is True and payload["decision"] == record
    assert files(study) == before
    assert json.loads(next((study / "decisions").glob("*.json")).read_bytes()) == record


def test_a_declared_guide_digest_that_is_no_sha256_is_refused_before_anything_is_written(bike, monkeypatch):
    study, attempt = bike
    monkeypatch.setenv("HYPOTRAIL_AGENT_GUIDE_SHA256", "not a digest")
    before = files(study)
    code, payload, _ = decide(study, attempt)
    error = payload.get("error", {})
    assert (code, error.get("code")) == (2, "INVALID_ARGUMENTS") and "digest of the guide file" in error["message"], payload
    assert files(study) == before


def test_a_kept_decision_2_record_still_validates_and_holds_no_provenance():
    [path] = (ROOT / "tests" / "fixtures" / "decision_2_before_file_relayed").glob("*.json")
    record = json.loads(path.read_bytes())
    contracts.validate(record)
    assert record["schema_version"] == "decision/2" and not set(decisions.PROVENANCE_FIELDS) & set(record)
    assert decisions.provenance_text(record) == (
        "decision authority not declared, guidance depth not declared, rationale not declared; "
        "agent declared, not authenticated: client not declared, version not declared, model not declared, guide not declared"
    )
