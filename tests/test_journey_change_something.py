""""Change something" at the steps whose value the Workload declares: what each pause offers, and what an adoption records.

Spec v2, section 4.1: "Then the step's alternatives as a `choice` (OD-1, option A′) [...] At the prediction moment the person
restates it in their own words and that text is proposed back. Only the split has no alternative in the chat: the guide relays
`pause.change_note` (a new revision of the Workload; a person makes it). Nothing is recorded until the adoption."
"""

import json
import shutil
from pathlib import Path

import pytest
from _parity_late_walk import late_walk_study, read_pause
from _parity_late_walk import walk as late_walk
from _study_helpers import run_json
from test_journey_guide_restatement import _answer
from test_tabular_comparison import command
from test_tabular_diagnostics import assessed_study  # noqa: F401 (a fixture)
from test_tabular_error_metric_pause import _reach_error_metric
from test_tabular_feature_availability import _read
from test_tabular_init import inputs  # noqa: F401 (a fixture)
from test_tabular_prediction_time import _continue_from_data_card
from test_tabular_run import development_study, execute  # noqa: F401 (a fixture)
from test_tabular_split_pause import _reach_split

from hypotrail.core import decisions, write_journal

ADOPT = "Do you adopt this decision?"


# Step 2: the person's own moment, proposed back verbatim.


MOMENT = "when the dealer orders the car, before it is built"
# The person's change message, typed before the moment is proposed back: whitespace and quotes around it are dropped.
MESSAGE = f"  \u201c{MOMENT}\u201d \n"
CONFIRMED = "Yes, that is the moment."


def _at_prediction_time(tmp_path, inputs):
    folder = tmp_path / "study"
    _continue_from_data_card(folder, inputs)
    read = _read(folder)
    assert read["pause"]["id"] == "prediction_time" and read["pause"]["kind"] == "decision"
    return folder, read


def _moment(study, read, *, message=MESSAGE, restatement=MOMENT, words=(), request_id="synthetic-moment", pause_id=None):
    arguments = [
        "journey", "answer", "--study", study, "--pause", pause_id or read["pause"]["id"], "--option", "adopt",
        "--channel", "chat_relayed" if words else "chat_choice", "--read-sequence", read["write_sequence"],
        "--request-id", request_id,
    ]
    if message is not None:
        arguments += ["--moment-message", message]
    if restatement is not None:
        arguments += ["--restatement", restatement]
    for text in words:
        arguments += ["--words", text]
    code, reply, err = run_json(*arguments)
    assert code != 0 or err == "", err
    return code, reply


@pytest.mark.parametrize(("words", "channel"), (((), "chat_choice"), ((CONFIRMED,), "chat_relayed")))
def test_a_restated_moment_is_the_option_and_its_adoption_is_recorded_as_at_every_step(tmp_path, inputs, words, channel):
    folder, read = _at_prediction_time(tmp_path, inputs)
    code, reply = _moment(folder, read, words=words)
    assert code == 0, reply
    decision = reply["decision"]
    assert decision["question_id"] == "journey:prediction_time" and decision["option_id"] == "declared"
    # The option keeps the person's change message, whole, without the whitespace and quotes around it.
    assert decision["option"] == MOMENT
    assert decision["question"] == f"{MOMENT}\n\n{ADOPT}"
    # The adoption is its own act: a picked label, or the typed confirmation, never the earlier change message.
    assert decision["words"]["texts"] == list(words or ["I adopt this decision"]) and decision["words"]["channel"] == channel
    # It is the person's restatement, not the guide's.
    assert decision["source"] is None and decision["author"] == "human"
    assert MOMENT in reply["recorded"]
    code, again = _moment(folder, read, words=words)
    assert code == 0 and again["replayed"] and again["decision"] == decision


