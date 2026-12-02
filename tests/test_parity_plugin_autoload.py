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
    """(the job's pytest command, the environment the workflow gives that step), read from the workflow."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"][job]["steps"]
    [step] = [step for step in steps if step.get("run", "").startswith(PYTEST_STEP)]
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


def run_job_command(job, tmp_path, site, with_workflow_environment):
    """Run the job's pytest command, its report path replaced, on a two-test project; (whether the planted plugin was imported,
    {test name: outcome} from the JUnit report)."""
    command, environment = job_pytest_run(job)
    words = shlex.split(command.removeprefix("uv run --locked --all-extras "))
    assert words[0] == "pytest" and words[-2] == "--junitxml", command
    project = tmp_path / f"project-{job}-{with_workflow_environment}"
    project.mkdir()
    (project / "test_project.py").write_text(PROJECT_TESTS, encoding="utf-8")
    report, mark = project / "report.xml", project / "planted.mark"
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")}
    if with_workflow_environment:
        env.update(environment)
    env.update(PYTHONPATH=str(site), PLANTED_MARK=str(mark))
    done = subprocess.run([sys.executable, "-m", *words[:-1], str(report)], cwd=project, env=env, capture_output=True, text=True)
    outcomes = {}
    if report.exists():
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            outcomes[case.get("name")] = "failed" if len(case) else "passed"
    return mark.exists(), outcomes, done.stdout + done.stderr


@pytest.mark.parametrize("job, selected", [("pytest", "test_suite"), ("branch-walk", "test_walk")])
def test_each_ci_pytest_command_does_not_load_a_planted_pytest11_plugin_and_runs_the_tests_that_plugin_would_deselect(tmp_path, planted, job, selected):
    # Without the workflow's environment, the same command loads the plant: the plant is a real installed plugin.
    loaded, outcomes, _ = run_job_command(job, tmp_path, planted, with_workflow_environment=False)
    assert loaded and selected not in outcomes
    loaded, outcomes, output = run_job_command(job, tmp_path, planted, with_workflow_environment=True)
    assert not loaded, output
    assert outcomes == {selected: "passed"}, output
