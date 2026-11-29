"""Run the extension's draft check against the real CLI on a synthetic Study."""

import io
import json

import pytest
from _study_helpers import run_json
from test_decide_journey import first_pause
from test_journey_answer import snapshot
from test_run_tool_end_to_end import the_tool
from test_tabular_init import inputs


DRAFT = "Our limit is 6,123 mpg. The recorded MAE was 9,876 mpg."
USER_TEXT = "Our limit is 6,123 mpg."


@pytest.mark.parametrize("with_words", [False, True])
def test_the_extension_checks_the_draft_and_relays_the_cli_findings(first_pause, with_words):
    study, _ = first_pause
    before = snapshot(study)
    given = {"study": str(study), "text": DRAFT}
    if with_words:
        given["user_text"] = USER_TEXT

    result = the_tool(study.parent, given, tool="hypotrail_check_text")

    payload = json.loads(result["text"])
    assert set(payload) == {"findings"}
    expected = ["9,876"] if with_words else ["6,123", "9,876"]
    assert [(finding["code"], finding["number"]) for finding in payload["findings"]] == [
        ("untraceable_number", number) for number in expected
    ]
    options = ["--user-text-stdin"] if with_words else []
    assert result["calls"] == [["numbers", "check", f"--study={study}", "--text=-", *options, "--json"]]
    assert snapshot(study) == before


def test_raw_stdin_and_file_for_persons_words_keep_their_contract(first_pause, tmp_path, monkeypatch):
    study, _ = first_pause
    user_file = tmp_path / "words.txt"
    user_file.write_text(USER_TEXT, encoding="utf-8")
    command = ("numbers", "check", "--study", study, "--text", "-")
    monkeypatch.setattr("sys.stdin", io.StringIO(DRAFT))
    code, payload, err = run_json(*command)
    assert code == 0 and err == ""
    assert [finding["number"] for finding in payload["findings"]] == ["6,123", "9,876"]
    monkeypatch.setattr("sys.stdin", io.StringIO(DRAFT))
    code, payload, err = run_json(*command, "--user-text", user_file)
    assert code == 0 and err == ""
    assert [finding["number"] for finding in payload["findings"]] == ["9,876"]


@pytest.mark.parametrize("envelope", [
    '{"text":"PRIVATE_SYNTHETIC_MARKER"',
    '{"text":"PRIVATE_SYNTHETIC_MARKER","user_text":[]}',
    '{"text":"PRIVATE_SYNTHETIC_MARKER","user_text":"","unexpected":""}',
    '{"text":"PRIVATE_SYNTHETIC_MARKER","text":"","user_text":""}',
    '{"text":"","user_text":"PRIVATE_SYNTHETIC_MARKER","user_text":""}',
])
def test_invalid_bundle_does_not_echo_input_and_writes_nothing(first_pause, monkeypatch, envelope):
    study, _ = first_pause
    before = snapshot(study)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(envelope.encode()), encoding="ascii"))

    code, payload, err = run_json("numbers", "check", "--study", study, "--text", "-", "--user-text-stdin")

    assert code == 2 and payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert payload["error"]["message"] == "Give one JSON object with string text and user_text fields on standard input."
    assert "PRIVATE_SYNTHETIC_MARKER" not in json.dumps(payload) + err
    assert snapshot(study) == before


@pytest.mark.parametrize("options", [
    ("--text", "synthetic-draft.txt", "--user-text-stdin"),
    ("--text", "-", "--user-text", "synthetic-user.txt", "--user-text-stdin"),
])
def test_conflicting_input_sources_refuse_before_consuming_stdin(first_pause, monkeypatch, options):
    study, _ = first_pause
    before = snapshot(study)

    class Unreadable:
        def read(self, *_args):
            pytest.fail("a conflict in the input flags must precede reading")

    monkeypatch.setattr("sys.stdin", Unreadable())
    code, payload, _ = run_json("numbers", "check", "--study", study, *options)
    assert code == 2 and payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert payload["error"]["message"] == "Use --user-text-stdin with --text=- and without --user-text."
    assert snapshot(study) == before


def test_protected_study_refuses_before_reading_the_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr("hypotrail.core.study.read_spec", lambda _path: {"domain": "ranking", "partition": "held_out"})

    class Unreadable:
        def read(self, *_args):
            pytest.fail("the check must refuse before reading input")

    monkeypatch.setattr("sys.stdin", Unreadable())
    code, payload, _ = run_json("numbers", "check", "--study", tmp_path, "--text", "-", "--user-text-stdin")
    assert code == 2 and payload["error"]["code"] == "RANKING_HELD_OUT_REFUSED"


def test_the_bundle_is_utf8_independently_of_the_text_decoder(first_pause, monkeypatch):
    study, _ = first_pause
    value = {"text": "🚲 " + DRAFT, "user_text": "🚲 " + USER_TEXT}
    encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(encoded), encoding="ascii"))
    code, payload, err = run_json("numbers", "check", "--study", study, "--text", "-", "--user-text-stdin")
    assert code == 0 and err == ""
    assert [finding["number"] for finding in payload["findings"]] == ["9,876"]
