"""T19d: "To handle", "Since your last visit" and the ledger line of the journey read, each derived from the Study's records.

The contract is written in `docs/contracts/journey-todo.md`. The approved twin (`tests/fixtures/parity/reference-en/`) has nothing to
handle at any of its states, a "Since your last visit" fold at every screen, and the ledger line at the foot of the path. The three
states the twin does not have are made here through the CLI, on the shared synthetic walk: a writer killed in the middle of an
Attempt, a write read with `--since`, and a reopening (a development Assessment scored again after the model choice).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hypotrail.core import decisions

from _journey_states import KILL, KILL_AT, KILLED_EXIT
from _parity_late_walk import KEPT, KEPT_STATES, late_walk_study, walk
from _study_helpers import ROOT, run_cli, run_json
from test_tabular_init import inputs  # noqa: F401 (a fixture)

TWIN = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
TEXTS = json.loads((ROOT / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "texts.json").read_bytes())["data"]
GUIDE = TEXTS["python"]["audience"]["guide_status"]
DIGEST = TEXTS["yaml"]["digest"]
# The one ledger count the walk cannot reproduce: the step-1 sample of eight rows, a look at the target, is the data card's
# `explore --analysis=data_card`, which the walk's step 1 does not run (its pause lists no command). Every other count equals the twin's.
SAMPLE_GAP = 1


def _journey(study, *more):
    code, read, err = run_json("journey", "--study", study, *more)
    assert code == 0 and err == "", read
    return read


def _panel_probe(read, expected, *, before=None):
    client = ROOT / "clients" / "vscode"
    hook = client / "out" / "test" / "vscode-stub-hook.js"
    harness = client / "out" / "test" / "journey-todo-e2e.js"
    node = shutil.which("node")
    assert node and hook.is_file() and harness.is_file(), "Compile the VS Code client before running the panel test."
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "HYPOTRAIL_CHROME") if key in os.environ}
    result = subprocess.run(
        [node, "--require", str(hook), str(harness)], cwd=client, env=env,
        input=json.dumps({"read": read, "before": before, "expected": expected}),
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    """One walk to the end; a copy of the Study before the Models are run and one at the end; `--since` reads at two states."""
    root = tmp_path_factory.mktemp("todo-walk")
    with pytest.MonkeyPatch.context() as patch:
        study = late_walk_study(root, patch)
        copies, since, sequences = {}, {}, {}

        def observe(state, read):
            sequences[state] = read["write_sequence"]
            if state == "11-models-run":
                copies["models"] = root / "models"
                shutil.copytree(study, copies["models"])
            if state in ("03-feature_availability-pause", "10-train_eda-read"):
                previous = list(sequences)[-2]
                since[state] = _journey(study, "--part", "path", "--since", str(sequences[previous]))

        for _ in walk(study, observe):
            pass
        copies["done"] = root / "done"
        shutil.copytree(study, copies["done"])
        yield copies, since, sequences


# --- the kept states, against the twin -------------------------------------------------------------------------------------------


def _kept(state):
    return json.loads((KEPT / f"{state}.journey.out").read_text(encoding="utf-8"))


def _twin_ledger(state):
    return json.loads((TWIN / f"{state}.json").read_bytes())["digest"]["ledger"]


@pytest.mark.parametrize("state", KEPT_STATES)
def test_each_kept_state_has_the_twins_ledger_line_but_for_the_sample_the_walk_does_not_draw(state):
    lines = {line["id"]: {key: value for key, value in line.items() if key != "id"} for line in _kept(state)["ledger"]["lines"]}
    twin = _twin_ledger(state)
    assert lines["final_test"] == twin["final_test"]
    assert lines["configurations"] == twin["configurations"]
    looks = twin["target_looks"]
    assert lines["target_looks"] == {"eda": looks["eda"], "sample": looks["sample"] - SAMPLE_GAP, "total": looks["total"] - SAMPLE_GAP}
    assert list(lines) == ["final_test", "target_looks", "configurations"]


@pytest.mark.parametrize("state", KEPT_STATES)
def test_nothing_is_to_handle_at_any_kept_state_as_in_the_twin(state):
    assert _kept(state)["todo"] == []
    twin = json.loads((TWIN / f"{state}.json").read_bytes())["digest"]
    assert twin["executions"] == {"interrupted": [], "late": [], "suspected_interrupted": []} or not any(twin["executions"].values())


def test_no_screen_of_the_twin_draws_to_handle():
    for path in sorted(TWIN.glob("*.dom.json")):
        for view in json.loads(path.read_bytes()).values():
            assert not any(record["values"].get("data-block") == "todo" for record in view), path.name


# --- after a write: "Since your last visit" ---------------------------------------------------------------------------------------


def _twin_items(state):
    return json.loads((TWIN / f"{state}.json").read_bytes())["digest"]["digest"]["items"]


def test_after_a_write_since_lists_each_change_in_the_old_engines_sentence(walked):
    _, since, sequences = walked
    read = since["03-feature_availability-pause"]
    assert read["since"] == [{
        "write_sequence": sequences["03-feature_availability-pause"], "request_id": "synthetic-parity-walk-2", "kind": "confirmed", "step": "prediction_time",
        "activity": None, "column": None, "from_panel": False, "text": "You confirmed the prediction moment.",
        "engine_text": "The prediction moment was confirmed in the junior's words (channel chat_choice).",
    }]
    # The twin's digest says the same of the same Decision, to the person.
    twin = next(item for item in _twin_items("03-feature_availability-pause") if item["kind"] == "confirmed")
    assert twin["junior_text"] == read["since"][0]["text"]
    _panel_probe(read, {"kind": "since", "text": twin["junior_text"]}, before=_kept("02-prediction_time-pause"))


def test_after_the_exploration_since_names_each_analysis_as_the_old_digest_did(walked):
    _, since, sequences = walked
    items = since["10-train_eda-read"]["since"]
    assert [item["write_sequence"] for item in items] == list(range(sequences["09-train_eda-run"] + 2, sequences["10-train_eda-read"] + 1, 2))
    assert {item["kind"] for item in items} == {"result_added"}
    texts = [item["text"] for item in items]
    # The analysis and column are read from each record's bounded metadata, never from its values.
    assert "The target summary was computed." in texts and "The special-value check was computed." in texts
    assert "The target mean by group of horsepower was computed." in texts
    assert "The distribution of weight was computed." in texts
    twin = {item["text"] for item in _twin_items("10-train_eda-read") if item["kind"] == "result_added"}
    assert {"The target summary was computed.", "The special-value check was computed."} <= twin
    assert "The split was computed." in {item["text"] for item in _twin_items("08-preprocessing-pause")}


def test_an_analysis_computed_again_is_replaced_as_in_the_old_digest(walked, tmp_path):
    copies, _, _ = walked
    study = tmp_path / "again"
    shutil.copytree(copies["done"], study)
    sequence = _journey(study, "--part", "pause")["write_sequence"]
    code, payload, err = run_json(
        "explore", "--study", study, "--analysis", "target_summary", "--request-id", "target-summary-again",
        "--read-sequence", str(sequence),
    )
    assert code == 0 and err == "", payload
    change, = _journey(study, "--part", "path", "--since", str(sequence))["since"]
    assert (change["kind"], change["activity"], change["text"]) == (
        "result_replaced", "eda.target_summary", "The target summary was replaced.",
    )


def test_the_final_tests_attempts_are_the_final_tests_in_since_and_in_the_ledger(walked):
    from hypotrail.core import study as layout, write_journal
    from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
    from hypotrail.ml.tabular import handle

    copies, _, sequences = walked
    study = copies["done"]
    items = _journey(study, "--part", "path", "--since", str(sequences["16-final_test-pause"]))["since"]
    fits = [item for item in items if item["activity"] == "final_test.evaluation"]
    # Two fits on the final test, scored and compared: first computed, not "computed again" after the development fits.
    assert len(fits) == 5 and {item["kind"] for item in fits} == {"result_added"}
    assert {item["text"] for item in fits} == {"The final test evaluation was computed."}
    partitions = {}
    for attempt_id in layout.attempt_ids(study):
        manifest = layout.read_manifest(study, attempt_id)
        partitions[manifest["request_id"]] = handle._partition(study, manifest)
    assert {request for request, partition in partitions.items() if partition == PUBLIC_CHECK} == {
        "synthetic-parity-walk-17-work-1", "synthetic-parity-walk-17-work-3",
    }
    assert {partition for request, partition in partitions.items() if not request.startswith("synthetic-parity-walk-17")} == {DEV}
    journal = write_journal.entries(study)
    assert handle._openings(study, journal) == 1
    opening = max(row["write_sequence"] for row in decisions.history(study, question_id="journey:final_test"))
    assert handle._openings(study, journal[:opening]) == 0  # before its fits, the Decision alone is no opening
    lines = {line["id"]: line for line in _journey(study, "--part", "path")["ledger"]["lines"]}
    assert lines["final_test"] == {"id": "final_test", "openings": 1, "max": 1}
    assert lines["configurations"] == {"id": "configurations", "tried": 3, "reference": True}


def test_a_final_test_fit_does_not_clear_an_interrupted_development_fit(walked, monkeypatch):
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import handle

    copies, _, _ = walked
    study = copies["done"]
    manifests = {attempt_id: layout.read_manifest(study, attempt_id) for attempt_id in layout.attempt_ids(study)}
    linear = next(attempt_id for attempt_id, manifest in manifests.items() if manifest["request_id"] == "synthetic-parity-walk-11-3")
    read = layout.read_manifest
    monkeypatch.setattr(layout, "read_manifest", lambda folder, attempt_id: (
        {**read(folder, attempt_id), "technical_status": "interrupted"} if attempt_id == linear else read(folder, attempt_id)
    ))
    # The linear model was fitted on the final test later, with the same Configuration: that is not the development fit again.
    stopped, = handle._stopped_attempts(study, TEXTS["python"])
    assert (stopped["execution_id"], stopped["activity"], stopped["step"], stopped["state"]) == (
        linear, "fit.linear", "models", "interrupted",
    )


def test_since_is_empty_without_since_and_for_the_chats_read(walked):
    copies, _, _ = walked
    assert _journey(copies["done"], "--part", "all")["since"] == []
    assert _journey(copies["done"], "--part", "pause", "--since", "0")["since"] == []


# --- after a kill mid-run: an interrupted Attempt to handle ---------------------------------------------------------------------------


def test_an_attempt_killed_mid_way_is_to_handle_until_its_configuration_is_fitted_again(walked, tmp_path):
    copies, _, _ = walked
    study = tmp_path / "killed"
    shutil.copytree(copies["models"], study)
    read = _journey(study, "--part", "pause")
    # `journey advance` starts each planned command as a child `hypotrail` process: the first one, `run ml` of the reference,
    # is started the same way here, and its process dies once its running manifest is published.
    planned = read["steps"]["current"]["work"]["commands"][0]
    assert (planned["command"], planned["arguments"][:2]) == ("run", ["ml", "--config=mean_baseline"])
    args = [
        "run", *planned["arguments"], f"--study={study}", "--request-id=killed-models-1",
        f"--read-sequence={read['write_sequence']}", "--json",
    ]
    result = subprocess.run([sys.executable, "-B", "-c", KILL, str(KILL_AT), *args], capture_output=True, text=True)
    assert result.returncode == KILLED_EXIT, result.stderr

    (study / "writer.lock").unlink()  # a Study whose lock file is gone: the probe creates nothing
    read = _journey(study, "--part", "pause")  # the chat's read lists it too: the guide's rule 10 stops on it
    assert not (study / "writer.lock").exists()
    attempt = next(each for each in run_json("status", "--study", study)[1]["attempts"] if each["technical_status"] == "running")
    assert read["todo"] == [{
        "kind": "execution", "anchor": "todo:execution",
        "runs": [{
            "execution_id": attempt["attempt_id"], "activity": "fit.baseline", "step": "models", "state": "suspected",
            "recoverable": True,
            "text": GUIDE["outcome_unknown"].format(activity="the baseline model"),
        }],
    }]

    _panel_probe(read, {"kind": "execution", "text": "A run of the baseline model stopped before it finished, and its outcome is unknown. It is not in progress and does not restart by itself; you will be asked before it is recorded as interrupted."})

    before = read["write_sequence"]
    code, _, err = run_json("recover", "--study", study, "--attempt", attempt["attempt_id"], "--read-sequence", str(before))
    assert code == 0 and err == ""
    after = _journey(study, "--part", "path", "--since", str(before))
    # Recorded as interrupted, the Attempt stays to handle until its Configuration is fitted again, as the old engine kept it
    # until a new reservation.
    stopped, = after["todo"][0]["runs"]
    assert (stopped["execution_id"], stopped["state"], stopped["recoverable"]) == (attempt["attempt_id"], "interrupted", False)
    assert stopped["text"] == GUIDE["acknowledge_interruption"].format(
        interruption=GUIDE["named_interruption"].format(activity="the baseline model"))
    assert [(item["kind"], item["text"], item["engine_text"]) for item in after["since"]] == [(
        "run_interrupted", DIGEST["templates"]["run_interrupted"].format(Activity="The mean baseline"),
        "The mean baseline stopped before it finished: its outcome is unknown.",
    )]
    assert after["since"][0]["text"] == "The mean baseline stopped before it finished: its outcome is unknown."

    rerun = _journey(study, "--part", "pause")
    assert len(json.dumps(rerun, ensure_ascii=False, separators=(",", ":")).encode()) <= 6000
    code, reply, err = run_json(
        "journey", "advance", "--study", study, "--read-sequence", str(rerun["write_sequence"]), "--request-id", "rerun-models",
    )
    assert code == 0 and err == "", reply
    assert _journey(study, "--part", "pause")["todo"] == []


# --- after a reopening: a decision that came back -----------------------------------------------------------------------------------


def test_a_decision_that_came_back_is_to_handle_with_the_old_reconfirmation_sentence(walked, tmp_path):
    copies, _, _ = walked
    study = tmp_path / "reopened"
    shutil.copytree(copies["done"], study)
    before = _journey(study, "--part", "pause")
    assert before["todo"] == []
    status = run_json("status", "--study", study)[1]
    choice = next(row for row in status["decisions"] if row["question_id"] == "journey:model_choice" and row["applies"])
    compared = next(row for row in status["comparisons"] if row["comparison_id"] in choice["cited_ids"])
    rescored = next(row for row in status["assessments"] if row["assessment_id"] == decisions.sides(compared)[1][1])
    code, _, err = run_json(
        "assess", "--study", study, "--observations", rescored["observation_set_id"], "--scorer", rescored["scorer"]["id"],
        "--references", "tabular_dev", "--read-sequence", str(before["write_sequence"]),
    )
    assert code == 0 and err == ""

    read = _journey(study, "--part", "path", "--since", str(before["write_sequence"]))
    # The Variants' Decision cites the rescored Assessment and the model choice's a Comparison of it: neither applies now. The
    # step view does not flag the Variants (it reads the step as current, without a Decision): the Decision history does.
    rows = {row["step"]: row for row in read["steps"]["list"]}
    assert rows["model_variant"]["reopened"] is False and rows["model_variant"]["decision"] is None
    item, = read["todo"]
    assert (item["kind"], item["anchor"]) == ("reopened", "todo:reopened")
    assert [(entry["step"], entry["text"]) for entry in item["decisions"]] == [
        ("model_variant", GUIDE["reconfirm"].format(decision="the variant to compare")),
        ("model_choice", GUIDE["reconfirm"].format(decision="the model choice")),
    ]
    assert item["decisions"][1]["text"] == (
        "Your answer on the model choice must be confirmed again: something it depends on changed after you confirmed it."
    )
    _panel_probe(read, {"kind": "reopened", "text": [
        "Your answer on the variant to compare must be confirmed again: something it depends on changed after you confirmed it.",
        "Your answer on the model choice must be confirmed again: something it depends on changed after you confirmed it.",
    ]})
    change, = read["since"]
    assert (change["kind"], change["activity"]) == ("result_replaced", "evaluate.regression")
    assert change["text"] == "The model evaluation was replaced. " + DIGEST["effects"]["reconfirm_many"].format(
        Decisions="The variant to compare and the model choice",
        cause=DIGEST["causes"]["result_replaced"].format(activity="the model evaluation"),
    )
    # The chat's read carries the same item, within its bound: a decision that came back stops the chat as the old engine's
    # reconfirmation did.
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    assert json.loads(raw)["todo"] == read["todo"]


def test_the_contract_is_documented_with_every_kind_and_key():
    page = (ROOT / "docs" / "contracts" / "journey-todo.md").read_text(encoding="utf-8")
    for word in ("`execution`", "`reopened`", "`deliverables`", "`write_sequence`", "`from_panel`", "`engine_text`",
                 "`final_test`", "`target_looks`", "`configurations`", "`suspected`", "`recoverable`"):
        assert word in page, word


# --- the edges of "Since your last visit" ---------------------------------------------------------------------------------------


@pytest.fixture
def fresh(tmp_path, inputs):
    from test_tabular_init import initialize

    folder = tmp_path / "study"
    initialize(inputs, folder)
    return folder


def test_since_keeps_the_fifty_newest_changes_as_the_old_digest(fresh):
    from hypotrail.core import write_journal
    from hypotrail.ml.tabular import handle

    for number in range(60):
        with write_journal.writing(fresh, "report", f"synthetic-report-{number}") as writing:
            writing.begin()
    items = _journey(fresh, "--part", "path", "--since", "0")["since"]
    assert len(items) == handle.MAX_SINCE == 50
    assert [item["request_id"] for item in items] == [f"synthetic-report-{number}" for number in range(10, 60)]
    assert items[-1]["write_sequence"] == 122


def test_a_failed_and_a_refused_write_read_as_the_old_digest_says(fresh):
    from hypotrail.core import write_journal
    from hypotrail.core.errors import HypotrailError, InvalidInputError

    with pytest.raises(HypotrailError), write_journal.writing(fresh, "explore", "failed-write", has_attempt=True) as writing:
        writing.begin()
        writing.wrote("exploration", "exploration-" + "1" * 64)
        raise HypotrailError("INFRASTRUCTURE_FAILURE", "synthetic", stage="infrastructure")
    with pytest.raises(InvalidInputError), write_journal.writing(fresh, "decide", "refused-write") as writing:
        writing.begin()
        raise InvalidInputError("ARGUMENTS_NOT_VALID", "synthetic", stage="config")
    failed, refused = _journey(fresh, "--part", "path", "--since", "2")["since"]
    assert (failed["kind"], failed["text"]) == ("run_failed", DIGEST["templates"]["run_failed"].format(Activity="An analysis"))
    assert failed["text"] == "An analysis failed: no result was recorded."
    assert (refused["kind"], refused["text"], refused["engine_text"]) == (
        "other", DIGEST["junior_templates"]["other"], DIGEST["templates"]["other"].format(action="decide"),
    )
