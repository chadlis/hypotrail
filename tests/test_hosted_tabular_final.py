"""The protected T18 final replay script, on an invented source file only (no final-test row is real here)."""

import contextlib
import csv
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import pytest

from hypotrail.core import canonical

pytest.importorskip("hypotrail.ml.tabular.final_test")

ROOT = Path(__file__).resolve().parent.parent
PARITY = ROOT / "scripts" / "parity"
sys.path.insert(0, str(PARITY))
import run_hosted_tabular_final as final_replay  # noqa: E402

FINAL = {7: 16.03125, 8: 20.03125}


def _line(item, mpg, horsepower="50.0"):
    return f'{mpg:<6} {item}   100.0      {horsepower}      2100.      {1000 - item}.0   77  1\t"synthetic car {item}"'


@pytest.fixture
def inputs(tmp_path):
    source = ("\n".join(_line(item, FINAL.get(item, 2 * item + 1), "?" if item == 3 else "50.0") for item in range(1, 9)) + "\n").encode()
    assignment = ("row_id,partition,fold\n" + "".join(
        f"L{item},dev,{(item - 1) // 3 + 1}\n" for item in range(1, 7)
    ) + "L7,public_check,\nL8,public_check,\n").encode()
    declaration = json.loads((ROOT / "examples" / "auto_mpg" / "workload.json").read_bytes())
    declaration["memberships"] = {"sha256": hashlib.sha256(assignment).hexdigest(), "dev": 6, "public_check": 2, "folds": 2}
    # The development export as the T13 producer writes it, built here independently of the script.
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("row_id", "fold", *final_replay.COLUMNS))
    for item in range(1, 7):
        writer.writerow((f"L{item}", (item - 1) // 3 + 1, 2 * item + 1, item, "100.0", "" if item == 3 else "50.0",
                         "2100.", f"{1000 - item}.0", "77", "1", f"synthetic car {item}"))
    development = out.getvalue().encode()
    files = {}
    for name, data in (("workload.json", canonical.dumps(declaration)), ("assignment.csv", assignment),
                       ("development.csv", development), ("source.data", source)):
        files[name] = tmp_path / name
        files[name].write_bytes(data)
    return files, declaration


def expected(declaration):
    from hypotrail.ml.tabular import intervals

    targets = {f"L{item}": value for item, value in FINAL.items()}
    resampling = declaration["resampling"]
    report = intervals.paired_bootstrap(
        targets, {"control": {"L7": 8.0, "L8": 8.0}, "candidate": {"L7": 15.0, "L8": 17.0}},
        resampling["replicates"], resampling["seed"], level=resampling["level"],
    )
    reduction = report["relative_reductions"]["candidate"]["mae"]
    return [report["models"]["candidate"]["mae"], report["models"]["control"]["mae"],
            reduction["point"], reduction["low"], reduction["high"]]