def test_a_restated_prediction_moment_changes_no_computation(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    declared = tmp_path / "declared"
    shutil.copytree(folder, declared)
    code, reply = _moment(folder, read)
    assert code == 0, reply
    code, reply = _answer(declared, read, request_id="synthetic-moment")
    assert code == 0, reply
    restated, default = _read(folder, "all"), _read(declared, "all")
    assert restated["pause"] == default["pause"] and restated["pause"]["id"] == "feature_availability"
    assert restated["steps"]["current"] == default["steps"]["current"]
    # Only the step's own line differs: it quotes the moment the person restated.
    for kept, adopted in zip(restated["steps"]["list"], default["steps"]["list"], strict=True):
        own = kept["step"] == "prediction_time"
        assert {**kept, "decision": None, **({"value_words": None} if own else {})} == {
            **adopted, "decision": None, **({"value_words": None} if own else {}),
        }
        assert (kept["decision"] or {}).get("option_id") == (adopted["decision"] or {}).get("option_id")


@pytest.mark.parametrize(("message", "restatement"), (
    (f"not {MOMENT}", MOMENT),  # a fragment the guide would extract from the message
    (f"I would say {MOMENT}.", MOMENT),
    (None, MOMENT),  # a restatement with no change message of the person's
    (MESSAGE, None),  # a change message proposed back by no restatement
))
def test_a_restated_moment_is_the_persons_whole_message_and_nothing_else(tmp_path, inputs, message, restatement):
    folder, read = _at_prediction_time(tmp_path, inputs)
    before = write_journal.entries(folder)
    code, refused = _moment(folder, read, message=message, restatement=restatement, request_id="synthetic-moment-refused")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    assert write_journal.entries(folder) == before


def test_a_restated_moment_is_refused_at_any_other_step(tmp_path):
    study, _ = _reach_split(tmp_path / "split")
    split = _read(study)
    assert split["pause"]["id"] == "split"
    before = write_journal.entries(study)
    code, refused = _moment(study, split, request_id="synthetic-split-moment")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    assert write_journal.entries(study) == before


def test_the_path_quotes_a_restated_moment_and_the_declared_one_otherwise(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    declared = tmp_path / "declared"
    shutil.copytree(folder, declared)
    code, reply = _moment(folder, read)
    assert code == 0, reply
    code, reply = _answer(declared, read, request_id="synthetic-moment")
    assert code == 0, reply

    def step_two(study):
        row = _read(study, "path")["steps"]["list"][1]
        assert row["step"] == "prediction_time"
        return row["value_words"] if isinstance(row["value_words"], str) else "".join(
            segment["text"] for segment in row["value_words"]
        )

    assert MOMENT in step_two(folder)
    assert "When technical characteristics are fixed, before measuring fuel efficiency" in step_two(declared)
    assert "When technical characteristics are fixed" not in step_two(folder)


# Step 4: the split has no alternative in the chat.


def test_change_something_at_the_split_relays_that_a_new_revision_of_the_workload_is_needed(tmp_path):
    study, _ = _reach_split(tmp_path)
    pause = _read(study)["pause"]
    assert pause["id"] == "split" and pause["kind"] == "decision"
    assert pause["choice_options"] == []
    assert pause["change_note"] == [
        {"text": "A changed split needs a new revision of the Workload; a person makes it."},
    ]


# Step 5: the declared closed set of error measures.


def test_change_something_at_the_error_measure_offers_the_declared_rmse_and_records_it(tmp_path, monkeypatch):
    study, spec = _reach_error_metric(tmp_path, monkeypatch)
    read = _read(study)
    pause = read["pause"]
    assert pause["id"] == "error_metric" and pause["value"]["id"] == "mae"
    assert pause["choice_options"] == [{"id": "rmse", "label": "The root mean squared error (RMSE)", "value": "rmse"}]
    picked = _read(study, "pause", "--step", "error_metric", "--value", "rmse")["pause"]
    assert "restatement_by" not in picked and "(RMSE)" in picked["question"]
    code, reply = _answer(study, read, value="rmse", request_id="synthetic-rmse")
    assert code == 0, reply
    decision = reply["decision"]
    assert decision["option_id"] == "rmse" and decision["question"] == picked["question"]
    assert decision["source"] is None and decision["words"]["channel"] == "chat_choice"
    assert _read(study)["steps"]["current"] == {"step": "success_criterion", "n": 6}


# Step 11: any declared set of at most three variants, composed by the person.


KINDS = [
    "ridge_nested_cv", "ridge_stronger", "ridge_weaker", "drop_group:Engine", "drop_group:Body and performance",
    "drop_group:Model", "ebm", "hgb",
]
LABELS = [
    "penalty chosen by nested cross-validation", "stronger regularisation", "weaker regularisation",
    'without the group "Engine"', 'without the group "Body and performance"', 'without the group "Model"',
    "an Explainable Boosting Machine", "histogram gradient boosting",
]
DRAFT = 'variants:["ridge_nested_cv","ebm"]'
COMPOSED = 'variants:["ridge_stronger","hgb"]'
SENTENCE = "You compare a more regularised ridge and histogram gradient boosting with the linear model."


def _variants(study, *selected):
    return command("journey", "--study", study, "--part", "pause", "--step", "model_variant", *selected)


def _at_variants(study, monkeypatch):
    from hypotrail.ml.tabular import journey

    current = _variants(study)
    native = journey.read

    def read(*args, **kwargs):
        return current if kwargs.get("step", "current") == "current" else native(*args, **kwargs)

    monkeypatch.setattr(journey, "read", read)
    return current


def test_change_something_at_the_variants_offers_every_declared_kind_for_a_set_of_at_most_three(assessed_study):  # noqa: F811
    study, *_ = assessed_study
    pause = _variants(study)["pause"]
    assert pause["kind"] == "decision" and pause["value"]["id"] == DRAFT
    assert pause["choice_options"] == [
        {"id": kind, "label": label, "value": kind} for kind, label in zip(KINDS, LABELS, strict=True)
    ]
    assert pause["choice_max"] == 3
    # The draft keeps its fixed text; another set is restated by the guide.
    assert _variants(study, "--value", DRAFT)["pause"]["question"] == pause["question"]
    composed = _variants(study, "--value", COMPOSED)["pause"]
    assert composed["restatement_by"] == "guide" and composed["value"] == {"id": COMPOSED, "words": []}
    assert composed["question"] == ADOPT and composed["cited_ids"] == pause["cited_ids"]


def test_a_composed_variant_set_is_recorded_with_the_guides_restatement_and_applied(assessed_study, monkeypatch):  # noqa: F811
    from hypotrail.ml.tabular.variants import applied_variants

    study, *_ = assessed_study
    current = _at_variants(study, monkeypatch)
    code, refused = _answer(study, current, value=COMPOSED, request_id="synthetic-composed-without")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_REQUIRED"
    code, reply = _answer(study, current, value=COMPOSED, restatement=SENTENCE, words=("Yes",), request_id="synthetic-composed")
    assert code == 0, reply
    decision = reply["decision"]
    assert decision["option_id"] == COMPOSED and decision["question"] == f"{SENTENCE}\n\n{ADOPT}"
    assert decision["source"] == decisions.GUIDE_RESTATEMENT_SOURCE
    history = decisions.history(study, question_id="journey:model_variant")
    assert applied_variants(_workload(study), history) == ("ridge_stronger", "hgb")


def _workload(study):
    from hypotrail.core import artifacts, canonical
    from hypotrail.core import study as layout

    spec = layout.read_spec(study)
    return canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))


