"""The protected T18 final replay script, on an invented source file only (no final-test row is real here)."""

import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import re
import sys
from pathlib import Path

import pytest

from hypotrail.core import canonical

# Only the replay tests run the candidate's product code. The D-459 and worker tests below run everywhere.
needs_candidate = pytest.mark.skipif(
    importlib.util.find_spec("hypotrail.ml.tabular.final_test") is None,
    reason="the T18 candidate (chadlis/hypotrail#463) is not on this branch",
)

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


@needs_candidate
def test_the_replay_prints_only_its_fixed_verdict(inputs):
    files, declaration = inputs
    code, out, err = run(files, expected(declaration))
    assert (code, out, err) == (0, "T18_FINAL_PASS\n", "")


@needs_candidate
@pytest.mark.parametrize("index", range(5))
def test_any_aggregate_that_differs_from_the_reference_is_refused_without_its_value(inputs, index):
    files, declaration = inputs
    values = expected(declaration)
    values[index] += 1e-6
    code, out, err = run(files, values)
    assert (code, out, err) == (1, "", "T18_FINAL_REFUSED\n")


@needs_candidate
def test_a_source_that_does_not_match_its_pin_is_refused(inputs):
    files, declaration = inputs
    code, out, err = run(files, expected(declaration), source_pin="0" * 64)
    assert (code, out, err) == (1, "", "T18_FINAL_REFUSED\n")


@needs_candidate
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


WORKFLOW = ROOT / ".github" / "workflows" / "protected-parity.yml"
FINAL_MARKERS = ("t18_source", "source.data", "t18_final_source_pin", "PARITY_FINAL_SOURCE_PIN", "run_hosted_tabular_final")


def _step(workflow, name):
    step = workflow[workflow.index(f"- name: {name}"):]
    return step[:step.index("\n      - ")] if "\n      - " in step else step


def _case_arms(script):
    """The arms of the replay step's `case "$PROFILE" in` block, by label, each with its own text."""
    block = script[script.index('case "$PROFILE" in'):]
    block = block[:block.index("\n          esac")]
    arms, label = {}, None
    for line in block.splitlines()[1:]:
        heading = re.fullmatch(r" {12}([A-Za-z0-9*|-]+)\)(.*)", line)
        if heading:
            label = heading.group(1)
            arms[label] = heading.group(2) + "\n"
        elif label is not None:
            arms[label] += line + "\n"
    return arms


def _function(script, name):
    body = script[script.index(f"{name}() {{"):]
    return body[:body.index("\n          }")]


def _evaluate(expression, profile):
    """Evaluate the GitHub expression subset of `PARITY_INPUT_PROFILE` for one step output `profile`."""
    tokens = re.findall(r"startsWith|steps\.component\.outputs\.profile|'[^']*'|==|&&|\|\||[(),]", expression)
    assert "".join(tokens) == re.sub(r"\s+", "", expression), "unexpected expression syntax"
    position = 0

    def take(expected=None):
        nonlocal position
        token = tokens[position]
        assert expected is None or token == expected, (token, expected)
        position += 1
        return token

    def primary():
        token = take()
        if token == "(":
            value = disjunction()
            take(")")
            return value
        if token == "startsWith":
            take("(")
            left = primary()
            take(",")
            right = primary()
            take(")")
            return left.startswith(right)
        if token == "steps.component.outputs.profile":
            return profile
        return token[1:-1]

    def comparison():
        left = primary()
        if position < len(tokens) and tokens[position] == "==":
            take()
            return left == primary()
        return left

    def conjunction():
        value = comparison()
        while position < len(tokens) and tokens[position] == "&&":
            take()
            right = comparison()
            value = right if value else value
        return value

    def disjunction():
        value = conjunction()
        while position < len(tokens) and tokens[position] == "||":
            take()
            right = conjunction()
            value = value if value else right
        return value

    value = disjunction()
    assert position == len(tokens)
    return value


def test_only_the_final_profile_of_the_workflow_stages_the_source():
    """D-459: no development profile is mapped to, mounted with or handed the final source, read per profile."""
    workflow = WORKFLOW.read_text(encoding="utf-8")
    replay = _step(workflow, "Replay the development Configurations in the offline worker")
    arms = _case_arms(replay)
    assert "tabular-final" in arms and "tabular-development" in arms
    for label, text in arms.items():
        named = [marker for marker in FINAL_MARKERS if marker in text]
        assert (label == "tabular-final") == bool(named), (label, named)
    worker = _function(replay, "run_worker")
    assert not [marker for marker in FINAL_MARKERS if marker in worker], "run_worker mounts it for every profile"
    outside = replay.replace(replay[replay.index('case "$PROFILE" in'):replay.index("\n          esac")], "")
    assert not [marker for marker in FINAL_MARKERS if marker in outside], "the source is staged outside its case arm"

    import verify_hosted_checkout

    profiles = {name for name, _ in verify_hosted_checkout.PROFILES.values()} | set(arms) | {"tabular-final"}
    expressions = re.findall(r"PARITY_INPUT_PROFILE: \$\{\{(.*)\}\}", workflow)
    assert len(expressions) == 2
    for expression in expressions:
        for profile in profiles:
            assert (_evaluate(expression, profile) == "final") == (profile == "tabular-final"), profile
    for name in ("Verify that an absent credential blocks retrieval", "Retrieve and verify only the approved private inputs"):
        step = _step(workflow, name)
        opening = 'if [[ "$PARITY_INPUT_PROFILE" = final ]]; then'
        guarded = step[step.index(opening):]
        guarded = guarded[:guarded.index("\n          fi")]
        assert "PARITY_FINAL_SOURCE_PIN" in guarded and step.count("PARITY_FINAL_SOURCE_PIN") == guarded.count("PARITY_FINAL_SOURCE_PIN"), name
    other_steps = [step for step in workflow.split("\n      - ") if not step.startswith(("name: Replay the development", "name: Verify that an absent", "name: Retrieve and verify only"))]
    assert not [step.splitlines()[0] for step in other_steps if any(marker in step for marker in FINAL_MARKERS)]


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
