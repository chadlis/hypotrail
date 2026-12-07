"""The VS Code client in `clients/vscode/`: its manifest and tooling, the CI job of its tests, the listings over its sources, and the CLI output its tests keep.

The client's own tests are TypeScript, under `clients/vscode/test/`, and `npm test` runs them; these are the checks that read the repository
with no Node. Nothing here calls a model, and the CLI is run in process, offline.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import BRANCH_WALK, MODE_MATRIX, in_branch_walk, in_mode_matrix
from _study_helpers import init_study, run_cli
from test_parity_plugin_autoload import job_pytest_step

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "clients" / "vscode"
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
KEPT = CLIENT / "test" / "cli"


def tracked(*pathspecs: str) -> list:
    """The tracked files under the pathspecs, as `git ls-files` lists them (paths relative to the repository root)."""
    listing = subprocess.run(["git", "ls-files", "-z", "--", *pathspecs], cwd=ROOT, capture_output=True, text=True, check=True)
    return sorted(name for name in listing.stdout.split("\0") if name)


def read_json(path: Path):
    assert path.is_file(), f"{path.relative_to(ROOT)} does not exist"
    return json.loads(path.read_text(encoding="utf-8"))


def sources() -> dict:
    """{path: text} of every tracked file under `clients/vscode/src/`."""
    return {name: (ROOT / name).read_text(encoding="utf-8") for name in tracked("clients/vscode/src")}


# --- the extension's project ---------------------------------------------------------------------------------------------------


def test_the_manifest_and_tsconfig_hold_the_decided_values():
    manifest = read_json(CLIENT / "package.json")
    assert manifest.get("publisher") == "hypotrail-local"
    assert manifest.get("name") == "hypotrail"
    assert manifest.get("private") is True
    assert "license" not in manifest
    assert sorted(manifest.get("devDependencies", {})) == ["@types/node", "@types/vscode", "typescript"]
    assert manifest["devDependencies"]["@types/node"] == "^22"
    assert not manifest.get("dependencies")
    engine = re.fullmatch(r"\^(\d+)\.(\d+)\.(\d+)", manifest.get("engines", {}).get("vscode", ""))
    assert engine and tuple(map(int, engine.groups())) >= (1, 95, 0), manifest.get("engines")
    assert "onUri" in manifest.get("activationEvents", [])
    assert read_json(CLIENT / "tsconfig.json")["compilerOptions"]["types"] == ["node", "vscode"]


def test_the_client_tracks_its_lockfile_tsconfig_contract_sources_and_tests_and_no_other_manifest_declares_a_vscode_engine():
    files = tracked("clients/vscode")
    for name in ("package.json", "package-lock.json", "tsconfig.json", "contract.json"):
        assert f"clients/vscode/{name}" in files, name
    assert [f for f in files if f.startswith("clients/vscode/src/")], "no tracked file under clients/vscode/src/"
    assert [f for f in files if f.startswith("clients/vscode/test/")], "no tracked file under clients/vscode/test/"
    others = []
    for name in tracked():
        if name.endswith("package.json") and not name.startswith("clients/vscode/"):
            if "vscode" in json.loads((ROOT / name).read_text(encoding="utf-8")).get("engines", {}):
                others.append(name)
    assert others == []


def test_the_manifest_contributes_one_setting_the_learning_layer_on_by_default():
    """Spec 5.5 of Parity v1: "With the setting `hypotrail.learningLayer` off (the old `hypotrail.companion.learningLayer`), hovers,
    cards and predictions are absent." It is the only setting."""
    properties = read_json(CLIENT / "package.json")["contributes"]["configuration"]["properties"]
    assert list(properties) == ["hypotrail.learningLayer"]
    assert properties["hypotrail.learningLayer"]["type"] == "boolean"
    assert properties["hypotrail.learningLayer"]["default"] is True


# --- CI --------------------------------------------------------------------------------------------------------------------------

# The job `pytest` as it stood at `main` 62b8c8d, its pytest step since run across workers by pytest-xdist, and since chadlis/hypotrail#285
# with Node 22, pinned as the client job pins it, and the compiled client, which the run tool's end-to-end test drives. Since
# chadlis/hypotrail#492 it leaves the branch walk to the job `branch-walk`, and since chadlis/hypotrail#633 the matrix of modes to the job
# `mode-matrix` (`tests/conftest.py`).
EXACT_SOURCE_CHECKOUT = """\
      - uses: actions/checkout@v4
        with:
          ref: ${{ env.EXPECTED_SHA }}
          persist-credentials: false
      - name: Verify exact source commit
        run: test "$(git rev-parse HEAD)" = "$EXPECTED_SHA"
"""


PYTEST_JOB_AT_THE_BASE = """\
  pytest:
    runs-on: ubuntu-latest
    # pytest loads no installed plugin of its own accord: each one the suite uses is named with -p in the pytest step
    # (docs/parity/review-kit.md, Limits).
    env:
      PYTEST_DISABLE_PLUGIN_AUTOLOAD: "1"
    steps:
""" + EXACT_SOURCE_CHECKOUT + """\
      - uses: astral-sh/setup-uv@v6
        with:
          python-version: "3.13"
      - run: uv sync --locked --all-extras
      # The run tool's end-to-end test drives the compiled VS Code client with Node. No install script runs: one could write
      # to $GITHUB_ENV before pytest (docs/parity/review-kit.md, Limits).
      - uses: actions/setup-node@v4
        with:
          node-version: "22"
      - run: npm ci --ignore-scripts && npm run compile
        working-directory: clients/vscode
      # Offline: the suite blocks outbound network in every test. No secret is
      # passed, so no live model call can run here (AGENTS.md).
      # The branch walk runs in the job branch-walk, and the matrix of modes in the job mode-matrix, beside this one (tests/conftest.py).
      # The report goes to a random name under the runner's temporary folder. It stops only a forgery at a fixed path: the name is in pytest's argv.
      # An earlier step can append PYTEST_PLUGINS or PYTEST_ADDOPTS to $GITHUB_ENV, and either loads a plugin by name, so the
      # pytest and required-tests steps clear them (docs/parity/review-kit.md, Limits).
      - id: junit
        run: echo "path=$RUNNER_TEMP/junit-$(openssl rand -hex 16).xml" >> "$GITHUB_OUTPUT"
      - run: unset PYTEST_PLUGINS PYTEST_ADDOPTS && uv run --locked --all-extras pytest -p xdist -n auto --dist loadfile -m "not branch_walk and not mode_matrix" --junitxml "${{ steps.junit.outputs.path }}"
      # Every protected parity test of this job's share passed: none missing, skipped or xfailed (docs/parity/review-kit.md).
      - run: unset PYTEST_PLUGINS PYTEST_ADDOPTS && python3 -I scripts/parity/required_tests.py check --share "not branch_walk" --junit "${{ steps.junit.outputs.path }}"
"""


def workflow_jobs(text: str) -> dict:
    """{name: the job's lines, its header included} of the `jobs:` mapping of a workflow."""
    body = text.split("\njobs:\n", 1)[1]
    starts = [m for m in re.finditer(r"^  ([A-Za-z0-9_-]+):\n", body, re.M)]
    return {m[1]: body[m.start() : (starts[i + 1].start() if i + 1 < len(starts) else len(body))] for i, m in enumerate(starts)}


def test_the_workflow_has_a_second_job_that_sets_up_node_22_and_runs_npm_ci_and_npm_test_in_the_client_and_passes_no_secret():
    text = WORKFLOW.read_text(encoding="utf-8")
    jobs = workflow_jobs(text)
    assert list(jobs) == ["pytest", "client", "parity-final-signoff", "branch-walk", "mode-matrix"], list(jobs)
    assert list(jobs)[0] == "pytest"
    assert jobs["pytest"].rstrip("\n") + "\n" == PYTEST_JOB_AT_THE_BASE
    second = list(jobs.values())[1]
    assert EXACT_SOURCE_CHECKOUT in second
    assert '  EXPECTED_SHA: ${{ github.event.pull_request.head.sha || github.sha }}' in text
    for needle in ('node-version: "22"', "npm ci", "npm test", "clients/vscode"):
        assert needle in second, needle
    assert "secrets." not in text


def test_the_final_scope_test_runs_in_its_own_job_and_no_other_client_test_is_left_out_of_npm_test():
    jobs = workflow_jobs(WORKFLOW.read_text(encoding="utf-8"))
    signoff = jobs["parity-final-signoff"]
    assert EXACT_SOURCE_CHECKOUT in signoff
    for needle in ('node-version: "22"', "npm ci", "npm run test:signoff", "clients/vscode"):
        assert needle in signoff, needle
    assert "continue-on-error" not in signoff and "if:" not in signoff
    scripts = json.loads((CLIENT / "package.json").read_text(encoding="utf-8"))["scripts"]
    assert scripts["test"].endswith('--test "out/test/**/*.test.js"')
    assert scripts["test:signoff"].endswith("--test out/test/parity-final-scope.signoff.js")
    # One file only is run apart from `npm test` as a sign-off.
    assert sorted(path.name for path in (CLIENT / "test").glob("*.signoff.ts")) == ["parity-final-scope.signoff.ts"]


