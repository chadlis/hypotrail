"""Verify the sealed synthetic fixtures used to build panel views."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "synthesize_states.py"


def synthesize(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True, timeout=30)


def keys(value):
    if isinstance(value, dict):
        yield from value
        for item in value.values():
            yield from keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys(item)


def test_synthetic_fixtures_are_reproducible_sealed_views(tmp_path):
    destination = tmp_path / "synthetic"
    written = synthesize("--out", destination)
    assert written.returncode == 0, written.stderr
    assert synthesize("--out", destination, "--check").returncode == 0

    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["kept_read"] is False
    entries = manifest["states"]
    assert [int(entry["state"].split("-")[0]) for entry in entries] == list(range(1, 15))
    for entry in entries:
        state = json.loads((destination / f"{entry['state']}.journey.json").read_text())
        assert state["schema_version"] == "journey/1"
        assert state["pills"]["final_test"]["state"] == "sealed"
        assert state["pills"]["final_test"]["exposures"] == 0
        assert {"row_keys", "rowKeys", "sample", "data_card"}.isdisjoint(keys(state))
        capture = json.loads((ROOT / entry["source"]).read_text())
        assert state["pause"]["question"] == capture["summary"]["next_action"]["pause"]["question"]

    (destination / "manifest.json").write_text("{}")
    drifted = synthesize("--out", destination, "--check")
    assert drifted.returncode == 1
    assert "SYNTHETIC_DRIFT: manifest.json" in drifted.stderr


def test_synthetic_generation_refuses_metadata_that_records_a_final_test_opening(tmp_path):
    source = tmp_path / "reference"
    source.mkdir()
    capture = {"digest": {"final_test": {"status": "opened"}, "ledger": {"final_test": {"openings": 1}}}}
    (source / "01-discover_data.json").write_text(json.dumps(capture))
    destination = tmp_path / "synthetic"
    result = synthesize("--reference", source, "--out", destination)
    assert result.returncode == 2
    assert "capture records a final-test opening" in result.stderr
    assert not destination.exists()


def test_synthetic_generation_refuses_a_mixed_destination(tmp_path):
    destination = tmp_path / "synthetic"
    destination.mkdir()
    extra = destination / "extra.json"
    extra.write_text("{}")
    result = synthesize("--out", destination)
    assert result.returncode == 2
    assert "SYNTHETIC_OUTPUT_NOT_CLEAN: extra.json" in result.stderr
    assert list(destination.iterdir()) == [extra]