@pytest.mark.parametrize("selection", (
    'variants:["ridge_nested_cv","ridge_stronger","ridge_weaker","hgb"]',  # more than three
    'variants:["random_forest"]',  # not declared
    'variants:["hgb","ridge_stronger"]',  # not in the declared order
    'variants:["hgb","hgb"]',  # twice
    'variants:[]',  # empty
    "hgb",  # not a set
))
def test_a_variant_set_outside_the_declared_closed_set_is_refused(assessed_study, monkeypatch, selection):  # noqa: F811
    study, *_ = assessed_study
    code, refused, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "model_variant", "--value", selection)
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS", refused
    current = _at_variants(study, monkeypatch)
    before = write_journal.entries(study)
    code, refused = _answer(study, current, value=selection, restatement=SENTENCE, request_id="synthetic-outside")
    assert code != 0 and refused["error"]["code"] in ("INVALID_ARGUMENTS", "OPTION_NOT_OFFERED"), refused
    assert write_journal.entries(study) == before


def test_a_variant_set_over_the_slots_left_in_this_revision_is_refused(assessed_study):  # noqa: F811
    study, *_ = assessed_study
    code, result, error = execute(study, "ridge_weaker", sequence=command("status", "--study", study)["write_sequence"])
    assert code == 0, (result, error)
    pause = _variants(study)["pause"]
    assert pause["value"]["id"] == DRAFT
    # One slot is used: two new kinds fit, and the one already run costs none.
    assert _variants(study, "--value", 'variants:["ridge_stronger","ridge_weaker","hgb"]')["pause"]["kind"] == "decision"
    code, refused, _ = run_json(
        "journey", "--study", study, "--part", "pause", "--step", "model_variant",
        "--value", 'variants:["ridge_nested_cv","ridge_stronger","hgb"]',
    )
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS", refused
    assert "limit" in refused["error"]["message"]


# Step 8: the drafted preparation or the default, without transformation.


class _Stop(Exception):
    pass


@pytest.fixture(scope="module")
def preparation_study(tmp_path_factory):
    """A synthetic Study walked to the Preparation pause (state 8 of the twin)."""
    with pytest.MonkeyPatch.context() as patch:
        root = tmp_path_factory.mktemp("change-preparation")
        study = late_walk_study(root, patch)

        def stop(state, read):
            if state == "08-preprocessing-pause":
                raise _Stop

        with pytest.raises(_Stop):
            for _ in late_walk(study, stop):
                pass
        yield study, root


