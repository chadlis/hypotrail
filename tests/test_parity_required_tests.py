"""The check that each CI job passed its share of the protected parity tests (`scripts/parity/required_tests.py`), on planted JUnit reports."""

import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest
import yaml

from conftest import in_branch_walk

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "required_tests.py"
MANIFEST = ROOT / "tests" / "fixtures" / "parity" / "required-tests.txt"

MAIN_NODES = [
    "tests/test_parity_walk.py::test_one",
    "tests/test_parity_walk.py::test_two[G\\u20112-x]",
    "tests/test_parity_walk.py::TestKept::test_three",
    "tests/test_parity_walk.py::test_four[tests/x.py::Kept::y-<skipped type=\"pytest.skip\">-z]",
]
WALK_NODES = ["tests/test_parity_branch_trunk.py::test_walk"]
PASSED = ""
SKIPPED = '<skipped type="pytest.skip" message="a reason">a reason</skipped>'
XFAILED = '<skipped type="pytest.xfail" message="known">known</skipped>'
FAILED = '<failure message="assert 0 == 1">assert 0 == 1</failure>'


def junit(path, outcomes):
    """A JUnit report as pytest writes it, one testcase per {node ID: the child element of its outcome}. A parametrize ID, after the
    first "[", may hold "::" of its own."""
    cases = []
    for node, child in outcomes.items():
        path_part, bracket, params = node.partition("[")
        file, *rest = path_part.split("::")
        rest[-1] += bracket + params
        classname = ".".join([file[: -len(".py")].replace("/", "."), *rest[:-1]])
        cases.append(f"<testcase classname={quoteattr(classname)} name={quoteattr(rest[-1])} time=\"0.1\">{child}</testcase>")
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest">'
        + "".join(cases) + "</testsuite></testsuites>",
        encoding="utf-8",
    )
    return path


def check(tmp_path, share, outcomes, nodes=MAIN_NODES + WALK_NODES):
    manifest = tmp_path / "required-tests.txt"
    manifest.write_text("".join(f"{node}\n" for node in nodes), encoding="utf-8")
    report = junit(tmp_path / "junit.xml", outcomes)
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "check", "--share", share, "--junit", str(report), "--manifest", str(manifest)],
        capture_output=True, text=True,
    )


def test_each_job_passes_when_every_node_of_its_share_passed_and_ignores_the_other_share(tmp_path):
    main = check(tmp_path, "not branch_walk", {node: PASSED for node in MAIN_NODES})
    assert main.returncode == 0, main.stdout + main.stderr
    assert "REQUIRED_TESTS_PASSED 4" in main.stdout
    walk = check(tmp_path, "branch_walk", {node: PASSED for node in WALK_NODES} | {"tests/test_other.py::test_x": SKIPPED})
    assert walk.returncode == 0, walk.stdout + walk.stderr
    assert "REQUIRED_TESTS_PASSED 1" in walk.stdout


@pytest.mark.parametrize("node, outcome, verdict", [
    ("tests/test_parity_walk.py::test_one", None, "MISSING"),
    ("tests/test_parity_walk.py::TestKept::test_three", SKIPPED, "SKIPPED"),
    ("tests/test_parity_walk.py::test_two[G\\u20112-x]", XFAILED, "XFAILED"),
    ("tests/test_parity_walk.py::test_one", FAILED, "FAILED"),
])
def test_a_required_node_dropped_skipped_xfailed_or_failed_in_its_jobs_report_fails_that_job(tmp_path, node, outcome, verdict):
    outcomes = {other: PASSED for other in MAIN_NODES if other != node}
    if outcome is not None:
        outcomes[node] = outcome
    result = check(tmp_path, "not branch_walk", outcomes)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"REQUIRED_TEST_{verdict} {node}" in result.stdout


def test_a_branch_walk_node_missing_from_the_branch_walk_report_fails_that_job(tmp_path):
    result = check(tmp_path, "branch_walk", {node: PASSED for node in MAIN_NODES})
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"REQUIRED_TEST_MISSING {WALK_NODES[0]}" in result.stdout


def test_a_node_reported_twice_must_pass_both_times(tmp_path):
    result = check(tmp_path, "not branch_walk", {node: PASSED for node in MAIN_NODES})
    assert result.returncode == 0
    report = tmp_path / "junit.xml"
    text = report.read_text(encoding="utf-8").replace(
        "</testsuite>", '<testcase classname="tests.test_parity_walk" name="test_one" time="0.1">' + FAILED + "</testcase></testsuite>"
    )
    report.write_text(text, encoding="utf-8")
    again = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "check", "--share", "not branch_walk", "--junit", str(report), "--manifest",
         str(tmp_path / "required-tests.txt")],
        capture_output=True, text=True,
    )
    assert again.returncode == 1 and "REQUIRED_TEST_FAILED tests/test_parity_walk.py::test_one" in again.stdout


def test_the_checker_and_conftest_split_the_manifest_between_the_two_jobs_alike():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import required_tests
    finally:
        sys.path.remove(str(SCRIPT.parent))
    nodes = required_tests.read_manifest(MANIFEST)
    assert len(nodes) > 500 and any(in_branch_walk(node.split("::")[0]) for node in nodes)
    for node in nodes:
        expected = "branch_walk" if in_branch_walk(node.split("::")[0]) else "not branch_walk"
        assert required_tests.share_of(node) == expected, node


def test_the_manifest_names_each_node_once_in_protected_test_files_that_exist():
    nodes = MANIFEST.read_text(encoding="utf-8").splitlines()
    files = sorted({node.split("::")[0] for node in nodes})
    assert "tests/test_hosted_tabular_final.py" in files and "tests/test_parity_review_guard.py" in files
    assert all((ROOT / name).is_file() for name in files)
    assert len(nodes) == len(set(nodes))


TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
JUNIT = '"${{ steps.junit.outputs.path }}"'


@pytest.mark.parametrize("job, share", [("pytest", '"not branch_walk"'), ("branch-walk", "branch_walk")])
def test_each_job_writes_its_report_to_a_random_name_under_the_runner_temp_and_checks_it_last(tmp_path, job, share):
    steps = yaml.safe_load(TESTS_WORKFLOW.read_text(encoding="utf-8"))["jobs"][job]["steps"]
    [naming] = [step for step in steps if step.get("id") == "junit"]
    runs = [step["run"].strip() for step in steps if "run" in step]
    assert runs[-2].endswith(f"--junitxml {JUNIT}") and "pytest" in runs[-2]
    assert runs[-1] == f"unset PYTEST_PLUGINS PYTEST_ADDOPTS && python3 -I scripts/parity/required_tests.py check --share {share} --junit {JUNIT}"
    assert all("env" not in step for step in steps)
    paths = []
    for attempt in range(2):
        output = tmp_path / f"output-{attempt}"
        env = {**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output)}
        subprocess.run(["bash", "-e", "-c", naming["run"]], env=env, check=True)
        [line] = output.read_text(encoding="utf-8").splitlines()
        paths.append(line.removeprefix("path="))
    assert all(Path(path).parent == tmp_path and len(Path(path).name) >= 32 for path in paths)
    assert paths[0] != paths[1]
