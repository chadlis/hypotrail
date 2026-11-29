import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "scripts" / "parity" / "verify_hosted_journey.py"
REFERENCE = ROOT / "tests" / "fixtures" / "parity" / "reference-en" / "01-discover_data.json"


@pytest.fixture
def read():
    return {
        "ok": True,
        "schema_version": "journey/1",
        "language": "en",
        "pause": {
            "schema_version": "journey-pause/1",
            "id": "discover_data",
            "kind": "action",
            "position": {"step_id": "discover_data", "n": 1, "total": 1, "completed": 0},
            "question": "The data card is shown. Shall we move on to the prediction moment?",
            "options": [
                {"id": "continue", "label": "Let's continue", "recommended": True},
                {"id": "explain", "label": "Explain first", "recommended": False},
            ],
        },
    }


def run(candidate, *flags, reference=REFERENCE):
    return subprocess.run(
        [sys.executable, "-I", VERIFIER, "--reference", reference, "--candidate", candidate, *flags],
        capture_output=True, check=False, timeout=5,
    )


def assert_verdict(result, returncode, stdout):
    assert (result.returncode, result.stdout, result.stderr) == (returncode, stdout, b"")


def test_exact_read_matches_public_legacy_pause_and_probe_catches_mutation(tmp_path, read):
    output = tmp_path / "candidate.json"
    output.write_text(json.dumps(read), encoding="utf-8")
    assert_verdict(run(output), 0, b"JOURNEY_MATCH\n")
    assert_verdict(run(output, "--probe-mismatch"), 0, b"JOURNEY_MATCH\nJOURNEY_MISMATCH_DETECTED\n")


@pytest.mark.parametrize(("field", "value"), [
    ("kind", "decision"),
    ("question", "synthetic private marker"),
    ("position", {"step_id": "discover_data", "n": 1, "total": 14, "completed": 0}),
    ("position", {"step_id": "discover_data", "n": True, "total": 1, "completed": 0}),
    ("options", [
        {"id": "explain", "label": "Explain first", "recommended": False},
        {"id": "continue", "label": "Let's continue", "recommended": True},
    ]),
    ("options", [
        {"id": "continue", "label": "Let's continue", "recommended": 1},
        {"id": "explain", "label": "Explain first", "recommended": False},
    ]),
    ("options", [
        {"id": "continue", "label": "Let's continue", "recommended": True},
        {"id": "explain", "label": "synthetic private marker", "recommended": False},
    ]),
])
def test_wrong_pause_fails_without_echoing_input(tmp_path, read, field, value):
    read["pause"][field] = value
    output = tmp_path / "candidate.json"
    output.write_text(json.dumps(read), encoding="utf-8")
    assert_verdict(run(output, "--probe-mismatch"), 1, b"JOURNEY_MISMATCH\n")


def test_wrong_schema_or_language_is_invalid(tmp_path, read):
    output = tmp_path / "candidate.json"
    read["language"] = "fr"
    output.write_text(json.dumps(read), encoding="utf-8")
    assert_verdict(run(output), 2, b"JOURNEY_CANDIDATE_INVALID\n")


def test_pause_limit_covers_whole_raw_cli_output(tmp_path, read):
    output = tmp_path / "candidate.json"
    raw = json.dumps(read).encode("utf-8")
    exact_limit = raw.ljust(6000, b" ")
    output.write_bytes(exact_limit)
    assert_verdict(run(output), 0, b"JOURNEY_MATCH\n")
    output.write_bytes(exact_limit + b" ")
    assert_verdict(run(output), 2, b"JOURNEY_CANDIDATE_INVALID\n")


def test_missing_invalid_or_ambiguous_evidence_fails_closed(tmp_path, read):
    output = tmp_path / "candidate.json"
    assert_verdict(run(output), 2, b"JOURNEY_CANDIDATE_INVALID\n")
    output.write_bytes(b'{"pause":null,"pause":' + json.dumps(read["pause"]).encode("utf-8") + b"}")
    assert_verdict(run(output), 2, b"JOURNEY_CANDIDATE_INVALID\n")
    output.write_bytes(b"\xff")
    assert_verdict(run(output), 2, b"JOURNEY_CANDIDATE_INVALID\n")
    output.write_text(json.dumps(read), encoding="utf-8")
    assert_verdict(run(output, reference=tmp_path / "missing"), 2, b"JOURNEY_REFERENCE_INVALID\n")