DEFAULT_SENTENCE = "You keep only the fixed preparation, with no transformation added, to compare."


def test_change_something_at_the_preparation_offers_the_default_restated_by_the_guide(preparation_study, tmp_path):
    origin, _ = preparation_study
    study = tmp_path / "study"
    shutil.copytree(origin, study)
    read = read_pause(study)
    pause = read["pause"]
    assert pause["id"] == "preprocessing" and pause["value"]["id"] == "draft"
    assert pause["choice_options"] == [{"id": "default", "label": "Without transformation", "value": "default"}]
    picked = read_pause(study, "--step", "preprocessing", "--value", "default")["pause"]
    assert picked["restatement_by"] == "guide" and picked["value"] == {"id": "default", "words": []}
    assert picked["question"] == ADOPT and picked["cited_ids"] == pause["cited_ids"]
    code, refused = _answer(study, read, value="default", request_id="synthetic-default-without")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_REQUIRED", refused
    code, reply = _answer(study, read, value="default", restatement=DEFAULT_SENTENCE, request_id="synthetic-default")
    assert code == 0, reply
    decision = reply["decision"]
    assert decision["option_id"] == "default" and decision["question"] == f"{DEFAULT_SENTENCE}\n\n{ADOPT}"
    assert decision["source"] == decisions.GUIDE_RESTATEMENT_SOURCE
    # The adopted default applies: the journey moves on to the Exploration's work.
    after = read_pause(study)
    assert after["steps"]["current"]["step"] == "train_eda", after["steps"]["current"]
    path = _read(study, "path")["steps"]["list"]
    preparation = next(row for row in path if row["step"] == "preprocessing")
    assert preparation["state"] == "done" and preparation["decision"]["option_id"] == "default"


# Steps 12 to 14 after each alternative: every walk reaches the end, through the final test and the conclusion.


SENTENCE_BY_GUIDE = "You adopt the value picked, as the guide restates it here."


def _respond(study, read, value=None, *, request_id):
    """Adopt the pause of `read`, with a picked `value`, giving the guide's restatement where the read asks for one."""
    pause = read["pause"]
    picked = read_pause(study, "--step", pause["id"], "--value", value)["pause"] if value is not None else pause
    arguments = [
        "journey", "answer", "--study", study, "--pause", pause["id"], "--option", "adopt", "--channel", "chat_choice",
        "--read-sequence", read["write_sequence"], "--request-id", request_id,
        *(("--value", value) if value is not None else ()),
        *(("--restatement", SENTENCE_BY_GUIDE) if picked.get("restatement_by") == "guide" else ()),
    ]
    code, reply, err = run_json(*arguments)
    assert code == 0 and err == "", (pause["id"], reply)


def _drive(study, picks):
    """Answer every pause with `picks[step]`, the default otherwise, and run the work between pauses, up to the end.

    Returns the work texts the read announced before each piece of work, by step.
    """
    from _parity_late_walk import advance

    announced = {}
    for number in range(100):
        read = read_pause(study)
        pause = read["pause"]
        request_id = f"synthetic-drive-{number}"
        if pause is None:
            current = read["steps"]["current"]
            announced.setdefault(current["step"], "".join(segment["text"] for segment in current["work"]["text"]))
            code, reply = advance(study, read["write_sequence"], request_id)
            assert code == 0, (current["step"], reply)
        elif pause["kind"] == "complete":
            return announced
        elif pause["kind"] == "action":
            code, reply, err = run_json(
                "journey", "answer", "--study", study, "--pause", pause["id"], "--option", "continue",
                "--channel", "chat_choice", "--read-sequence", read["write_sequence"], "--request-id", request_id,
            )
            assert code == 0 and err == "", reply
        elif pause["kind"] == "choice":
            offered = [choice["id"] for choice in pause["choice_options"]]
            value = picks.get(pause["id"])
            if value is None:
                value = next((choice["id"] for choice in pause["choice_options"] if choice.get("recommended")), offered[0])
            assert value in offered, (pause["id"], value, offered)
            _respond(study, read, value, request_id=request_id)
        else:
            assert pause["kind"] == "decision", (pause["id"], pause["kind"])
            _respond(study, read, picks.get(pause["id"]), request_id=request_id)
    pytest.fail("The walk did not reach the end")


