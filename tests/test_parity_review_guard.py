"""The guard on the protected parity review files (`scripts/parity/review_guard.py`), run on planted changes in a scratch repository."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "review_guard.py"
WORKFLOW = ROOT / ".github" / "workflows" / "parity-review-guard.yml"
KIT = ROOT / "docs" / "parity" / "review-kit.md"

HEADER = "| ID | Step | Block | Reference | Product | Reason | Owner words |\n| --- | --- | --- | --- | --- | --- | --- |\n"
ROW_1 = "| G-1 | All | Language | French | English | Owner decision 3 | Pending |\n"
ROW_2 = "| G-2 | All | State counter | revision N | write N | Revision names the Protocol revision. | Signed |\n"
TABLE = "# Parity differences awaiting owner words\n\n" + HEADER + ROW_1 + ROW_2
NEW_PENDING = "| G-30 | 4 | Split | the old split | the new split | A reason. | Pending |\n"

BASE_FILES = {
    "docs/parity/table.md": TABLE,
    "tests/test_parity_walk.py": "def test_walk():\n    assert True\n",
    "tests/fixtures/parity/reference-en/01.chat.json": '{"turns": []}\n',
    "clients/vscode/test/parity-dom.test.ts": "// the DOM check\n",
    "scripts/parity/live_chat_demo.py": "# the demo\n",
    "src/hypotrail/journey.py": "# product code\n",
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


@pytest.mark.parametrize("plant, path", [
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


def test_a_new_pending_row_a_new_protected_file_and_a_product_change_pass(repo):
    write(repo, {
        "docs/parity/table.md": TABLE + NEW_PENDING + NEW_PENDING.replace("G-30", "G-31"),
        "tests/test_parity_new_check.py": "def test_new():\n    assert True\n",
        "tests/fixtures/parity/reference-en/02.chat.json": '{"turns": []}\n',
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


def workflow_step(name):
    text = WORKFLOW.read_text(encoding="utf-8")
    return text[text.index(f"- name: {name}"):].split("\n      - ", 1)[0]


def test_the_workflow_runs_the_merge_bases_guard_on_every_label_change_with_full_history_and_skips_it_on_push():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "types: [opened, synchronize, reopened, labeled, unlabeled]" in text
    assert "branches: [main]" in text and "fetch-depth: 0" in text
    assert "secrets." not in text
    check = workflow_step("Check the protected review files")
    assert "if: github.event_name == 'pull_request'" in check
    assert 'git show "$merge_base:scripts/parity/review_guard.py"' in check
    assert "toJSON(github.event.pull_request.labels.*.name)" in check
    assert "if: github.event_name == 'push'" in workflow_step("Push to main")
