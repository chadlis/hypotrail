"""Synthetic journey states for building wave-4 panel views before T19b keeps real reads.

Each synthetic state is a `journey/1` object derived from one committed English
capture of the old engine. It is an input for building panel views only. It is
never an acceptance read: the kept reads of T19b replace it.
"""

import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

from _study_helpers import ROOT, run_cli
from test_tabular_init import initialize, inputs  # noqa: F401  (pytest fixture)


SCRIPT = ROOT / "scripts" / "parity" / "synthesize_states.py"
REFERENCE = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
SYNTHETIC = ROOT / "tests" / "fixtures" / "parity" / "synthetic"
STATES = [
    "01-discover_data", "02-prediction_time-pause", "03-feature_availability-pause", "04-split-pause",
    "05-error_metric-pause", "06-success_criterion-pause", "07-structural_eda-run", "08-preprocessing-pause",
    "09-train_eda-run", "10-train_eda-read", "11-models-run", "12-model_variant-pause", "13-model_choice-run",
    "14-model_choice-pause", "15-final_test-run", "16-final_test-pause", "17-conclusion-pause", "18-done",
]
LONGEST_LIST = 20


def synthetic(name):
    return json.loads((SYNTHETIC / f"{name}.journey.json").read_text(encoding="utf-8"))


def numbers(value):
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from numbers(item)
    elif isinstance(value, list):
        for item in value:
            yield from numbers(item)


def longest_list(value):
    if isinstance(value, dict):
        return max((longest_list(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return max([len(value), *(longest_list(item) for item in value)])
    return 0


def keys_of(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys_of(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys_of(item)


def test_the_committed_synthetic_states_are_the_generators_output():
    result = subprocess.run([sys.executable, "-I", str(SCRIPT), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(path.name for path in SYNTHETIC.glob("*.journey.json")) == sorted(f"{name}.journey.json" for name in STATES)
    manifest = json.loads((SYNTHETIC / "manifest.json").read_text(encoding="utf-8"))
    assert [entry["state"] for entry in manifest["states"]] == STATES
    assert manifest["kept_read"] is False


def test_a_drifted_or_missing_state_is_refused(tmp_path):
    program = runpy.run_path(str(SCRIPT))
    out = tmp_path / "out"
    shutil.copytree(SYNTHETIC, out)
    drifted = out / "04-split-pause.journey.json"
    drifted.write_text(drifted.read_text(encoding="utf-8").replace('"Split"', '"Splat"', 1), encoding="utf-8")
    assert program["main"](["--check", "--out", str(out)]) == 1
    (out / "04-split-pause.journey.json").unlink()
    assert program["main"](["--check", "--out", str(out)]) == 1
    shutil.rmtree(out)
    shutil.copytree(SYNTHETIC, out)
    assert program["main"](["--check", "--out", str(out)]) == 0
    (out / "stray.txt").write_text("", encoding="utf-8")
    assert program["main"](["--check", "--out", str(out)]) == 1
    reference = tmp_path / "reference"
    reference.mkdir()
    assert program["main"](["--reference", str(reference), "--out", str(tmp_path / "other")]) == 2
    assert not (tmp_path / "other").exists()


def test_every_number_of_a_synthetic_state_is_a_number_of_its_english_capture():
    for name in STATES:
        source = set(numbers(json.loads((REFERENCE / f"{name}.json").read_text(encoding="utf-8"))))
        assert [value for value in numbers(synthetic(name)) if value not in source] == [], name


def test_a_synthetic_state_holds_aggregates_only():
    for name in STATES:
        state = synthetic(name)
        assert longest_list(state) <= LONGEST_LIST, name
        assert {"row_keys", "rowKeys", "sample", "data_card"}.isdisjoint(keys_of(state)), name


def test_each_synthetic_pause_keeps_the_english_capture_of_its_state():
    for name in STATES:
        old = json.loads((REFERENCE / f"{name}.json").read_text(encoding="utf-8"))["summary"]["next_action"]["pause"]
        pause = synthetic(name)["pause"]
        assert pause["kind"] == old["kind"], name
        assert pause["question"] == old["question"], name
        assert {key: pause["position"][key] for key in ("step_id", "completed", "total")} == old["position"], name
        assert [(item["id"], item["label"], item["recommended"]) for item in pause["options"]] == [
            (option, old["option_labels"][option], option == old["recommended_option"]) for option in old["options"]
        ], name


def test_the_old_junior_digest_goes_to_the_digest_the_proposal_or_then():
    first, split, quality = (synthetic(name)["pause"] for name in ("01-discover_data", "04-split-pause", "07-structural_eda-run"))
    assert first["digest"][0]["text"].startswith("Step 0, discover the data.") and first["proposal"] is None
    assert split["proposal"].startswith('Proposal on the split: "') and split["digest"] == []
    assert split["value"]["words"] in split["proposal"]
    assert quality["then"]["text"][0]["text"].startswith("Next: the data quality check") and quality["digest"] == []


def test_the_moments_and_step_states_follow_the_capture():
    done = synthetic("18-done")
    assert done["steps"]["current"] is None and done["cards"]["current"] is None
    assert [step["state"] for step in done["steps"]["list"]] == ["done"] * 14
    split = synthetic("04-split-pause")
    assert split["steps"]["current"] == {"step": "split", "n": 4}
    assert split["cards"]["current"] == 4
    assert [moment["id"] for moment in split["steps"]["moments"]] == ["frame", "evidence", "compare", "conclude"]
    assert [step["state"] for step in split["steps"]["list"]][:5] == ["done", "done", "done", "current", "upcoming"]
    assert split["cards"]["steps"][3]["moment"] == "frame"
    assert split["cards"]["steps"][3]["questions"][0]["chart_data"]["strata"][0] == {"development": 70, "sealed": 17, "stratum": 1}


def test_a_synthetic_state_has_the_key_shape_of_the_real_journey_read(tmp_path, inputs):  # noqa: F811
    folder = tmp_path / "study"
    initialize(inputs, folder)
    code, out, err = run_cli("journey", "--study", folder, "--part", "all", "--json")
    assert code == 0 and err == ""
    real = json.loads(out)
    state = synthetic("01-discover_data")

    def shape(read):
        return {
            "top": set(read), "steps": set(read["steps"]), "step": set(read["steps"]["list"][0]),
            "moment": set(read["steps"]["moments"][0]), "pause": set(read["pause"]),
            "position": set(read["pause"]["position"]), "option": set(read["pause"]["options"][0]),
            "cards": set(read["cards"]), "card": set(read["cards"]["steps"][0]),
            "picture": set(read["cards"]["steps"][0]["picture"]), "ledger": set(read["ledger"]),
            "pills": set(read["pills"]), "final_test": set(read["pills"]["final_test"]),
            "defensible": set(read["pills"]["defensible"]),
        }

    assert shape(state) == shape(real)
    for name in STATES:
        other = synthetic(name)
        assert set(other) == set(real), name
        assert set(other["pause"]) == set(real["pause"]) and set(other["pause"]["position"]) == set(real["pause"]["position"]), name
        assert set(other["steps"]) == set(real["steps"]) and set(other["cards"]) == set(real["cards"]), name
        assert all(set(step) == set(real["steps"]["list"][0]) for step in other["steps"]["list"]), name
        assert all(set(card) == set(real["cards"]["steps"][0]) for card in other["cards"]["steps"]), name
    assert {key: state[key] for key in ("schema_version", "language")} == {key: real[key] for key in ("schema_version", "language")}
    assert state["cards"]["schema_version"] == real["cards"]["schema_version"]
    assert state["pause"]["schema_version"] == real["pause"]["schema_version"]
