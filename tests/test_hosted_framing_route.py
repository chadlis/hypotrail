"""Exercise the framing route with synthetic worker responses."""

import json
from pathlib import Path
import re
import subprocess
import sys
from textwrap import dedent

import pytest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/protected-parity.yml").read_text(encoding="utf-8")


def step(name):
    _, found, tail = WORKFLOW.partition(f"      - name: {name}\n")
    assert found
    return re.split(r"\n      - ", tail, maxsplit=1)[0]


def test_admitted_framing_stage_preserves_the_protected_input_boundary():
    stage = step("Stage the pinned public development framing oracle")
    assert "steps.component.outputs.profile == 'tabular-framing'" in stage
    assert "trusted/scripts/parity/run_hosted_tabular_framing.py stage" in stage
    assert "trusted/tests/fixtures/parity/reference-en" in stage
    assert "PARITY_LEARNING_READ_TOKEN" not in stage
    assert "workflow_run.head_repository.id == github.event.repository.id" in WORKFLOW
    assert "pull_request_target" not in WORKFLOW
    checkout = (ROOT / "scripts/parity/verify_hosted_checkout.py").read_text(encoding="utf-8")
    # The route admits exactly one candidate, T19's #468 (D-618 recut; dormant before it).
    assert checkout.count('"tabular-framing"') == 1 and '    "468": (\n        "tabular-framing",' in checkout
    fetch = step("Retrieve and verify only the approved private inputs")
    assert "startsWith(steps.component.outputs.profile, 'tabular-') && 'development'" in fetch
    assert "secrets.PARITY_LEARNING_READ_TOKEN" in fetch
    absent = step("Verify that an absent credential blocks retrieval")
    assert 'PARITY_LEARNING_READ_TOKEN: ""' in absent and 'test ! -e "$RUNNER_TEMP/parity-inputs"' in absent
    assert WORKFLOW.index(absent) < WORKFLOW.index(fetch) < WORKFLOW.index(stage)


