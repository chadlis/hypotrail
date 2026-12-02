"""The CI jobs that run pytest load only the plugins their command names with `-p`, not one an installed package declares.

pytest loads every installed `pytest11` entry point unless plugin autoload is disabled, so a dependency the guard passes could
otherwise bring a plugin that leaves protected tests out or rewrites their outcome (docs/parity/review-kit.md, Limits).
"""

import os
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
PYTEST_STEP = "uv run --locked --all-extras pytest "
JUNIT_EXPRESSION = "${{ steps.junit.outputs.path }}"

# Imported by pytest, it leaves a mark on disk and deselects every test it is given.
PLANTED_PLUGIN = """\
import os
import pathlib

pathlib.Path(os.environ["PLANTED_MARK"]).touch()


def pytest_collection_modifyitems(config, items):
    config.hook.pytest_deselected(items=list(items))
    items.clear()
"""

PROJECT_TESTS = """\
import pytest


def test_suite():
    pass


@pytest.mark.branch_walk
def test_walk():
    pass
"""


def job_pytest_run(job):
    """(the run script of the job's pytest step, the environment the workflow gives that step), read from the workflow."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"][job]["steps"]
    [step] = [step for step in steps if PYTEST_STEP in step.get("run", "")]
    environment = {**workflow.get("env", {}), **workflow["jobs"][job].get("env", {}), **step.get("env", {})}
    return step["run"].strip(), {name: str(value) for name, value in environment.items()}


@pytest.fixture
def planted(tmp_path):
    """A folder on the import path that holds an installed package `planted` whose only content is a `pytest11` entry point."""
    site = tmp_path / "site"
    (site / "planted-0.dist-info").mkdir(parents=True)
    (site / "planted-0.dist-info" / "METADATA").write_text("Metadata-Version: 2.1\nName: planted\nVersion: 0\n", encoding="utf-8")
    (site / "planted-0.dist-info" / "entry_points.txt").write_text("[pytest11]\nplanted = planted_plugin\n", encoding="utf-8")
    (site / "planted_plugin.py").write_text(PLANTED_PLUGIN, encoding="utf-8")
    return site


@pytest.fixture
def uv_shim(tmp_path):
    """A folder holding an executable `uv` that runs `uv run --locked --all-extras MODULE ...` as this interpreter's `-m MODULE ...`,
    so that a step's script runs as written on the suite's own environment, without uv."""
    folder = tmp_path / "shim"
    folder.mkdir()
    shim = folder / "uv"
    shim.write_text(
        '#!/bin/sh\n[ "$1 $2 $3" = "run --locked --all-extras" ] || exit 97\nshift 3\nexec "$UV_SHIM_PYTHON" -m "$@"\n', encoding="utf-8",
    )
    shim.chmod(0o755)
    return folder


def run_in_project(tmp_path, site, label, argv, env_extra):
    """Run `argv` in a new two-test project, its report path replacing the step's expression; (whether the planted plugin was
    imported, {test name: outcome} from the JUnit report, the output)."""
    project = tmp_path / f"project-{label}"
    project.mkdir()
    (project / "test_project.py").write_text(PROJECT_TESTS, encoding="utf-8")
    report, mark = project / "report.xml", project / "planted.mark"
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")}
    env.update(env_extra)
    env.update(PYTHONPATH=str(site), PLANTED_MARK=str(mark))
    argv = [word.replace(JUNIT_EXPRESSION, str(report)) for word in argv]
    done = subprocess.run(argv, cwd=project, env=env, capture_output=True, text=True)
    outcomes = {}
    if report.exists():
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            outcomes[case.get("name")] = "failed" if len(case) else "passed"
    return mark.exists(), outcomes, done.stdout + done.stderr


def pytest_words(script):
    """The words of the step's pytest command, from `pytest` on, its report path still the workflow's expression."""
    words = shlex.split(script[script.index(PYTEST_STEP) + len("uv run --locked --all-extras "):])
    assert words[0] == "pytest" and words[-2] == "--junitxml" and words[-1] == JUNIT_EXPRESSION, script
    return words


@pytest.mark.parametrize("job, selected", [("pytest", "test_suite"), ("branch-walk", "test_walk")])
def test_each_ci_pytest_command_does_not_load_a_planted_pytest11_plugin_and_runs_the_tests_that_plugin_would_deselect(tmp_path, planted, job, selected):
    script, environment = job_pytest_run(job)
    argv = [sys.executable, "-m", *pytest_words(script)]
    # Without the workflow's environment, the same command loads the plant: the plant is a real installed plugin.
    loaded, outcomes, _ = run_in_project(tmp_path, planted, "autoload", argv, {})
    assert loaded and selected not in outcomes
    loaded, outcomes, output = run_in_project(tmp_path, planted, "workflow", argv, environment)
    assert not loaded, output
    assert outcomes == {selected: "passed"}, output


# What an earlier step, such as an install script run by `npm ci`, could append to $GITHUB_ENV: both load a plugin by name even
# when autoload is disabled.
FORGED_ENVIRONMENT = {"PYTEST_PLUGINS": "planted_plugin", "PYTEST_ADDOPTS": "-p planted_plugin"}


@pytest.mark.parametrize("job, selected", [("pytest", "test_suite"), ("branch-walk", "test_walk")])
def test_each_ci_pytest_step_script_does_not_load_a_planted_plugin_named_in_pytest_plugins_or_pytest_addopts(tmp_path, planted, uv_shim, job, selected):
    script, environment = job_pytest_run(job)
    shimmed = {"PATH": f"{uv_shim}{os.pathsep}{os.environ['PATH']}", "UV_SHIM_PYTHON": sys.executable}
    # Without the step's script around it, the same command under the same environment loads the plant.
    loaded, outcomes, _ = run_in_project(
        tmp_path, planted, "command", [sys.executable, "-m", *pytest_words(script)], {**environment, **FORGED_ENVIRONMENT},
    )
    assert loaded and selected not in outcomes
    loaded, outcomes, output = run_in_project(
        tmp_path, planted, "script", ["bash", "-e", "-c", script], {**environment, **FORGED_ENVIRONMENT, **shimmed},
    )
    assert not loaded, output
    assert outcomes == {selected: "passed"}, output


@pytest.mark.parametrize("job", ["pytest", "branch-walk"])
def test_each_job_that_runs_pytest_installs_the_client_without_install_scripts(job):
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"][job]["steps"]
    installs = [step["run"] for step in steps if "npm" in step.get("run", "")]
    assert installs and all(shlex.split(run)[:3] == ["npm", "ci", "--ignore-scripts"] for run in installs), installs
    assert all(run.count("npm ci") == 1 and "npm install" not in run and "npm i " not in run for run in installs), installs