def run(files, values, *, source_pin=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = final_replay.main([
            str(ROOT / "src"), files["workload.json"], files["assignment.csv"], files["development.csv"],
            hashlib.sha256(files["development.csv"].read_bytes()).hexdigest(), files["source.data"],
            source_pin or hashlib.sha256(files["source.data"].read_bytes()).hexdigest(),
            *map(repr, values),
        ])
    return code, out.getvalue(), err.getvalue()


def test_the_replay_prints_only_its_fixed_verdict(inputs):
    files, declaration = inputs
    code, out, err = run(files, expected(declaration))
    assert (code, out, err) == (0, "T18_FINAL_PASS\n", "")


@pytest.mark.parametrize("index", range(5))
def test_any_aggregate_that_differs_from_the_reference_is_refused_without_its_value(inputs, index):
    files, declaration = inputs
    values = expected(declaration)
    values[index] += 1e-6
    code, out, err = run(files, values)
    assert (code, out, err) == (1, "", "T18_FINAL_REFUSED\n")


def test_a_source_that_does_not_match_its_pin_is_refused(inputs):
    files, declaration = inputs
    code, out, err = run(files, expected(declaration), source_pin="0" * 64)
    assert (code, out, err) == (1, "", "T18_FINAL_REFUSED\n")


def test_a_transform_that_does_not_rebuild_the_development_export_is_refused(inputs):
    files, declaration = inputs
    source = files["source.data"].read_bytes().replace(b'"synthetic car 2"', b'"synthetic  car 2"')
    files["source.data"].write_bytes(source)
    code, out, err = run(files, expected(declaration))
    assert (code, out, err) == (1, "", "T18_FINAL_REFUSED\n")


def test_the_source_pin_is_the_public_uci_lock():
    lock = json.loads((ROOT / "examples" / "auto_mpg" / "uci-data-sources.lock.json").read_bytes())
    pin = json.loads((PARITY / "t18_final_source_pin.json").read_bytes())
    assert set(pin) == {"path", "commit", "sha256"}
    assert pin["sha256"] == lock["sources"][0]["sha256"]
    assert re.fullmatch(r"[0-9a-f]{40}", pin["commit"]) and pin["path"].endswith("/auto-mpg.data")


def test_no_development_replay_can_open_the_final_rows():
    """D-459: "un test vérifie que le job de développement ne peut pas l'ouvrir".

    This checks that no development route stages or names the final source. The development workers do hold the
    whole T11 assignment, so their guarantee that no final row leaves is the one below: every worker is offline and
    only a fixed verdict leaves it.
    """
    for script in PARITY.glob("*.py"):
        if script.name in ("run_hosted_tabular_final.py", "fetch_private_inputs.py"):
            continue
        text = script.read_text(encoding="utf-8")
        for marker in ("HYPOTRAIL_TABULAR_FINAL", "t18_source", "read_final(", "run_hosted_tabular_final"):
            assert marker not in text, (script.name, marker)
    import fetch_private_inputs

    assert all("t18_source" not in roles for profile, roles in fetch_private_inputs.INPUT_PROFILES.items() if profile != "final")
    assert fetch_private_inputs.INPUT_PROFILES["final"] == ("t11_assignment", "t13_development", "t18_source")


def test_only_the_final_profile_of_the_workflow_stages_the_source():
    workflow = (ROOT / ".github" / "workflows" / "protected-parity.yml").read_text(encoding="utf-8")
    steps = workflow.split("\n      - ")
    staged = [step for step in steps if "t18_source" in step or "PARITY_FINAL_SOURCE_PIN" in step or "run_hosted_tabular_final" in step]
    assert staged, "the final replay is wired"
    for step in staged:
        assert "tabular-final" in step, step.splitlines()[0]


def test_only_the_final_profile_stages_the_source(tmp_path):
    import fetch_private_inputs

    pin = {"path": "a/source.data", "commit": "0" * 40, "sha256": "0" * 64}
    for profile in ("all", "references", "development"):
        with pytest.raises(fetch_private_inputs.Invalid):
            fetch_private_inputs.stage("token", "index.json", "ref", "0" * 64, tmp_path / profile, profile=profile,
                                       development=pin if profile == "development" else None, source=pin)
    with pytest.raises(fetch_private_inputs.Invalid):
        fetch_private_inputs.stage("token", "index.json", "ref", "0" * 64, tmp_path / "final", profile="final", development=pin)
    assert not any(tmp_path.iterdir())


def test_every_tabular_worker_is_offline_and_only_a_fixed_verdict_leaves_it():
    workflow = (ROOT / ".github" / "workflows" / "protected-parity.yml").read_text(encoding="utf-8")
    step = workflow[workflow.index("- name: Replay the development Configurations in the offline worker"):]
    step = step[:step.index("\n      - name:")]
    assert "--read-only --network none" in step and "--log-driver none" in step
    assert 'if ! verdict=$(run_worker "${command[@]}" 2>/dev/null) || [[ "$verdict" != "$expected" ]]; then' in step
    assert "printf '%s\\n' \"$verdict\"" in step