# The pytest options a CI step may give: each takes one value, and none of them leaves a test file out.
PYTEST_OPTIONS = ("-p", "-n", "--dist", "-m", "--junitxml")
# The plugins a CI step may name with `-p`: another plugin could leave a test file out.
PYTEST_PLUGINS = ("xdist",)


def _pytest_marks(job: str) -> list:
    """The `-m` expression of each pytest step of a job ("" for a step that selects every test), read from its whole command.

    A line of the job that names pytest outside a comment and is not a plain `uv run` pytest step, or a step with any argument
    but the options above (`--ignore`, `--deselect`, `-k`, a path, `-p` with another plugin...), gives `None`: the job then
    cannot be said to run a file.
    """
    marks = []
    for line in job.splitlines()[1:]:
        if not re.search(r"\bpytest\b", line) or line.strip().startswith("#"):
            continue
        step = re.fullmatch(r"\s+- run: (?:unset PYTEST_PLUGINS PYTEST_ADDOPTS && )?uv run --locked --all-extras pytest((?: .*)?)", line)
        if step is None:
            marks.append(None)
            continue
        words, expression = shlex.split(step[1]), ""
        while words:
            option = words.pop(0)
            if option not in PYTEST_OPTIONS or not words:
                expression = None
                break
            value = words.pop(0)
            if option == "-p" and value not in PYTEST_PLUGINS:
                expression = None
                break
            if option == "-m":
                expression = value
        marks.append(expression)
    return marks


# The `-m` expressions a CI pytest step may give, each with whether it selects a file from the marks `conftest.py` gives it.
MARK_EXPRESSIONS = {
    BRANCH_WALK: lambda walk, matrix: walk,
    f"not {BRANCH_WALK}": lambda walk, matrix: not walk,
    MODE_MATRIX: lambda walk, matrix: matrix,
    f"not {BRANCH_WALK} and not {MODE_MATRIX}": lambda walk, matrix: not walk and not matrix,
}


def jobs_running(path: str, text: str) -> list:
    """The jobs of the workflow `text` that run the test file `path`, by each pytest step's `-m` and the marks `conftest.py` gives."""
    marks = (in_branch_walk(path), in_mode_matrix(path))
    running = []
    for name, job in workflow_jobs(text).items():
        for expression in _pytest_marks(job):
            if expression == "" or (expression in MARK_EXPRESSIONS and MARK_EXPRESSIONS[expression](*marks)):
                running.append(name)
            elif expression not in MARK_EXPRESSIONS:
                running.append(f"{name} (unread pytest step)")
    return running


def suite_files() -> list:
    return [name for name in tracked("tests") if re.fullmatch(r"tests/test_[^/]*\.py", name)]


def not_in_one_job(text: str, *, collected: dict[str, set[str]] | None = None) -> dict:
    """Report jobs for each file with an invalid workflow assignment or a different observed assignment."""
    jobs = set(workflow_jobs(text))
    running = {name: jobs_running(name, text) for name in suite_files()}
    faults = {name: found for name, found in running.items() if len(found) != 1 or found[0] not in jobs}
    if collected is not None:
        for name, planned in running.items():
            observed = [job for job, files in collected.items() if name in files]
            if name not in faults and observed != planned:
                faults[name] = observed
    return faults


def collect_test_files(job: str, *, root: Path = ROOT) -> set[str]:
    """Read the selected file paths from a pytest collection without running the tests."""
    script, workflow_env = job_pytest_step(job)
    # The job mode-matrix writes no JUnit report, so its command is read here rather than with the `--junitxml` check of `pytest_words`.
    words = shlex.split(script[script.index(" pytest ") + 1:])
    marker = words[words.index("-m") + 1]
    env = {**os.environ, **workflow_env}
    env.pop("PYTEST_PLUGINS", None)
    env.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--color=no", "-p", "xdist", "-m", marker, "tests"],
        cwd=root, env=env, capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    return {line.split("::", 1)[0] for line in result.stdout.splitlines() if "::" in line}


def test_every_test_file_runs_in_exactly_one_ci_job():
    """The branch walk and the matrix of modes run in their own jobs beside `pytest`: no test file may run in none, nor in two."""
    text = WORKFLOW.read_text(encoding="utf-8")
    files = suite_files()
    assert len(files) > 200 and any(in_branch_walk(name) for name in files) and any(in_mode_matrix(name) for name in files)
    assert not_in_one_job(text) == {}
    collected = {job: collect_test_files(job) for job in ("pytest", "branch-walk", "mode-matrix")}
    assert not_in_one_job(text, collected=collected) == {}
    walk = next(name for name in files if in_branch_walk(name))
    matrix = next(name for name in files if in_mode_matrix(name))
    assert jobs_running(walk, text) == ["branch-walk"] and jobs_running("tests/test_repo_rules.py", text) == ["pytest"]
    assert jobs_running(matrix, text) == ["mode-matrix"]


def test_the_one_job_check_detects_files_collected_in_the_wrong_job():
    text = WORKFLOW.read_text(encoding="utf-8")
    files = suite_files()
    ordinary = {name for name in files if not in_branch_walk(name) and not in_mode_matrix(name)}
    walk = {name for name in files if in_branch_walk(name)}
    matrix = {name for name in files if in_mode_matrix(name)}
    missing = "tests/test_repo_rules.py"
    moved = "tests/test_vscode_client.py"
    shared = "tests/test_handbook.py"
    collected = {"pytest": ordinary - {missing, moved}, "branch-walk": walk | {moved, shared}, "mode-matrix": matrix}
    assert not_in_one_job(text, collected=collected) == {
        shared: ["pytest", "branch-walk"],
        missing: [],
        moved: ["branch-walk"],
    }