@pytest.mark.parametrize(("control", "expected"), [
    ("pass", (0, "T19_FRAMING_PASS\nT19_FRAMING_MISMATCH_DETECTED\n")),
    ("worker-refusal", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("missing-framing_oracle", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("missing-t11_assignment", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("missing-t13_development", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("missing-workload", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("symlink-workload", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("accepted", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("leak", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    ("diagnosed", (1, "T19_FRAMING_FAILED stage=advance-train_eda cause=timeout\nTABULAR_DEVELOPMENT_REFUSED\n")),
    ("diagnosed-leak", (1, "TABULAR_DEVELOPMENT_REFUSED\n")),
    *(
        (f"line:T19_FRAMING_FAILED stage={stage} cause=exit", (1, f"T19_FRAMING_FAILED stage={stage} cause=exit\nTABULAR_DEVELOPMENT_REFUSED\n"))
        for stage in ("inputs", "state-01", "state-10", "decide-08", "advance-split", "advance-structural_eda")
    ),
    *(
        (f"line:{line}", (1, "TABULAR_DEVELOPMENT_REFUSED\n"))
        for line in (
            "T19_FRAMING_FAILED stage=state-11 cause=exit", "T19_FRAMING_FAILED stage=state-00 cause=exit",
            "T19_FRAMING_FAILED stage=decide-07 cause=exit", "T19_FRAMING_FAILED stage=decide-09 cause=exit",
            "T19_FRAMING_FAILED stage=advance-models cause=exit", "T19_FRAMING_FAILED stage=advance-train_eda2 cause=exit",
            "T19_FRAMING_FAILED stage=secret cause=exit", "T19_FRAMING_FAILED stage=inputs cause=leaked",
            "T19_FRAMING_FAILED stage=inputs cause=exitx", "T19_FRAMING_FAILED stage=inputs cause=exit 23.53",
            "T19_FRAMING_FAILED stage=inputs  cause=exit", "t19_framing_failed stage=inputs cause=exit",
        )
    ),
])
def test_real_shell_routes_framing_with_readonly_mounts_and_fixed_verdicts(tmp_path, control, expected):
    replay = step("Replay the development Configurations in the offline worker")
    script = dedent(replay.split("        run: |\n", 1)[1])
    assert "PARITY_LEARNING_READ_TOKEN" not in replay
    trusted = tmp_path / "trusted/scripts/parity"
    trusted.mkdir(parents=True)
    (trusted / "t13_development_pin.json").write_text(json.dumps({"sha256": "0" * 64}))
    scratch = tmp_path / "parity-inputs"
    scratch.mkdir()
    for name in ("framing_oracle", "t11_assignment", "t13_development"):
        if control != f"missing-{name}":
            (scratch / name).write_bytes(b"synthetic input")
    workload = tmp_path / "candidate/examples/auto_mpg/workload.json"
    workload.parent.mkdir(parents=True)
    if control == "symlink-workload":
        target = tmp_path / "synthetic-workload.json"
        target.write_text("{}")
        workload.symlink_to(target)
    elif control != "missing-workload":
        workload.write_text("{}")
    docker = tmp_path / "docker"
    docker.write_text('''#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
if args[0] == "rm":
    raise SystemExit(0)
with open(os.environ["TRACE"], "a") as trace:
    trace.write(json.dumps(args) + "\\n")
assert "PARITY_LEARNING_READ_TOKEN" not in os.environ
mode = args[args.index("/trusted/scripts/parity/run_hosted_tabular_framing.py") + 1]
if mode == "replay" and os.environ["CONTROL"].startswith("line:"):
    print(os.environ["CONTROL"][5:])
    raise SystemExit(1)
if mode == "replay" and os.environ["CONTROL"] == "diagnosed":
    print("T19_FRAMING_FAILED stage=advance-train_eda cause=timeout")
    raise SystemExit(1)
if mode == "replay" and os.environ["CONTROL"] == "diagnosed-leak":
    print("T19_FRAMING_FAILED stage=advance-train_eda cause=timeout 23.53")
    raise SystemExit(1)
if os.environ["CONTROL"] == "worker-refusal":
    print("Synthetic suppressed diagnostic", file=sys.stderr)
    raise SystemExit(1)
if mode == "replay" or os.environ["CONTROL"] == "accepted":
    print("T19_FRAMING_PASS")
    raise SystemExit(0)
print("T19_FRAMING_MISMATCH", file=sys.stderr)
if os.environ["CONTROL"] == "leak":
    print("Synthetic suppressed diagnostic")
raise SystemExit(1)
''')
    docker.chmod(0o700)
    trace = tmp_path / "trace"
    result = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=False,
        env={"PATH": f"{tmp_path}:{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin", "TRACE": str(trace), "CONTROL": control,
             "PROFILE": "tabular-framing", "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1",
             "RUNNER_TEMP": str(tmp_path), "GITHUB_WORKSPACE": str(tmp_path)},
    )
    assert (result.returncode, result.stdout, result.stderr) == (*expected, "")
    if control.startswith(("missing-", "symlink-")):
        assert not trace.exists()
        return
    invocations = [json.loads(line) for line in trace.read_text().splitlines()]
    assert len(invocations) == (1 if control in ("worker-refusal", "diagnosed", "diagnosed-leak") or control.startswith("line:") else 2)
    for mode, args in zip(("replay", "probe"), invocations):
        assert "--read-only" in args and "--log-driver" in args
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--cap-drop") + 1] == "ALL"
        assert args[args.index("--security-opt") + 1] == "no-new-privileges"
        expected_inputs = {"/inputs/workload.json", "/inputs/assignment.csv", "/inputs/development.csv", "/inputs/framing-oracle.json"}
        mounts = [argument for argument in args if argument.startswith("type=bind,")]
        assert all(mount.endswith(",readonly") for mount in mounts)
        assert {mount.split("target=")[1].split(",")[0] for mount in mounts if "target=/inputs/" in mount} == expected_inputs
        assert args[-8:] == [
            "/trusted/scripts/parity/run_hosted_tabular_framing.py", mode, "/candidate/src", "/inputs/workload.json",
            "/inputs/assignment.csv", "/inputs/development.csv", "0" * 64, "/inputs/framing-oracle.json",
        ]