def _words(value):
    return value if isinstance(value, str) else "".join(segment["text"] for segment in value)


def _ended(study):
    path = _read(study, "path")
    assert path["steps"]["current"] is None
    return path, {row["step"]: row for row in path["steps"]["list"]}


THREE = 'variants:["ridge_stronger","drop_group:Engine","hgb"]'


def test_a_walk_with_three_composed_variants_reaches_the_end(preparation_study, tmp_path):
    origin, _ = preparation_study
    study = tmp_path / "study"
    shutil.copytree(origin, study)
    announced = _drive(study, {"model_variant": THREE, "model_choice": "hgb", "conclusion": "adopt_model"})
    # The third variant's fit is announced in the old engine's words, as the first two are.
    assert "Next: the third variant model, run without asking you." in announced["model_variant"]
    path, rows = _ended(study)
    assert rows["model_variant"]["decision"]["option_id"] == THREE
    assert rows["model_choice"]["decision"]["option_id"] == "hgb"
    assert rows["final_test"]["state"] == "done" and rows["conclusion"]["decision"]["option_id"] == "adopt_model"
    assert [row["configuration"] for row in path["claims"]["configurations"]] == [
        "linear", "ridge_stronger", "drop_group:Engine", "hgb", "mean_baseline",
    ]


def test_a_walk_with_the_default_preparation_reaches_the_end(preparation_study, tmp_path):
    origin, _ = preparation_study
    study = tmp_path / "study"
    shutil.copytree(origin, study)
    _drive(study, {"preprocessing": "default", "conclusion": "adopt_model"})
    _, rows = _ended(study)
    assert rows["preprocessing"]["decision"]["option_id"] == "default"
    # The path says what was adopted, in the old engine's words for the default, not the draft's log transform.
    assert _words(rows["preprocessing"]["value_words"]) == "Default preparation: nothing added, grouped, capped, or transformed."
    assert rows["final_test"]["state"] == "done" and rows["conclusion"]["state"] == "done"


@pytest.fixture
def fresh_study(tmp_path, monkeypatch):
    return late_walk_study(tmp_path, monkeypatch)


def test_a_walk_with_the_rmse_reaches_the_end_and_reads_the_rmse(fresh_study):
    _drive(fresh_study, {"error_metric": "rmse", "conclusion": "adopt_model"})
    path, rows = _ended(fresh_study)
    assert rows["error_metric"]["decision"]["option_id"] == "rmse"
    assert rows["success_criterion"]["decision"]["option_id"].startswith("rmse_reduction:")
    claims = path["claims"]
    assert claims["metric"] == "rmse"
    # No line of the path names the mean absolute error once the RMSE is adopted.
    assert not [_words(row["value_words"]) for row in path["steps"]["list"] if "absolute" in _words(row["value_words"] or "")]
    chosen = next(row for row in claims["configurations"] if row["chosen"])
    assert chosen["final"]["path"].endswith(".rmse") and claims["difference"]["final"]["path"].endswith(".rmse.point")
    assert claims["criterion"]["final"]["bound"]["path"].endswith(".rmse")



TRIM_CASES = json.loads((Path(__file__).resolve().parents[1] / "clients/vscode/test/moment-trim-cases.json").read_bytes())["cases"]


@pytest.mark.parametrize("case", TRIM_CASES, ids=[case["message"] for case in TRIM_CASES])
def test_a_moment_drops_only_the_spaces_and_one_matched_pair_of_quotes_around_the_message(case):
    from hypotrail.cli import _restated_moment

    assert _restated_moment(case["message"]) == case["moment"]


def test_a_moment_with_quotes_inside_is_kept_whole_and_a_part_of_it_is_refused(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    message = '"after delivery" or "before delivery"'
    code, refused = _moment(folder, read, message=message, restatement='after delivery" or "before delivery',
                            request_id="synthetic-moment-part")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    code, reply = _moment(folder, read, message=message, restatement=message, request_id="synthetic-moment-whole")
    assert code == 0, reply
    assert reply["decision"]["option"] == message


@pytest.mark.parametrize("typed", (MESSAGE, MOMENT, f" {MOMENT}\t"))
def test_a_typed_adoption_that_repeats_the_moment_message_is_refused(tmp_path, inputs, typed):
    folder, read = _at_prediction_time(tmp_path, inputs)
    before = write_journal.entries(folder)
    code, refused = _moment(folder, read, words=(typed,), request_id="synthetic-moment-repeated")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    assert "not their moment message again" in refused["error"]["message"]
    assert write_journal.entries(folder) == before