def test_collection_honors_the_workflow_jobs_environment(tmp_path, monkeypatch):
    import test_parity_plugin_autoload as workflow_contract

    tests = tmp_path / "tests"
    tests.mkdir()
    for name in ("test_always.py", "test_selected.py"):
        (tests / name).write_text("def test_example(): pass\n", encoding="utf-8")
    (tests / "conftest.py").write_text(
        'import os\ncollect_ignore = [] if os.environ.get("CHECK_JOB_SELECTION") == "include" else ["test_selected.py"]\n',
        encoding="utf-8",
    )
    workflow = tmp_path / "tests.yml"
    workflow.write_text(
        WORKFLOW.read_text(encoding="utf-8").replace(
            '      PYTEST_DISABLE_PLUGIN_AUTOLOAD: "1"\n',
            '      PYTEST_DISABLE_PLUGIN_AUTOLOAD: "1"\n      CHECK_JOB_SELECTION: "include"\n', 1,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(workflow_contract, "WORKFLOW", workflow)
    monkeypatch.delenv("CHECK_JOB_SELECTION", raising=False)
    assert collect_test_files("pytest", root=tmp_path) == {
        "tests/test_always.py", "tests/test_selected.py",
    }


@pytest.mark.parametrize("change, file, jobs", [
    # Without the job branch-walk the walk runs nowhere; without the deselection it runs twice.
    (lambda text: text.split("\n  branch-walk:\n")[0], "tests/test_parity_branch_trunk.py", []),
    (lambda text: text.replace(' -m "not branch_walk and not mode_matrix"', ""), "tests/test_parity_branch_trunk.py", ["pytest", "branch-walk"]),
    (lambda text: text.replace("-m branch_walk", '-m "not branch_walk"'), "tests/test_repo_rules.py", ["pytest", "branch-walk"]),
    # The same for the matrix of modes and its job mode-matrix.
    (lambda text: text.split("\n  mode-matrix:\n")[0], "tests/test_mode_matrix_alternatives.py", []),
    (lambda text: text.replace(' and not mode_matrix"', '"'), "tests/test_mode_matrix_alternatives.py", ["pytest", "mode-matrix"]),
])
def test_a_planted_workflow_runs_a_test_file_in_no_job_or_in_two(change, file, jobs):
    assert jobs_running(file, change(WORKFLOW.read_text(encoding="utf-8"))) == jobs


@pytest.mark.parametrize("planted", [
    "--ignore=tests/test_parity_branch_trunk.py",
    "--ignore tests/test_parity_branch_trunk.py",
    "--ignore-glob='*trunk*'",
    "--deselect tests/test_parity_branch_trunk.py::test_each_refusal_names_its_code_and_writes_nothing",
    "-k 'not trunk'",
    "-knot_trunk",
    "-p forge",
])
def test_a_branch_walk_command_that_leaves_a_test_out_fails_the_one_job_check(planted):
    text = WORKFLOW.read_text(encoding="utf-8").replace("-m branch_walk", f"-m branch_walk {planted}")
    assert f"-m branch_walk {planted}" in text
    assert "tests/test_parity_branch_trunk.py" in not_in_one_job(text)


# --- the CLI output the client tests keep -----------------------------------------------------------------------------------------


def kept_status_names() -> list:
    return sorted(Path(name).stem for name in tracked("clients/vscode/test/cli") if re.fullmatch(r".*/status-[a-z-]+\.out", name))


# The id each record of the object holds for itself, by list.
OWN_IDS = {"attempts": "attempt_id", "assessments": "assessment_id", "comparisons": "comparison_id", "decisions": "decision_id", "declared_deviations": "declared_deviation_id"}


def test_each_kept_status_read_holds_numbered_placeholders_in_order_of_first_appearance_of_the_shape_they_replace_and_no_two_records_share_an_id():
    from _client_helpers import DIGEST, TIMESTAMP, UUID, placeholder

    names = kept_status_names()
    assert "status-success" in names and "status-not-found" in names
    for name in names:
        text = (KEPT / f"{name}.out").read_text(encoding="utf-8")
        for kind, pattern in (("uuid", UUID), ("timestamp", TIMESTAMP), ("digest", DIGEST)):
            found = list(dict.fromkeys(pattern.findall(text)))
            assert found == [placeholder(kind, number) for number in range(1, len(found) + 1)], (name, kind, found)
            assert all(pattern.fullmatch(each) for each in found), (name, kind)
        payload = json.loads(text)
        if not payload["ok"]:
            continue
        ids = [payload["study"]["study_id"]] + [record[key] for list_name, key in OWN_IDS.items() for record in payload[list_name]]
        assert len(ids) == len(set(ids)), (name, ids)


@pytest.mark.parametrize(
    "case, edit",
    [
        ("a code_revision that is not an object", lambda o: o["comparisons"][0]["code_environment"]["control"].update(code_revision="62b8c8d")),
        ("a python that is not a text", lambda o: o["comparisons"][0]["code_environment"]["control"].update(python=3.13)),
        ("a request_id that is not a text", lambda o: o["attempts"][0].update(request_id=None)),
        ("two Attempts that share a request_id", lambda o: o["attempts"][1].update(request_id=o["attempts"][0]["request_id"])),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_a_value_the_four_rules_cannot_take_fails_the_making_with_no_fall_back(case, edit):
    from _client_helpers import replaced

    payload = json.loads((KEPT / "status-success.out").read_text(encoding="utf-8"))
    assert replaced(json.dumps(payload, indent=2)) is not None
    edit(payload)
    with pytest.raises(AssertionError):
        replaced(json.dumps(payload, indent=2))


def test_each_kept_status_read_whose_ok_is_true_is_the_clis_own_once_its_values_are_replaced_and_the_four_rules_applied(tmp_path):
    from _client_helpers import first_difference, kept, status_outputs

    made = status_outputs(tmp_path)
    assert sorted(made) == kept_status_names()
    for name, (code, out, err) in made.items():
        kept_code, kept_out, kept_err = kept(name)
        assert (code, err) == (kept_code, kept_err), name
        if not json.loads(kept_out)["ok"]:
            assert out == kept_out, name  # a refusal names no scratch folder and is kept as printed
            continue
        assert first_difference(json.loads(kept_out), json.loads(out)) is None, name


def kept_figures_names() -> list:
    return sorted(Path(name).stem for name in tracked("clients/vscode/test/cli") if re.fullmatch(r".*/figures-[a-z-]+\.out", name))


def test_each_kept_figures_read_is_the_clis_own_once_its_values_are_replaced_as_the_kept_status_read_beside_it_replaces_them(tmp_path):
    from _client_helpers import FIGURES_KEPT, first_difference, kept, pair_outputs

    made = pair_outputs(tmp_path)
    assert sorted(name for name in made if name.startswith("figures-")) == kept_figures_names() == sorted([*FIGURES_KEPT, "figures-not-found"])
    for name, (code, out, err) in made.items():
        kept_code, kept_out, kept_err = kept(name)
        assert (code, err) == (kept_code, kept_err), name
        if not json.loads(kept_out)["ok"]:
            assert out == kept_out, name  # a refusal names no scratch folder and is kept as printed
            continue
        assert first_difference(json.loads(kept_out), json.loads(out)) is None, name


def test_each_kept_figures_read_whose_ok_is_true_carries_the_write_sequence_and_the_comparison_ids_of_the_kept_status_read_beside_it():
    from _client_helpers import FIGURES_KEPT, STUDIES

    assert set(FIGURES_KEPT.values()) <= set(STUDIES)
    for name, status in FIGURES_KEPT.items():
        figures, read = read_json(KEPT / f"{name}.out"), read_json(KEPT / f"{status}.out")
        assert figures["ok"] is True and read["ok"] is True, name
        assert figures["write_sequence"] == read["write_sequence"], name
        assert [entry["comparison_id"] for entry in figures["comparisons"]] == [entry["comparison_id"] for entry in read["comparisons"]], name


def kept_profile_names() -> list:
    return sorted(Path(name).stem for name in tracked("clients/vscode/test/cli") if re.fullmatch(r".*/profile-[a-z-]+\.out", name))


def test_each_kept_profile_read_is_the_clis_own_once_its_values_are_replaced_as_the_kept_status_read_beside_it_replaces_them(tmp_path):
    from _client_helpers import PROFILE_KEPT, first_difference, kept, profile_outputs

    made = profile_outputs(tmp_path)
    assert sorted(name for name in made if name.startswith("profile-")) == kept_profile_names() == sorted(PROFILE_KEPT)
    for name, (code, out, err) in made.items():
        kept_code, kept_out, kept_err = kept(name)
        assert (code, err) == (kept_code, kept_err), name
        if not json.loads(kept_out)["ok"]:
            assert out == kept_out, name  # a refusal names no scratch folder and is kept as printed
            continue
        assert first_difference(json.loads(kept_out), json.loads(out)) is None, name


def test_the_kept_profile_reads_are_a_bike_studys_at_the_write_sequence_of_the_kept_status_read_beside_it_and_a_chinook_studys_refusal():
    from _client_helpers import PROFILE_KEPT, STUDIES

    assert set(PROFILE_KEPT.values()) <= set(STUDIES)
    bike, read = read_json(KEPT / "profile-bike.out"), read_json(KEPT / f"{PROFILE_KEPT['profile-bike']}.out")
    assert bike["ok"] is True and read["study"]["workload"] == "bike_day" and bike["write_sequence"] == read["write_sequence"]
    chinook = read_json(KEPT / "profile-chinook.out")
    assert chinook["ok"] is False and chinook["error"]["code"] == "UNSUPPORTED_CAPABILITY"
    assert read_json(KEPT / f"{PROFILE_KEPT['profile-chinook']}.out")["study"]["workload"] == "chinook"
    assert len((KEPT / "profile-bike.out").read_bytes()) < read_json(CLIENT / "contract.json")["max_buffer_bytes"]


def kept_demonstration_names() -> list:
    return sorted(Path(name).name for name in tracked("clients/vscode/test/cli/demonstration"))


def test_each_kept_file_of_the_demonstration_is_what_its_step_list_wrote_in_the_work_folder_once_its_values_are_replaced(demonstration_recording):
    from _client_helpers import DEMONSTRATION_KEPT, demonstration_outputs, first_difference

    made, names = demonstration_outputs(demonstration_recording.work / "kept"), kept_demonstration_names()
    assert made and names
    for name in sorted(set(made) | set(names)):
        assert name in made and name in names, name
        kept = (DEMONSTRATION_KEPT / name).read_text(encoding="utf-8")
        if name.endswith((".out", ".args")):
            assert first_difference(json.loads(kept), json.loads(made[name])) is None, name
        else:
            assert kept == made[name], name


def test_the_names_of_the_kept_files_of_the_demonstration_are_the_two_reads_of_each_kept_state_and_the_two_decide_calls_both_ways():
    from _client_helpers import kept_names_of_the_demonstration
    from _demonstration_helpers import demonstration

    states = [action["keep"] for step in demonstration().STEPS for action in step["actions"] if "keep" in action]
    expected = {f"{state}.{read}.{part}" for state in states for read in ("status", "figures") for part in ("exit", "out", "err")}
    decides = [name for name in kept_names_of_the_demonstration() if name.startswith("decide-")]
    expected |= {f"{name}.{part}" for name in decides for part in ("args", "exit", "out", "err")}
    names = set(kept_demonstration_names())
    assert len(states) == 9 and len(decides) == 2
    for name in sorted(names | expected):
        assert name in names and name in expected, name


def test_each_kept_figures_read_is_shorter_than_the_output_limit_of_contract_json():
    limit = read_json(CLIENT / "contract.json")["max_buffer_bytes"]
    names = kept_figures_names()
    assert names
    for name in names:
        assert len((KEPT / f"{name}.out").read_bytes()) < limit, name


# Each kept read, with the keys that make its case: the counts of `pending_decisions` and `decisions`, the `withdrawn` values of
# `declared_deviations`, the `workload` of the Study, and for each Decision the `state` of its `evidence_change` (None when it is null) and
# whether `revision_changed` is among its `reasons`.
KEPT_CASES = {
    "status-success": (1, 0, [], "bike_day", []),
    "status-chinook-pending": (1, 0, [], "chinook", []),
    "status-several-pending": (2, 0, [], "bike_day", []),
    "status-decided": (0, 1, [], "bike_day", [(None, False)]),
    "status-deviation": (1, 0, [False, True, False], "bike_day", []),
    "status-rescored": (0, 1, [], "bike_day", [("evidence_rescored", True)]),
    "status-result-changed": (0, 2, [], "bike_day", [("result_changed", True), ("result_changed", True)]),
    "status-repeated": (0, 1, [], "bike_day", [("repeated", False)]),
    "status-chinook-decided": (0, 1, [], "chinook", [(None, False)]),
    "status-chinook-withheld": (1, 0, [], "chinook", []),
    "status-bike-withheld": (1, 0, [], "bike_day", []),
    "status-public-check": (1, 0, [], "bike_day", []),
    "status-chinook-spread": (1, 0, [], "chinook", []),
}


def test_each_kept_read_holds_the_case_it_is_kept_for():
    names = kept_status_names()
    for name, (pending, decided, withdrawn, workload, evidence) in KEPT_CASES.items():
        assert name in names, name
        payload = read_json(KEPT / f"{name}.out")
        assert (len(payload["pending_decisions"]), len(payload["decisions"])) == (pending, decided), name
        assert [entry["withdrawn"] for entry in payload["declared_deviations"]] == withdrawn, name
        assert payload["study"]["workload"] == workload, name
        found = [((d["evidence_change"] or {}).get("state"), "revision_changed" in [r["reason"] for r in d["reasons"]]) for d in payload["decisions"]]
        assert found == evidence, name


def test_status_public_check_holds_an_attempt_on_public_check_that_no_assessment_or_comparison_names():
    names = kept_status_names()
    assert "status-public-check" in names
    payload = read_json(KEPT / "status-public-check.out")
    [public] = [attempt for attempt in payload["attempts"] if attempt["request_id"] == "ml-public_check-seasonal_7"]
    records = json.dumps([payload["assessments"], payload["comparisons"]])
    assert public["attempt_id"] not in records and all(artifact["path"] not in records for artifact in public["artifacts"])
    assert payload["exposures"]["entries"] == [] and payload["check_informed"] == []


AGENT_DELTA_KEYS = ["candidate", "control", "definition", "metric", "reason", "unit", "value"]
REGRESSION_DELTA_KEYS = ["definition", "metric", "unit", "value"]

# Each kept read that holds a Comparison whose main `delta.value` is null, with, for each such Comparison, the keys of its delta record,
# its `reason` (None when the record has no such key) and whether its `paired_deltas_ref` is null; then the count of `pending_decisions`.
WITHHELD_CASES = {
    "status-chinook-withheld": ([(AGENT_DELTA_KEYS, "coverage_incomplete", True)], 1),
    "status-bike-withheld": ([(REGRESSION_DELTA_KEYS, None, False)], 1),
}


def strict_json(text: str):
    """The JSON value of `text`, refusing the `Infinity`, `-Infinity` and `NaN` tokens that Python's parser accepts by default."""

    def refused(token):
        raise AssertionError(f"{token} is not JSON")

    return json.loads(text, parse_constant=refused)


def test_each_kept_read_whose_comparison_withholds_its_delta_holds_the_record_shape_of_its_track_and_is_strict_json():
    holders = {}
    for name in kept_status_names():
        payload = strict_json((KEPT / f"{name}.out").read_text(encoding="utf-8"))
        withheld = [c for c in payload.get("comparisons", []) if c["delta"]["value"] is None]
        if withheld:
            shapes = [(sorted(c["delta"]), c["delta"].get("reason"), c["paired_deltas_ref"] is None) for c in withheld]
            holders[name] = (shapes, len(payload["pending_decisions"]))
    assert holders == WITHHELD_CASES


# --- the listings over the client's sources ---------------------------------------------------------------------------------------

# Names whose uses the client's sources may hold, each with the files allowed to hold it. A name with no file is held by none.
# Matching is by text: a name is found as a substring, except the two patterns, which are regular expressions, case-insensitive.
PROCESS_NAMES = ["child_process", "spawn", "node:net", "node:http"]
PROCESS_PATTERNS = {"exec(": r"(?<!\.)\bexec\(", "shell": r"\bshell\b"}
VSCODE_RUNNERS = ["createTerminal", "sendText", "executeTask", "ShellExecution", "ProcessExecution", "CustomExecution", "startDebugging"]
STATE_NAMES = ["globalState", "workspaceState", "setState", "localStorage"]
WRITE_NAMES = ["writeFile", "appendFile", "createWriteStream"]
# The names of a watcher and of a read on visibility or on a timer, and the names that read or open a file.
WATCH_NAMES = ["createFileSystemWatcher", "watch(", "watchFile", "onDidChangeTextDocument", "setInterval"]
FILE_READ_NAMES = ["readFile", "readFileSync", "createReadStream", "openTextDocument", "showTextDocument", "vscode.open", "workspace.fs"]
# The names of a call to a language model through VS Code.
MODEL_NAMES = ["selectChatModels", "sendRequest"]
EXPECTED_LISTING = {
    ("clients/vscode/src/bridge.ts", "child_process"),
    ("clients/vscode/src/panel.ts", "showTextDocument"),
    ("clients/vscode/src/journey/html.ts", "readFile"),
    ("clients/vscode/src/journey/html.ts", "readFileSync"),
    # Spec 5.3 (T26b): "one debounced file watch, no polling" of the Study's write journal.
    ("clients/vscode/src/journey/watch.ts", "watch("),
    # Spec 5.4 (T27): the panel theme is kept in the extension's globalState, this panel only (ADR 0010, rule 10).
    # Spec 5.6 of Parity v1: "The answer is kept in the extension's `globalState` under the three keys of `OLD/…/lib/localstore.js`".
    ("clients/vscode/src/extension.ts", "globalState"),
    # chadlis/hypotrail#621: "A VS Code command starts Marimo with `--watch` on the Study's notebook." It opens a VS Code terminal
    # that runs the Marimo program itself (on Windows only a marimo.exe, never a .cmd or .bat that cmd.exe would run), with its
    # arguments as a list, and no text is typed into it.
    ("clients/vscode/src/notebook-command.ts", "createTerminal"),
    # chadlis/hypotrail#624: "Each Decision carries [...] the declared agent (client, version, model, digest of the guide file)." The
    # bridge reads the extension's own package.json and guide file to declare them; `readFile` is found inside `readFileSync`.
    ("clients/vscode/src/bridge.ts", "readFile"),
    ("clients/vscode/src/bridge.ts", "readFileSync"),
}
STUDY_FILE_HOLDERS = ["clients/vscode/src/studies.ts"]
# Names each found exactly once in the client's sources, in the file given: the one call that creates a webview panel,
# the one assignment of a webview's document, the one receiver of the document's messages, the one visibility callback
# allowed by #283 to cache an already-read lesson when hidden, and the one call that shows a file of the Study in the editor.
ONCE_NAMES = {
    "createWebviewPanel": "clients/vscode/src/panel.ts",
    ".html =": "clients/vscode/src/panel.ts",
    "onDidReceiveMessage": "clients/vscode/src/panel.ts",
    "onDidChangeViewState": "clients/vscode/src/panel.ts",
    "showTextDocument": "clients/vscode/src/panel.ts",
}
CHILD_PROCESS_IMPORT = 'import { execFile } from "node:child_process";'
VSCODE_IMPORT = 'import * as vscode from "vscode";'


def listing(files: dict) -> set:
    """Each pair (file, name) for a name of the lists above that the file holds."""
    found = set()
    for path, text in files.items():
        for name in PROCESS_NAMES + VSCODE_RUNNERS + STATE_NAMES + WRITE_NAMES + WATCH_NAMES + FILE_READ_NAMES + MODEL_NAMES:
            if name in text:
                found.add((path, name))
        for name, pattern in PROCESS_PATTERNS.items():
            if re.search(pattern, text, re.I):
                found.add((path, name))
    return found


def listing_problems(files: dict) -> list:
    """What the listing finds against its own lists, both ways, and the import lines that are not the two conventions."""
    problems = []
    found = listing(files)
    problems += [f"found and not expected: {pair}" for pair in sorted(found - EXPECTED_LISTING)]
    problems += [f"expected and not found: {pair}" for pair in sorted(EXPECTED_LISTING - found)]
    for path, text in files.items():
        for line in text.splitlines():
            if "child_process" in line and (path != "clients/vscode/src/bridge.ts" or line.strip() != CHILD_PROCESS_IMPORT):
                problems.append(f"{path}: {line.strip()}")
            if 'from "vscode"' in line and line.strip() != VSCODE_IMPORT:
                problems.append(f"{path}: {line.strip()}")
    for name, where in ONCE_NAMES.items():
        held = sorted((path, text.count(name)) for path, text in files.items() if name in text)
        if held != [(where, 1)]:
            problems.append(f"{name} is held by {held}, not once by {where}")
    holders = sorted(path for path, text in files.items() if "study.json" in text)
    if holders != STUDY_FILE_HOLDERS:
        problems.append(f"the files that name study.json: {holders}")
    return problems


def test_only_the_bridge_starts_a_process_and_only_through_execfile_and_no_source_keeps_state_writes_a_file_or_reads_study_json():
    """The listing is bounded by the conventions of D-083 on chadlis/hypotrail#75: only `src/bridge.ts` imports `node:child_process`, and only
    as `import { execFile } from "node:child_process"`; `vscode` is imported only as `import * as vscode from "vscode"`. The stop rule of D-054
    on chadlis/hypotrail#75, read with `clients/vscode/src/` in the place of `src/`: "**Stop rule.** A later escape that code under `src/`
    actually uses is a blocker. An escape that is only planted is a stated limit, written down in the test's docstring and in the PR body."
    """
    files = sources()
    assert "clients/vscode/src/bridge.ts" in files
    assert listing_problems(files) == []


PLANTED = [
    ("a second file that imports spawn", "clients/vscode/src/other.ts", 'import { spawn } from "node:child_process";\n'),
    ("exec( in the bridge", "clients/vscode/src/bridge.ts", "exec(command);\n"),
    ("a require of child_process", "clients/vscode/src/other.ts", 'const cp = require("child_process");\n'),
    ("a named import from vscode", "clients/vscode/src/other.ts", 'import { window } from "vscode";\n'),
    ("the word in a comment", "clients/vscode/src/other.ts", "// opens a Shell\n"),
    ("node:net", "clients/vscode/src/other.ts", 'import * as net from "node:net";\n'),
    ("node:http", "clients/vscode/src/other.ts", 'import * as http from "node:http";\n'),
    *[(name, "clients/vscode/src/other.ts", f"vscode.window.{name}();\n") for name in VSCODE_RUNNERS],
    *[(name, "clients/vscode/src/other.ts", f"context.{name}.update();\n") for name in STATE_NAMES + WRITE_NAMES],
    ("a second file that names study.json", "clients/vscode/src/other.ts", 'const marker = "study.json";\n'),
    ("a second panel created in another file", "clients/vscode/src/other.ts", 'vscode.window.createWebviewPanel("x", "x", 1, {});\n'),
    ("a second document assigned", "clients/vscode/src/panel.ts", 'other.webview.html = "<p></p>";\n'),
    ("a second message receiver", "clients/vscode/src/other.ts", "other.webview.onDidReceiveMessage(listen);\n"),
    ("onDidChangeViewState", "clients/vscode/src/other.ts", "vscode.workspace.onDidChangeViewState(target);\n"),
    ("a second visibility callback in the panel", "clients/vscode/src/panel.ts", "panel.onDidChangeViewState(listen);\n"),
    ("a second opening of a file in the panel", "clients/vscode/src/panel.ts", "void vscode.window.showTextDocument(other);\n"),
    *[(name, "clients/vscode/src/other.ts", f"vscode.workspace.{name}(target);\n") for name in WATCH_NAMES + FILE_READ_NAMES],
    ("selectChatModels", "clients/vscode/src/tools.ts", "const models = await vscode.lm.selectChatModels();\n"),
    ("sendRequest", "clients/vscode/src/tools.ts", "const response = await model.sendRequest(messages);\n"),
]


@pytest.mark.parametrize("case, path, line", PLANTED, ids=[case for case, _, _ in PLANTED])
def test_a_planted_escape_is_found_by_the_listing(case, path, line):
    files = sources()
    files[path] = files.get(path, "") + line
    assert listing_problems(files) != [], case


# The module-level `let` bindings of the client's sources, each with what it holds: the handle of the webview panel, one entry each of
# "The closed list of what the client's extension holds in memory, from L2.5 on" (chadlis/hypotrail#103, comment 7100122376), and the
# entry that D-107 on chadlis/hypotrail#75 adds to it: "The closed list of #103 (7100122376) gains "the last figures read" by a dated
# line under this decision."
LET_BINDINGS = {
    ("clients/vscode/src/panel.ts", "panel"): "the handle of the webview panel",
    ("clients/vscode/src/panel.ts", "target"): "1. the target the panel was opened on",
    ("clients/vscode/src/panel.ts", "held"): "2. the last object a read gave back with `success`",
    ("clients/vscode/src/panel.ts", "unanswered"): "3. from a `no_answer` of a write to that call's answer: its request id, with the call's five identity values and the read sequence it passed",
    ("clients/vscode/src/panel.ts", "inFlight"): "4. whether a call is in flight",
    ("clients/vscode/src/panel.ts", "figures"): "the last figures read",
    # "`panel.ts` makes the read after the figures read and holds its object as it holds `figures`." (chadlis/hypotrail#262)
    ("clients/vscode/src/panel.ts", "profile"): "the answer of the last profile read",
    # D-178 on chadlis/hypotrail#75, item 2, with the #283 line "`bridge.ts` gains `readLesson`, with the same limits as `readFigures`".
    ("clients/vscode/src/panel.ts", "lesson"): "the answer of the last lesson read",
    ("clients/vscode/src/panel.ts", "journey"): "the current journey document's message receiver",
    ("clients/vscode/src/panel.ts", "opening"): "the generation of the newest open request",
    ("clients/vscode/src/panel.ts", "watching"): "the watch of the journey Study's write journal (spec 5.3)",
    ("clients/vscode/src/panel.ts", "themes"): "the store of the journey panel's theme, the extension's globalState (spec 5.4)",
    ("clients/vscode/src/journey/picked.ts", "picked"): "the value the read tool last read at a choice, with its Study and Write sequence",
    ("clients/vscode/src/panel.ts", "learnMemento"): "the extension's globalState, handed to the learning layer's local store (spec 5.6)",
}


# The bridge function that starts the figures call, with the one file that defines it and the one file that calls it.
FIGURES_CALL = "readFigures"
FIGURES_CALL_HOLDERS = {"clients/vscode/src/bridge.ts": 1, "clients/vscode/src/panel.ts": 1}


def figures_call_counts(files: dict) -> dict:
    """{file: count} of the matches of `\\bNAME\\(` for the bridge function of the figures call, over the files that hold one."""
    pattern = re.compile(rf"\b{FIGURES_CALL}\(")
    return {path: len(pattern.findall(text)) for path, text in files.items() if pattern.search(text)}


def test_the_figures_call_is_defined_in_the_bridge_and_called_once_in_the_panel_and_named_nowhere_else_both_ways():
    """The panel makes the figures call after each status read and at no other time; this listing finds the one place it is called.
    It is bounded by its convention: the function is called by its own name, not through an alias, a property or a re-export, and a
    call made another way escapes it. The stop rule of D-054 on chadlis/hypotrail#75 applies: "**Stop rule.** A later escape that code
    under `src/` actually uses is a blocker. An escape that is only planted is a stated limit, written down in the test's docstring and
    in the PR body."
    """
    assert figures_call_counts(sources()) == FIGURES_CALL_HOLDERS


def test_a_planted_second_call_of_the_figures_read_is_found_by_the_listing():
    files = sources()
    files["clients/vscode/src/extension.ts"] += f"void {FIGURES_CALL}(root, study);\n"
    assert figures_call_counts(files) != FIGURES_CALL_HOLDERS


def let_bindings(files: dict) -> set:
    """Each pair (file, name) for a line of a file that starts with `let `."""
    return {(path, re.match(r"let\s+([A-Za-z_$][\w$]*)", line)[1]) for path, text in files.items() for line in text.splitlines() if line.startswith("let ")}


def test_the_module_level_let_bindings_of_the_client_sources_are_the_listed_ones_each_naming_what_it_holds_both_ways():
    """What a binding's value holds at run time is not a property of the source text: this listing goes no further than the names."""
    assert let_bindings(sources()) == set(LET_BINDINGS)


def test_a_planted_third_entry_held_in_memory_is_found_by_the_let_listing():
    files = sources()
    files["clients/vscode/src/panel.ts"] += "let notice: string | undefined;\n"
    assert let_bindings(files) - set(LET_BINDINGS) == {("clients/vscode/src/panel.ts", "notice")}


@pytest.mark.parametrize("line", ["const found = pattern.exec(text);\n", "function buildShellLess() {}\nconst x = buildShell;\n"])
def test_a_method_named_exec_and_a_name_that_holds_the_word_are_not_found(line):
    files = sources()
    files["clients/vscode/src/other.ts"] = line
    assert listing_problems(files) == []


# --- the licence -------------------------------------------------------------------------------------------------------------------


def test_no_licence_file_no_licence_key_in_the_manifest_and_the_readme_licence_section_reads_not_chosen_yet():
    assert [name for name in tracked() if re.match(r"(license|licence|copying)", Path(name).name, re.I)] == []
    assert "license" not in read_json(CLIENT / "package.json")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.split("## License\n", 1)[1].strip().splitlines()[0] == "Not chosen yet."


def test_no_client_file_but_the_lockfile_holds_copyright_or_license_and_the_lockfile_root_entry_has_no_license_key():
    files = tracked("clients/vscode")
    assert "clients/vscode/package-lock.json" in files
    def repo_licence_text(path):
        text = (ROOT / path).read_text(encoding="utf-8")
        if path in {
            "clients/vscode/test/cli/lesson/with-pack-bike.out",
            "clients/vscode/test/cli/lesson/with-illustration-bike.out",
            "clients/vscode/test/lesson-packs-panel.test.ts",
        }:
            # Exact data values of the synthetic pack. The VS Code client itself has no licence declaration.
            return re.sub(r'(?<=licence: ")unlicensed(?=")|(?<="licence": ")unlicensed(?=")', "", text)
        return text

    holding = [f for f in files if f != "clients/vscode/package-lock.json" and re.search(r"copyright|license", repo_licence_text(f), re.I)]
    assert holding == []
    assert "license" not in read_json(CLIENT / "package-lock.json")["packages"][""]


# --- the ported passages -----------------------------------------------------------------------------------------------------------

NOTE = re.compile(r"// Ported from hypotrail/hypotrail@4ef4925, clients/vscode-companion/(?P<path>[^:\s]+):(?P<lines>\d+(?:-\d+)?)\.")
CHAPTER = ROOT / "docs" / "handbook" / "chapters" / "18-vscode-client.html"
# The companion's places that hold French: no note may name them.
FRENCH_PLACES = re.compile(r"^(lib/l10n\.js|media/copy-fr/.*)$")


def ported_sentence(chapter: str) -> str:
    found = re.findall(r'<p id="ported-passages">(.*?)</p>', chapter, re.S)
    assert len(found) == 1, "the chapter has no single sentence that lists the ported passages"
    return found[0]


def provenance_problems(files: dict, sentence: str) -> list:
    """Each note that is not of the form, each note the sentence does not list, each entry of the sentence with no note."""
    problems, notes = [], []
    for path, text in files.items():
        for line in text.splitlines():
            if line.lstrip().startswith("// Ported from"):
                match = NOTE.fullmatch(line.strip())
                if not match:
                    problems.append(f"{path}: a note of another form: {line.strip()}")
                    continue
                notes.append((match["path"], match["lines"]))
                first = int(match["lines"].split("-")[0])
                if FRENCH_PLACES.match(match["path"]) or (match["path"] == "lib/refusals.js" and first >= 99):
                    problems.append(f"{path}: a note that names a place holding French: {line.strip()}")
    listed = re.findall(r"clients/vscode-companion/([^:\s<]+):(\d+(?:-\d+)?)", sentence)
    problems += [f"a note the handbook does not list: {n}" for n in sorted(set(notes) - set(listed))]
    problems += [f"a handbook entry with no note: {n}" for n in sorted(set(listed) - set(notes))]
    return problems


def client_files() -> dict:
    return {name: (ROOT / name).read_text(encoding="utf-8") for name in tracked("clients/vscode")}


def test_every_provenance_note_has_its_form_and_the_notes_equal_the_handbook_sentence_both_ways():
    assert CHAPTER.is_file(), "the handbook has no chapter for the client"
    assert provenance_problems(client_files(), ported_sentence(CHAPTER.read_text(encoding="utf-8"))) == []


NOTE_LINE = "// Ported from hypotrail/hypotrail@4ef4925, clients/vscode-companion/lib/cli.js:224-227."
PLANTED_NOTES = [
    ("a note in another form", {"clients/vscode/src/x.ts": "// Ported from the companion, lib/cli.js.\n"}, "none"),
    ("a note the handbook does not list", {"clients/vscode/src/x.ts": NOTE_LINE + "\n"}, "none"),
    ("a handbook entry with no note", {}, "clients/vscode-companion/lib/cli.js:224-227"),
    ("a note that names French", {"clients/vscode/src/x.ts": NOTE_LINE.replace("lib/cli.js:224-227", "lib/l10n.js:1-5") + "\n"}, "clients/vscode-companion/lib/l10n.js:1-5"),
]


@pytest.mark.parametrize("case, files, sentence", PLANTED_NOTES, ids=[case for case, _, _ in PLANTED_NOTES])
def test_a_planted_provenance_fault_is_found(case, files, sentence):
    assert provenance_problems(files, sentence) != [], case
    assert provenance_problems({"clients/vscode/src/x.ts": NOTE_LINE + "\n"}, "clients/vscode-companion/lib/cli.js:224-227") == []


def test_no_tracked_client_file_is_javascript():
    assert [f for f in tracked("clients/vscode") if re.search(r"\.(js|mjs|cjs|jsx)$", f)] == []


# --- the README ----------------------------------------------------------------------------------------------------------------------

README_LINE = "- [`clients/vscode/`](clients/vscode/): the VS Code client (the extension, its CLI bridge, the Study panel and the Copilot tools)."


def test_where_to_look_names_the_client_directory_which_holds_the_manifest():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    where = readme.split("## Where to look\n", 1)[1].split("\n## ", 1)[0]
    assert README_LINE in where.splitlines()
    assert (CLIENT / "package.json").is_file()


def test_the_readme_says_the_first_pending_decision_is_in_now_the_others_under_waiting_and_the_study_so_far_in_moments_and_steps():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    panel = readme.split("## Use the VS Code panel\n", 1)[1].split("\n## ", 1)[0]
    paragraph = panel.strip().split("\n\n", 1)[0]
    assert "the first pending decision, whole, with its evidence" in paragraph, paragraph
    assert '"Waiting"' in paragraph and "each other pending decision" in paragraph, paragraph
    labels = json.loads((CLIENT / "contract.json").read_text(encoding="utf-8"))["labels"]
    for moment in ("Frame", "Produce", "Assess and compare", "Decide and follow"):
        assert moment in labels and f'"{moment}"' in paragraph, moment
    assert "one line per step" in paragraph and "review form, then its chart, then its limitation" in paragraph, paragraph
    assert "with the pending decisions and their evidence" not in paragraph, paragraph


def test_the_readme_attaches_the_learning_layer_setting_to_the_learning_aids_only():
    """ADR 0010 point 9: "No setting hides a piece of evidence, a warning, a limitation or a decision's level." The README names
    the setting in the sentence that lists the aids it governs, before the drawers and the end's figures that it does not touch."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    panel = readme.split("## Use the VS Code panel\n", 1)[1].split("\n## ", 1)[0]
    sentence, = [line for line in re.split(r"(?<=\.) ", panel) if "`hypotrail.learningLayer`" in line]
    assert '"My notions"' in sentence and "glossary hovers" in sentence and '"Predict before you look"' in sentence, sentence
    assert panel.index("`hypotrail.learningLayer`") < panel.index('"What if?"') < panel.index('"The data"'), sentence


# --- the bridge's writes ----------------------------------------------------------------------------------------------------------


def leaf_commands() -> dict:
    """{command: {flag: required}} of every command of the parser that takes no further command."""
    from hypotrail.cli import build_parser

    leaves = {}

    def walk(parser, path):
        subs = [a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"]
        if not subs:
            leaves[" ".join(path)] = {flag: a.required for a in parser._actions for flag in a.option_strings if flag not in ("-h", "--help")}
        for sub in subs:
            for name, child in sub.choices.items():
                walk(child, (*path, name))

    walk(build_parser(), ())
    return leaves


def test_the_decide_argument_lists_the_client_tests_keep_are_accepted_by_the_parser_and_give_back_their_values():
    from hypotrail.cli import build_parser

    lists = read_json(CLIENT / "test" / "decide-arguments.json")
    assert len(lists) == 5
    assert [(each["decision"]["question"], each["decision"]["option"]) for each in lists if each["decision"]["question"] == "-x"] == [("-x", "--study")]
    for each in lists:
        assert each["arguments"][0] == "decide", each["name"]
        parsed = build_parser().parse_args(each["arguments"])
        decision = each["decision"]
        assert str(parsed.study) == each["study"], each["name"]
        assert (parsed.question, parsed.option, parsed.author) == (decision["question"], decision["option"], decision["author"]), each["name"]
        assert parsed.source == decision.get("source"), each["name"]
        assert parsed.artifact == decision["cited_ids"], each["name"]
        assert (parsed.request_id, parsed.read_sequence, parsed.json) == (decision["request_id"], decision["read_sequence"], True), each["name"]
        assert (parsed.question_id, parsed.option_id) == (decision.get("question_id"), decision.get("option_id")), each["name"]
        assert parsed.words == [("text", text) for text in decision.get("words", [])], each["name"]
        assert (parsed.channel, parsed.by) == (decision.get("channel"), decision.get("by")), each["name"]


def test_a_real_decide_started_from_the_tools_argument_list_with_words_records_them_whole_as_chat_relayed(tmp_path):
    """The case with words of `decide-arguments.json`, which `tools-write.test.ts` shows to be the list the write tool builds, run by the
    CLI on a Study: its `--study` and `--artifact` set to that Study and an id it holds, its `--read-sequence` to the Study's."""
    from _study_helpers import init_study, run_cli

    [case] = [each for each in read_json(CLIENT / "test" / "decide-arguments.json") if each["decision"].get("words")]
    study, payload = init_study(tmp_path)
    values = {"--study": str(study), "--artifact": payload["references_id"], "--read-sequence": "2"}
    arguments = [f"{name}={values[name]}" if name in values else argument for argument in case["arguments"] for name in [argument.split("=", 1)[0]]]
    code, out, err = run_cli(*arguments)
    assert code == 0, (out, err)
    words = json.loads(out)["decision"]["words"]
    assert words == {"texts": case["decision"]["words"], "channel": "chat_relayed", "by": case["decision"]["by"], "authenticated": False}


KEPT_WRITES = [
    "decide-success",
    "decide-replay",
    "decide-study-changed",
    "decide-write-sequence-ahead",
    "decide-request-conflict",
    "decide-invalid-arguments",
    "decide-study-not-found",
]


def test_the_kept_decide_outputs_are_the_clis_own_once_each_uuid_and_the_scratch_folder_are_replaced(tmp_path):
    from _client_helpers import decide_outputs, kept

    made = decide_outputs(tmp_path)
    assert sorted(made) == sorted(KEPT_WRITES)
    for name in KEPT_WRITES:
        assert kept(name) == made[name], name
    codes = {name: json.loads(made[name][1]).get("error", {}).get("code") for name in KEPT_WRITES}
    assert codes == {
        "decide-success": None,
        "decide-replay": None,
        "decide-study-changed": "STUDY_CHANGED",
        "decide-write-sequence-ahead": "WRITE_SEQUENCE_AHEAD",
        "decide-request-conflict": "REQUEST_CONFLICT",
        "decide-invalid-arguments": "INVALID_ARGUMENTS",
        "decide-study-not-found": "STUDY_NOT_FOUND",
    }
    assert made["decide-invalid-arguments"][2].startswith("usage: ")


def test_the_client_read_and_write_contract_matches_the_cli_leaf_commands():
    contract = read_json(CLIENT / "contract.json")
    leaves = leaf_commands()
    assert contract["reads"] == ["status", "figures", "profile", "lesson"] and contract["writes"] == ["decide", "explore", "report"]
    for command in contract["reads"] + contract["writes"]:
        assert command in leaves, command
    for command in ("decide", "explore"):
        assert leaves[command].get("--request-id") is True and leaves[command].get("--read-sequence") is True, command
    assert leaves["report"]["--read-sequence"] is False
    assert {"--lesson", "--handoff"} <= leaves["report"].keys()
    for command in ("assess", "compare", "recover", "init"):
        assert command not in contract["reads"] + contract["writes"], command


# --- the panel and deep links ---------------------------------------------------------------------------------------------------


def test_the_manifest_contributes_the_study_stations_and_notebook_commands_and_their_titles():
    commands = read_json(CLIENT / "package.json").get("contributes", {}).get("commands")
    assert commands == [
        {"command": "hypotrail.openPanel", "title": "Hypotrail: Open the Study panel"},
        {"command": "hypotrail.openReviewer", "title": "Hypotrail: Open the Study in Reviewer Mode"},
        {"command": "hypotrail.showStations", "title": "Hypotrail: Show stations"},
        {"command": "hypotrail.openNotebook", "title": "Hypotrail: Open the Study notebook in Marimo"},
    ]


# --- the Copilot tools ----------------------------------------------------------------------------------------------------------

# The language-model tools, by name, with the reference name and the input schema each is contributed with.
TOOLS = {
    "hypotrail_read_study": {
        "toolReferenceName": "hypotrailStudy",
        "properties": {
            "delegation": {"type": "boolean"},
            "study": {"type": "string"},
            "track": {"type": "string", "enum": ["temporal_regression", "tool_using_agent"]},
            "part": {"type": "string", "enum": ["pause", "cards", "path", "glossary", "status", "lesson", "fold", "resume", "audit"]},
            "step": {"type": "string"},
            "value": {"type": "string"},
            "fold": {"type": "string", "enum": ["data_card", "quality_first", "quality_second", "step_card"]},
            "at_sequence": {"type": "integer", "minimum": 0},
            "since": {"type": "integer", "minimum": 0},
            "station": {"type": "string"},
            "fields": {"type": "array", "items": {"type": "string"}},
        },
        "required": [],
    },
    "hypotrail_decide": {
        "toolReferenceName": "hypotrailDecide",
        "properties": {
            "question": {"type": "string"},
            "option": {"type": "string"},
            "author": {"type": "string", "enum": ["human", "proxy"]},
            "cited_ids": {"type": "array", "items": {"type": "string"}},
            "source": {"type": "string"},
            "read_sequence": {"type": "integer", "minimum": 0},
            "words": {"type": "array", "items": {"type": "string"}},
            "question_id": {"type": "string"},
            "option_id": {"type": "string"},
            "by": {"type": "string"},
            "study": {"type": "string"},
        },
        "required": ["question", "option", "author", "cited_ids", "read_sequence", "study"],
    },
    "hypotrail_advance": {
        "toolReferenceName": "hypotrailAdvance",
        "properties": {
            "study": {"type": "string"},
            "read_sequence": {"type": "integer", "minimum": 0},
            "automatic": {"type": "boolean"},
        },
        "required": ["study", "read_sequence"],
    },
    "hypotrail_check_text": {
        "toolReferenceName": "hypotrailCheckText",
        "properties": {
            "study": {"type": "string"},
            "text": {"type": "string"},
            "user_text": {"type": "string"},
        },
        "required": ["study", "text"],
    },
    "hypotrail_answer": {
        "toolReferenceName": "hypotrailAnswer",
        "properties": {
            "delegated": {"type": "boolean"},
            "study": {"type": "string"},
            "pause_id": {"type": "string"},
            "option_id": {"type": "string"},
            "value_id": {"type": "string"},
            "words": {"type": "array", "items": {"type": "string"}},
            "restatement": {"type": "string"},
            "moment_message": {"type": "string"},
            "read_sequence": {"type": "integer", "minimum": 0},
        },
        "required": ["study", "pause_id", "option_id", "read_sequence"],
    },
    "hypotrail_deliver": {
        "toolReferenceName": "hypotrailDeliver",
        "properties": {
            "study": {"type": "string"},
            "deliverable": {"type": "string", "enum": ["lesson", "notebook", "workbench"]},
            "read_sequence": {"type": "integer", "minimum": 0},
        },
        "required": ["study", "deliverable", "read_sequence"],
    },
    "hypotrail_run": {
        "toolReferenceName": "hypotrailRun",
        "properties": {
            "study": {"type": "string"},
            "command": {"type": "string", "enum": ["run", "import", "assess", "compare", "profile", "report", "explore", "recover"]},
            "arguments": {"type": "array", "items": {"type": "string"}},
            "read_sequence": {"type": "integer", "minimum": 0},
        },
        "required": ["study", "command", "arguments"],
    },
}


def manifest_tools() -> dict:
    """{name: entry} of the manifest's `contributes.languageModelTools`."""
    return {entry.get("name"): entry for entry in read_json(CLIENT / "package.json").get("contributes", {}).get("languageModelTools", [])}


def test_the_manifest_contributes_the_six_copilot_tools_their_reference_names_and_activation_events_and_no_other():
    manifest = read_json(CLIENT / "package.json")
    tools = manifest_tools()
    assert len(manifest.get("contributes", {}).get("languageModelTools", [])) == len(TOOLS)
    assert set(tools) == set(TOOLS)
    for name, expected in TOOLS.items():
        assert tools[name]["name"] == name
        assert tools[name]["toolReferenceName"] == expected["toolReferenceName"], name
        assert tools[name]["canBeReferencedInPrompt"] is True, name
        assert tools[name]["inputSchema"]["type"] == "object", name
    events = manifest.get("activationEvents", [])
    expected = [
        "onUri", "onLanguageModelTool:hypotrail_read_study", "onLanguageModelTool:hypotrail_decide",
        "onLanguageModelTool:hypotrail_run", "onLanguageModelTool:hypotrail_advance", "onLanguageModelTool:hypotrail_check_text", "onLanguageModelTool:hypotrail_answer",
        "onLanguageModelTool:hypotrail_deliver",
    ]
    assert sorted(events) == sorted(expected)
    for event in expected:
        assert event in events, event


def test_the_input_schema_of_each_copilot_tool_holds_its_properties_with_their_types_and_minimum_and_required_inputs_and_no_request_id_or_mode():
    tools = manifest_tools()
    assert set(tools) == set(TOOLS)
    for name, expected in TOOLS.items():
        schema = tools[name]["inputSchema"]
        assert set(schema.get("properties", {})) == set(expected["properties"]), name
        for key, value in expected["properties"].items():
            given = schema["properties"][key]
            assert {k: given.get(k) for k in value} == value, (name, key)
            assert given.get("minimum") == value.get("minimum"), (name, key)
        assert sorted(schema.get("required", [])) == sorted(expected["required"]), name
        for absent in ("request_id", "mode"):
            assert absent not in schema.get("properties", {}), (name, absent)


def test_the_write_tools_inputs_less_study_are_the_client_refusal_fields_less_request_id_and_channel_both_ways():
    inputs = set(manifest_tools()["hypotrail_decide"]["inputSchema"]["properties"]) - {"study"}
    fields = set(read_json(CLIENT / "contract.json")["client_refusal_fields"]) - {"request_id", "channel"}  # the tool declares the channel itself
    assert sorted(inputs - fields) == []
    assert sorted(fields - inputs) == []


def test_the_files_of_the_client_sources_that_name_decide_author_are_the_panel_alone():
    assert sorted(path for path, text in sources().items() if "decide_author" in text) == ["clients/vscode/src/panel.ts"]


def test_the_files_of_the_client_sources_that_name_the_channel_panel_are_the_panel_alone_and_the_copilot_tool_never_sends_it():
    # "an agent never declares `panel`" (D-149, words S1): the channel is written once, by the panel, for the words of its own box.
    files = sources()
    protocol_path = "clients/vscode/src/journey/protocol.ts"
    # The companion's init envelope uses the same word as a surface discriminator.
    # Exclude only its declaration; every other occurrence is still inventoried.
    surface_declaration = '  const PANEL_SURFACE = "panel";\n'
    assert files[protocol_path].count(surface_declaration) == 1
    files[protocol_path] = files[protocol_path].replace(surface_declaration, "")
    named = sorted(path for path, text in files.items() if re.search(r"""["'`]panel["'`]""", text))
    assert named == ["clients/vscode/src/panel.ts"]
    tools = (ROOT / "clients" / "vscode" / "src" / "tools.ts").read_text(encoding="utf-8")
    assert 'const CHANNEL = "chat_relayed";' in tools
    # Each channel the tool passes is the constant above, or none.
    assert {value.strip() for value in re.findall(r"channel: ([^,\n})]*)", tools)} == {"undefined", "input.words === undefined ? undefined : CHANNEL"}


def test_the_authority_of_the_three_link_forms_is_the_manifests_publisher_and_name_and_the_third_names_an_anchor():
    manifest = read_json(CLIENT / "package.json")
    forms = read_json(CLIENT / "contract.json").get("link_forms", [])
    assert len(forms) == 3
    assert [re.match(r"vscode://([^/]+)/", form)[1] for form in forms] == [f"{manifest['publisher']}.{manifest['name']}"] * 3
    assert forms[2] == f"{forms[0]}#{{anchor}}"


# --- the texts of a pending decision ------------------------------------------------------------------------------------------------


def pending_texts() -> list:
    """The question's text and each option's text and consequence, as the core holds them (`hypotrail.core.decisions`)."""
    from hypotrail.core.decisions import PENDING_OPTIONS, PENDING_QUESTION

    return [PENDING_QUESTION["text"]] + [option[key] for option in PENDING_OPTIONS for key in ("text", "consequence")]


def pending_text_holders(files: dict) -> list:
    """Each pair (file, text) for a text of a pending decision that a file holds."""
    return [(path, text) for path, held in sorted(files.items()) for text in pending_texts() if text in held]


def client_source_and_contract() -> dict:
    return {**sources(), "clients/vscode/contract.json": (CLIENT / "contract.json").read_text(encoding="utf-8")}


def test_no_client_source_and_not_contract_json_holds_a_text_of_the_pending_decision():
    assert len(pending_texts()) == 7
    assert pending_text_holders(client_source_and_contract()) == []


def test_a_planted_file_that_holds_an_option_text_is_found():
    from hypotrail.core.decisions import PENDING_OPTIONS

    files = client_source_and_contract()
    files["clients/vscode/src/other.ts"] = f'const option = "{PENDING_OPTIONS[1]["text"]}";\n'
    assert pending_text_holders(files) == [("clients/vscode/src/other.ts", PENDING_OPTIONS[1]["text"])]


# --- the panel's own words ------------------------------------------------------------------------------------------------------

# The two headings that name the keys `warnings` and `limitations` of a Comparison; the _Avoid_ entry that lists "limitation" and
# "warning" is about naming a Declared deviation, not these keys.
# "Revision" is shown as "Protocol revision N", and that exact label is exempted by name (D-136).
# "**Avoid:** named exemptions for "Revision" and "Data profile"." (D-136, the drive's choice, 7174768926, point 5); the glossary's
# _Avoid_ "profile" is about naming a Mode, and "A data profile, a read of a **Workload**'s `train` data, is named here in lower case and
# has no entry" (GLOSSARY.md). The step's name and the two sentences chadlis/hypotrail#262 prints are exempted by name.
AVOID_EXEMPT = (
    "Warnings of the Comparison",
    "Limitations of the Comparison",
    "Protocol revision",
    "Data profile",
    "The data profile could not be read.",
    "The Workload as declared now no longer gives this Study's Protocol; the profile is read from the Study's own data.",
)


def avoided_words(glossary: str) -> list:
    """Each word or phrase of the _Avoid_ lines of the glossary, the text before any parenthesis."""
    lines = [line.split("_Avoid_:", 1)[1] for line in glossary.splitlines() if line.startswith("_Avoid_:")]
    return sorted({part.split("(", 1)[0].strip() for line in lines for part in line.split(",") if part.split("(", 1)[0].strip()})


def avoided_in(entries: list, words: list) -> list:
    """(entry, word) for each word found as a whole word in an entry, ignoring case, the exempted headings left out."""
    return [(entry, word) for entry in entries if entry not in AVOID_EXEMPT for word in words if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", entry, re.I)]


def test_no_entry_of_the_label_list_or_of_the_applies_phrases_holds_a_word_under_avoid_in_the_glossary_but_the_labels_exempted_by_name():
    words = avoided_words((ROOT / "GLOSSARY.md").read_text(encoding="utf-8"))
    assert {"run", "label", "limitation", "warning", "case"} <= set(words)
    contract = read_json(CLIENT / "contract.json")
    labels = contract["labels"]
    assert set(AVOID_EXEMPT) <= set(labels)
    phrases = [entry.split("=", 1)[1] for entry in contract["applies_phrases"]]
    # The Journey entry reserves "stations" for a distinct meaning. ADR 0009
    # keeps the legacy station selector and its existing contract label.
    assert avoided_in(labels + phrases, words) == [("Stations and lessons", "stations")]


# --- the run tool's contract and its dated lines in ADR 0004 ---------------------------------------------------------------------------

RUN_CONTRACT = CLIENT / "run-tool.contract.md"
ADR_0004 = ROOT / "docs" / "adr" / "0004-panel-cli-contract.md"


def test_the_manifest_schema_of_the_run_tool_is_the_json_schema_of_its_contract():
    schema = json.loads(RUN_CONTRACT.read_text(encoding="utf-8").split("```json\n", 1)[1].split("\n```", 1)[0])
    assert manifest_tools()["hypotrail_run"]["inputSchema"] == schema


def dated_lines() -> list:
    section = ADR_0004.read_text(encoding="utf-8").split("## Dated lines\n", 1)[1]
    return [line for line in section.splitlines() if line.startswith("- ")]


def test_adr_0004_holds_one_dated_line_for_the_run_tool_and_its_list_quoting_the_ticket_and_adr_0006():
    found = [line for line in dated_lines() if "`hypotrail_run`" in line]
    assert len(found) == 1, found
    [line] = found
    assert re.match(r"- \d{4}-\d{2}-\d{2}: ", line), line
    assert "chadlis/hypotrail#285" in line and '"The chat prepares and relays."' in line and "the run tool's contract" in line
    for command in ("`run`", "`assess`", "`compare`", "`profile`", "`report`", "`decide`", "`deviation`", "`import`", "`llm_live`", "`public_check`"):
        assert command in line, command
    assert "the earlier line it narrows: the 2026-11-23 line" in line


def test_adr_0004_holds_one_dated_line_for_the_partition_of_attempts_quoting_d_175_and_overriding_none():
    found = [line for line in dated_lines() if "D-175" in line and "gains `partition`" in line]
    assert len(found) == 1, found
    [line] = found
    assert re.match(r"- \d{4}-\d{2}-\d{2}: ", line), line
    assert '"`status --json` gains `attempts[].partition`, read from the Observation set\'s `provenance.partition` (null when there is none)"' in line
    assert "the earlier line it overrides: none" in line


# --- the manual checklist ------------------------------------------------------------------------------------------------------------


def test_the_manual_checklist_names_each_check_by_hand_of_the_full_walk_and_the_anchored_link_form():
    checklist = (CLIENT / "MANUAL-TEST.md").read_text(encoding="utf-8")
    # The checks the specification asks of the checklist: "find-in-page inside folds, anchor links into folds, state after reload,
    # the watcher, the themes, the picker in Copilot".
    for heading in ("Find in page inside folds", "Anchor links into folds", "State after reload", "The watcher", "Themes (themes)",
                    "The picker in Copilot"):
        assert f"**{heading}.**" in checklist, heading
    assert f"`{read_json(CLIENT / 'contract.json')['link_forms'][2]}`" in checklist
    assert checklist.count("**Status: not run.**") == 1


def test_the_manual_checklist_says_where_to_pick_the_guide_and_how_to_check_the_picker_and_its_plain_text_fallback():
    checklist = (CLIENT / "MANUAL-TEST.md").read_text(encoding="utf-8")
    [setup] = [line for line in checklist.splitlines() if line.startswith("4. Copy `clients/vscode/hypotrail-guide.agent.md`")]
    # Where the agent file goes and where the agent is picked, in the words of VS Code's custom agent pages.
    for place in ("`.github/agents/`", "the Session Target control", "the **Agent** dropdown", '"Chat: Open Customizations"', "**Tools**",
                  "**Migrations**", "`askQuestions`"):
        assert place in setup, place
    [picker] = [line for line in checklist.splitlines() if line.startswith("16. **The picker in Copilot.**")]
    # The plain-text fallback is checked by taking the picker tool out of the copied agent file.
    assert 'With "vscode/askQuestions" removed from the copied agent file\'s `tools`' in picker
    # The mark as the guide writes it, and the record of a typed answer, not of a pick: item 17 keeps the picker's own record.
    guide = (CLIENT / "hypotrail-guide.agent.md").read_text(encoding="utf-8")
    assert 'followed by " (recommended)" only when its `recommended` is true' in guide
    assert 'the recommended one followed by " (recommended)"' in picker
    assert "type the label of the option word for word" in picker
    assert '"Recorded as: your decision, typed in the chat and relayed by the guide · not authenticated"' in picker
    assert "never \"picked in the chat\"" in picker
