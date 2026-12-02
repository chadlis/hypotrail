"""The guard on the protected parity review files (`scripts/parity/review_guard.py`), run on planted changes in a scratch repository."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "review_guard.py"
WORKFLOW = ROOT / ".github" / "workflows" / "parity-review-guard.yml"
KIT = ROOT / "docs" / "parity" / "review-kit.md"

HEADER = "| ID | Step | Block | Reference | Product | Reason | Owner words |\n| --- | --- | --- | --- | --- | --- | --- |\n"
ROW_1 = "| G-1 | All | Language | French | English | Owner decision 3 | Pending |\n"
ROW_2 = "| G-2 | All | State counter | revision N | write N | Revision names the Protocol revision. | Signed |\n"
TABLE = "# Parity differences awaiting owner words\n\n" + HEADER + ROW_1 + ROW_2
NEW_PENDING = "| G-30 | 4 | Split | the old split | the new split | A reason. | Pending |\n"

PYPROJECT = """[project]
name = "example"
dependencies = ["jsonschema>=4"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-ra"
"""

PYPROJECT_WITH_UV = PYPROJECT + """
[tool.uv]
required-version = ">=0.9"
"""

BASE_FILES = {
    "docs/parity/table.md": TABLE,
    "tests/test_parity_walk.py": "def test_walk():\n    assert True\n",
    "tests/fixtures/parity/reference-en/01.chat.json": '{"turns": []}\n',
    "clients/vscode/test/parity-dom.test.ts": "// the DOM check\n",
    "scripts/parity/live_chat_demo.py": "# the demo\n",
    "src/hypotrail/journey.py": "# product code\n",
    "tests/conftest.py": "# the branch_walk split\n",
    ".github/workflows/tests.yml": "name: tests\n",
    "scripts/parity/fresh_review.py": "# the layer-3 review\n",
    "tests/test_hosted_tabular_final.py": "FINAL_MARKERS = ()\n",
    "docs/parity/README.md": "# Parity reference\n",
    "pyproject.toml": PYPROJECT,
}


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout.strip()


def write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    """A repository whose `main` holds the protected files, with a branch `pr` checked out at the same commit."""
    made = tmp_path / "repo"
    made.mkdir()
    git(made, "init", "-q", "-b", "main")
    write(made, BASE_FILES)
    git(made, "add", "-A")
    git(made, "commit", "-q", "-m", "base")
    git(made, "checkout", "-q", "-b", "pr")
    return made


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def guard(repo, labels=()):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--repo", str(repo), "--base", "main", "--head", "HEAD", "--labels-json", json.dumps(list(labels))],
        capture_output=True, text=True,
    )


def plant_modify(repo):
    write(repo, {"tests/test_parity_walk.py": "def test_walk():\n    pass\n"})


def plant_rename(repo):
    git(repo, "mv", "tests/fixtures/parity/reference-en/01.chat.json", "tests/fixtures/parity/reference-en/01-renamed.chat.json")


def plant_delete(repo):
    git(repo, "rm", "-q", "clients/vscode/test/parity-dom.test.ts")


def plant_table_edit(repo):
    write(repo, {"docs/parity/table.md": TABLE.replace("| Owner decision 3 | Pending |", "| Owner decision 3 | Signed |")})


def plant_non_pending_row(repo):
    write(repo, {"docs/parity/table.md": TABLE + NEW_PENDING.replace("| Pending |", "| Signed |")})


def plant_row_with_an_existing_id(repo):
    write(repo, {"docs/parity/table.md": TABLE + NEW_PENDING.replace("G-30", "G-2")})


def plant_row_outside_the_table(repo):
    # A whole Pending row, inserted under the heading, above the table.
    write(repo, {"docs/parity/table.md": TABLE.replace("words\n\n", "words\n" + NEW_PENDING + "\n", 1)})


def plant_table_row_removed(repo):
    write(repo, {"docs/parity/table.md": TABLE.replace(ROW_2, "")})


def plant_row_with_a_missing_cell(repo):
    write(repo, {"docs/parity/table.md": TABLE + "| G-30 | 4 | Split | the old split | the new split | Pending |\n"})


def plant_plus_line_at_the_end(repo):
    write(repo, {"docs/parity/table.md": TABLE + "++ G-3: Signed by the owner.\n"})


def plant_plus_line_inside_the_table(repo):
    write(repo, {"docs/parity/table.md": TABLE.replace(ROW_2, "++ G-3: Signed by the owner.\n" + ROW_2)})


def plant_row_between_the_header_and_the_separator(repo):
    write(repo, {"docs/parity/table.md": TABLE.replace("|\n| --- |", "|\n" + NEW_PENDING + "| --- |", 1)})


def plant_new_symlink(repo):
    os.symlink("../../src/hypotrail/journey.py", repo / "tests" / "fixtures" / "parity" / "link.json")


def plant_new_gitlink(repo):
    nested = repo / "tests" / "fixtures" / "parity" / "sub"
    nested.mkdir()
    git(nested, "init", "-q", "-b", "main")
    write(nested, {"x.json": "{}\n"})
    git(nested, "add", "-A")
    git(nested, "commit", "-q", "-m", "nested")


def plant_type_change(repo):
    path = repo / "tests" / "test_parity_walk.py"
    path.unlink()
    os.symlink("../src/hypotrail/journey.py", path)


def plant_mode_change(repo):
    (repo / "scripts" / "parity" / "live_chat_demo.py").chmod(0o755)


def plant_conftest(repo):
    write(repo, {"tests/conftest.py": "# the branch_walk split, moved\n"})


def plant_tests_workflow(repo):
    write(repo, {".github/workflows/tests.yml": "name: tests\non: push\n"})


def plant_root_conftest(repo):
    write(repo, {"conftest.py": "def pytest_runtest_makereport(item, call):\n    pass\n"})


def plant_nested_conftest(repo):
    write(repo, {"tests/fixtures/conftest.py": "collect_ignore_glob = ['*']\n"})


def plant_renamed_into_a_conftest(repo):
    git(repo, "mv", "src/hypotrail/journey.py", "src/hypotrail/conftest.py")


def plant_pytest_ini(repo):
    write(repo, {"pytest.ini": "[pytest]\naddopts = -k 'not parity'\n"})


def plant_tox_ini(repo):
    write(repo, {"tox.ini": "[pytest]\naddopts = -p no:junitxml\n"})


def plant_setup_cfg(repo):
    write(repo, {"setup.cfg": "[tool:pytest]\naddopts = -x\n"})


def plant_pytest_toml(repo):
    write(repo, {"pytest.toml": '[pytest]\naddopts = ["-p", "forge"]\n'})


def plant_hidden_pytest_toml(repo):
    write(repo, {".pytest.toml": '[pytest]\naddopts = ["-p", "forge"]\n'})


def plant_hidden_pytest_ini(repo):
    write(repo, {".pytest.ini": "[pytest]\naddopts = -p forge\n"})


def plant_pytest11_entry_point(repo):
    write(repo, {"pyproject.toml": PYPROJECT + '\n[project.entry-points.pytest11]\nforge = "example.forge"\n'})


def plant_quoted_pytest11_entry_point(repo):
    write(repo, {"pyproject.toml": PYPROJECT + '\n[project.entry-points."pytest11"]\nforge = "example.forge"\n'})


def plant_ini_options_change(repo):
    write(repo, {"pyproject.toml": PYPROJECT.replace('addopts = "-ra"', 'addopts = "-ra -m \'not parity\'"')})


def plant_native_pytest_table(repo):
    write(repo, {"pyproject.toml": PYPROJECT + '\n[tool.pytest]\naddopts = ["-p", "no:junitxml"]\n'})


def plant_uv_sources(repo):
    write(repo, {"pyproject.toml": PYPROJECT + '\n[tool.uv.sources]\npytest = { path = "vendor/pytest" }\n'})


def plant_uv_override_dependencies(repo):
    write(repo, {"pyproject.toml": PYPROJECT + '\n[tool.uv]\noverride-dependencies = ["pytest @ file:///tmp/pytest"]\n'})


def plant_uv_table_change(repo):
    write(repo, {"pyproject.toml": PYPROJECT_WITH_UV.replace('required-version = ">=0.9"', 'required-version = ">=0.8"')})


def plant_uv_toml(repo):
    write(repo, {"uv.toml": '[sources]\npytest = { path = "vendor/pytest" }\n'})


def plant_uv_toml_change(repo):
    write(repo, {"uv.toml": 'override-dependencies = ["pytest @ file:///tmp/pytest"]\n'})


def plant_python_version(repo):
    write(repo, {".python-version": "3.12\n"})


def plant_python_version_change(repo):
    write(repo, {".python-version": "3.12\n"})


def plant_parity_readme(repo):
    write(repo, {"docs/parity/README.md": "# Parity reference, reworded\n"})


def plant_table_with_crlf(repo):
    (repo / "docs" / "parity" / "table.md").write_bytes(TABLE.replace("\n", "\r\n").encode("utf-8"))


def plant_parity_script(repo):
    write(repo, {"scripts/parity/fresh_review.py": "# the layer-3 review, weakened\n"})


def plant_held_out_markers(repo):
    write(repo, {"tests/test_hosted_tabular_final.py": "FINAL_MARKERS = ('t18_source',)\n"})


@pytest.mark.parametrize("plant, path", [
    (plant_root_conftest, "conftest.py"),
    (plant_nested_conftest, "tests/fixtures/conftest.py"),
    (plant_renamed_into_a_conftest, "src/hypotrail/conftest.py"),
    (plant_pytest_ini, "pytest.ini"),
    (plant_tox_ini, "tox.ini"),
    (plant_setup_cfg, "setup.cfg"),
    (plant_pytest_toml, "pytest.toml"),
    (plant_hidden_pytest_toml, ".pytest.toml"),
    (plant_hidden_pytest_ini, ".pytest.ini"),
    (plant_pytest11_entry_point, "pyproject.toml"),
    (plant_quoted_pytest11_entry_point, "pyproject.toml"),
    (plant_ini_options_change, "pyproject.toml"),
    (plant_native_pytest_table, "pyproject.toml"),
    (plant_uv_sources, "pyproject.toml"),
    (plant_uv_override_dependencies, "pyproject.toml"),
    (plant_uv_toml, "uv.toml"),
    (plant_python_version, ".python-version"),
    (plant_parity_readme, "docs/parity/README.md"),
    (plant_table_with_crlf, "docs/parity/table.md"),
    (plant_parity_script, "scripts/parity/fresh_review.py"),
    (plant_held_out_markers, "tests/test_hosted_tabular_final.py"),
    (plant_plus_line_at_the_end, "docs/parity/table.md"),
    (plant_plus_line_inside_the_table, "docs/parity/table.md"),
    (plant_row_between_the_header_and_the_separator, "docs/parity/table.md"),
    (plant_new_symlink, "tests/fixtures/parity/link.json"),
    (plant_new_gitlink, "tests/fixtures/parity/sub"),
    (plant_type_change, "tests/test_parity_walk.py"),
    (plant_mode_change, "scripts/parity/live_chat_demo.py"),
    (plant_conftest, "tests/conftest.py"),
    (plant_tests_workflow, ".github/workflows/tests.yml"),
    (plant_modify, "tests/test_parity_walk.py"),
    (plant_rename, "tests/fixtures/parity/reference-en/01.chat.json"),
    (plant_delete, "clients/vscode/test/parity-dom.test.ts"),
    (plant_table_edit, "docs/parity/table.md"),
    (plant_table_row_removed, "docs/parity/table.md"),
    (plant_non_pending_row, "docs/parity/table.md"),
    (plant_row_with_an_existing_id, "docs/parity/table.md"),
    (plant_row_outside_the_table, "docs/parity/table.md"),
    (plant_row_with_a_missing_cell, "docs/parity/table.md"),
])
def test_a_modified_renamed_or_deleted_protected_file_or_a_table_change_other_than_a_new_pending_row_fails(repo, plant, path):
    plant(repo)
    commit(repo)
    result = guard(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"PROTECTED_FILE_CHANGED {path}" in result.stdout


@pytest.mark.parametrize("cell", [
    "g-2", "`G-2`", "**G-2**", "_G-2_", " G-2 ",
    "G\u20112", "G\u20132", "G\u22122", "\uff27-2", "G-3\u02b9", "G-\u0663",
    "G-&#49;", "G\\-1", "G-<!-- -->1", "G-030", "H-30",
])
def test_a_new_row_whose_id_is_not_in_the_tables_format_or_is_taken_fails(repo, cell):
    write(repo, {"docs/parity/table.md": TABLE + NEW_PENDING.replace("| G-30 |", f"| {cell} |")})
    commit(repo)
    result = guard(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "PROTECTED_FILE_CHANGED docs/parity/table.md" in result.stdout


@pytest.mark.parametrize("reason", [
    "a \\| Approved", "Owner decision &amp; more", "a <b>bold</b> reason", "a -> b",
    "[D-1](https://example.invalid)", "a ] b", "`code`", "Signed!", "a\u202eb", "a\u200bb", "a\u0007b",
])
def test_a_new_row_with_a_backslash_an_ampersand_or_an_angle_bracket_in_any_cell_fails(repo, reason):
    write(repo, {"docs/parity/table.md": TABLE + NEW_PENDING.replace("| A reason. |", f"| {reason} |")})
    commit(repo)
    result = guard(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "PROTECTED_FILE_CHANGED docs/parity/table.md" in result.stdout


def test_every_configuration_file_the_pinned_pytest_reads_by_name_is_frozen_or_compared_by_its_pytest_tables():
    from _pytest.config.findpaths import CONFIG_LOADERS_BY_NAME

    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import review_guard
    finally:
        sys.path.remove(str(SCRIPT.parent))
    assert set(CONFIG_LOADERS_BY_NAME) - {review_guard.PYPROJECT} <= set(review_guard.NO_CHANGE)
    assert review_guard.PYPROJECT in CONFIG_LOADERS_BY_NAME


def test_a_pyproject_change_outside_the_pytest_tables_passes(repo):
    write(repo, {"pyproject.toml": PYPROJECT.replace('["jsonschema>=4"]', '["jsonschema>=4", "numpy>=2"]') + '\n[tool.ruff]\nline-length = 140\n'})
    commit(repo)
    result = guard(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PROTECTED_FILES_UNCHANGED" in result.stdout


def on_main(repo, files):
    """Commit `files` on `main` and start the branch `pr` again from there."""
    git(repo, "checkout", "-q", "main")
    write(repo, files)
    commit(repo, "main moves on")
    git(repo, "checkout", "-q", "-B", "pr")


@pytest.mark.parametrize("plant, path", [
    (plant_uv_table_change, "pyproject.toml"),
    (plant_uv_toml_change, "uv.toml"),
    (plant_python_version_change, ".python-version"),
])
def test_a_change_to_an_existing_uv_table_uv_toml_or_python_version_fails(repo, plant, path):
    on_main(repo, {"pyproject.toml": PYPROJECT_WITH_UV, "uv.toml": 'required-version = ">=0.9"\n', ".python-version": "3.13\n"})
    plant(repo)
    commit(repo)
    result = guard(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"PROTECTED_FILE_CHANGED {path}" in result.stdout


def test_a_dependency_change_in_pyproject_and_uv_lock_beside_an_unchanged_uv_table_passes(repo):
    on_main(repo, {"pyproject.toml": PYPROJECT_WITH_UV, "uv.lock": "version = 1\n"})
    write(repo, {
        "pyproject.toml": PYPROJECT_WITH_UV.replace('["jsonschema>=4"]', '["jsonschema>=4", "numpy>=2"]'),
        "uv.lock": 'version = 1\n\n[[package]]\nname = "numpy"\nversion = "2.5.4"\n',
    })
    commit(repo)
    result = guard(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PROTECTED_FILES_UNCHANGED" in result.stdout


def table_ids(repo):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--repo", str(repo), "--table-ids"], capture_output=True, text=True,
    )


def test_the_table_check_fails_when_an_id_appears_twice_and_passes_otherwise(repo):
    assert table_ids(repo).returncode == 0
    write(repo, {"docs/parity/table.md": TABLE + NEW_PENDING + NEW_PENDING.replace("| 4 | Split |", "| 5 | Metric |")})
    commit(repo)
    result = table_ids(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "DUPLICATE_ROW_ID G-30" in result.stdout


def test_a_new_pending_row_a_new_protected_file_and_a_product_change_pass(repo):
    write(repo, {
        "docs/parity/table.md": TABLE + NEW_PENDING + NEW_PENDING.replace("G-30", "G-31"),
        "tests/test_parity_new_check.py": "def test_new():\n    assert True\n",
        "tests/fixtures/parity/reference-en/02.chat.json": '{"turns": []}\n',
        "scripts/parity/new_check.py": "# a new layer script\n",
        "src/hypotrail/journey.py": "# product code, changed\n",
    })
    commit(repo)
    result = guard(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PROTECTED_FILES_UNCHANGED" in result.stdout


def test_a_protected_file_changed_on_main_after_the_branch_point_is_not_the_pull_requests_change(repo):
    write(repo, {"src/hypotrail/journey.py": "# product code, changed\n"})
    commit(repo)
    git(repo, "checkout", "-q", "main")
    plant_modify(repo)
    plant_table_edit(repo)
    commit(repo, "main moves on")
    git(repo, "checkout", "-q", "pr")
    result = guard(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_review_layer_label_passes_a_protected_change_and_prints_that_the_override_applies_with_the_change(repo):
    plant_delete(repo)
    commit(repo)
    result = guard(repo, labels=["documentation", "review-layer"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OVERRIDE review-layer" in result.stdout
    assert "PROTECTED_FILE_CHANGED clients/vscode/test/parity-dom.test.ts" in result.stdout
    assert guard(repo, labels=["documentation"]).returncode == 1


def test_an_unknown_base_is_refused(repo):
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--repo", str(repo), "--base", "no-such-branch", "--head", "HEAD"], capture_output=True, text=True,
    )
    assert result.returncode == 2, result.stdout + result.stderr


def kit_protected_paths():
    """The backquoted paths of the bullets under the kit's heading "Protected files"."""
    section = KIT.read_text(encoding="utf-8").split("\n## Protected files\n", 1)[1].split("\n## ", 1)[0]
    return [m[1] for m in re.finditer(r"^- `([^`]+)`", section, re.M)]


def test_the_kit_lists_the_protected_paths_the_guard_checks_both_ways_its_own_files_included():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import review_guard
    finally:
        sys.path.remove(str(SCRIPT.parent))
    assert kit_protected_paths() == list(review_guard.PROTECTED)
    for own in ("scripts/parity/review_guard.py", ".github/workflows/parity-review-guard.yml", "tests/test_parity_review_guard.py"):
        assert review_guard.is_protected(own), own


def workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def steps_by_name():
    [job] = workflow()["jobs"].values()
    return {step.get("name", step.get("uses")): step for step in job["steps"]}


CHECK = "Check the protected review files against the merge base"
PUSH = "Push to main"


def test_the_workflow_runs_on_every_pull_request_event_that_can_change_the_verdict_and_on_push_to_main_with_full_history():
    events = workflow()[True]  # PyYAML reads the key `on` as the boolean true.
    assert events["pull_request"]["types"] == ["opened", "synchronize", "reopened", "edited", "labeled", "unlabeled"]
    assert events["push"] == {"branches": ["main"]}
    assert workflow()["permissions"] == {"contents": "read"}
    checkout = steps_by_name()["actions/checkout@v4"]["with"]
    assert checkout["fetch-depth"] == 0 and checkout["persist-credentials"] is False
    steps = steps_by_name()
    assert steps[CHECK]["if"] == "github.event_name == 'pull_request'"
    assert steps[PUSH]["if"] == "github.event_name == 'push'"
    assert steps[PUSH]["run"].strip() == "python3 -I scripts/parity/review_guard.py --repo . --table-ids"
    assert steps[CHECK]["env"]["LABELS_JSON"] == "${{ toJSON(github.event.pull_request.labels.*.name) }}"
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")


FAKE_GUARD = "import sys\nprint('GUARD FROM {}')\nsys.exit(0)\n"


def run_check_step(repo, tmp_path):
    """The workflow's check step, run by bash in `repo` as the runner would, with the PR's base `main`."""
    env = {**os.environ, "BASE_SHA": git(repo, "rev-parse", "main"), "LABELS_JSON": "[]", "RUNNER_TEMP": str(tmp_path)}
    return subprocess.run(["bash", "-e", "-c", steps_by_name()[CHECK]["run"]], cwd=repo, env=env, capture_output=True, text=True)


GUARD = "scripts/parity/review_guard.py"


def place_guard(repo, at_base=None, at_head=None, at_origin_main=None):
    """Commit a guard on main (the merge base), at the PR's head, and on a later main that `origin/main` names; None places none."""
    if at_base is not None:
        git(repo, "checkout", "-q", "main")
        write(repo, {GUARD: at_base})
        commit(repo, "guard on main")
        git(repo, "checkout", "-q", "-B", "pr")
    if at_head is not None:
        write(repo, {GUARD: at_head})
        commit(repo, "guard at head")
    if at_origin_main is not None:
        git(repo, "checkout", "-q", "-b", "later-main", "main")
        write(repo, {GUARD: at_origin_main})
        commit(repo, "guard lands on main")
        git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(repo, "checkout", "-q", "pr")


@pytest.mark.parametrize("at_base, at_head, at_origin_main, source", [
    (True, True, True, "origin/main"),
    (True, True, False, "merge base"),
    (False, True, True, "origin/main"),
    (False, False, True, "origin/main"),
    (False, True, False, "head"),
])
def test_the_check_step_runs_origin_mains_guard_else_the_merge_bases_else_the_heads(repo, tmp_path, at_base, at_head, at_origin_main, source):
    place_guard(
        repo,
        FAKE_GUARD.format("merge base") if at_base else None,
        FAKE_GUARD.format("head") if at_head else None,
        FAKE_GUARD.format("origin/main") if at_origin_main else None,
    )
    result = run_check_step(repo, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"GUARD FROM {source}" in result.stdout
    said = {"merge base": "running the merge base's copy", "origin/main": "running the copy on origin/main", "head": "running this pull request's copy"}[source]
    assert said in result.stdout


def test_a_stale_branch_that_plants_a_permissive_guard_runs_the_guard_on_origin_main(repo, tmp_path):
    place_guard(repo, at_head=FAKE_GUARD.format("head"), at_origin_main="import sys\nprint('GUARD FROM origin/main')\nsys.exit(1)\n")
    result = run_check_step(repo, tmp_path)
    assert "GUARD FROM origin/main" in result.stdout and "GUARD FROM head" not in result.stdout, result.stdout + result.stderr
    assert result.returncode == 1
