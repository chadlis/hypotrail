""""Change something" at the steps whose value the Workload declares: what each pause offers, and what an adoption records.

Spec v2, section 4.1: "Then the step's alternatives as a `choice` (OD-1, option A′) [...] At the prediction moment the person
restates it in their own words and that text is proposed back. Only the split has no alternative in the chat: the guide relays
`pause.change_note` (a new revision of the Workload; a person makes it). Nothing is recorded until the adoption."
"""

import shutil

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
TYPED = f"I would say {MOMENT}."


def _at_prediction_time(tmp_path, inputs):
    folder = tmp_path / "study"
    _continue_from_data_card(folder, inputs)
    read = _read(folder)
    assert read["pause"]["id"] == "prediction_time" and read["pause"]["kind"] == "decision"
    return folder, read


def test_a_restated_prediction_moment_is_recorded_as_the_persons_words_and_option(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    code, reply = _answer(folder, read, restatement=MOMENT, words=(TYPED,), request_id="synthetic-moment")
    assert code == 0, reply
    decision = reply["decision"]
    assert decision["question_id"] == "journey:prediction_time" and decision["option_id"] == "declared"
    assert decision["option"] == MOMENT
    assert decision["question"] == f"{MOMENT}\n\n{ADOPT}"
    assert decision["words"]["texts"] == [TYPED] and decision["words"]["channel"] == "chat_relayed"
    # It is the person's restatement, not the guide's.
    assert decision["source"] is None and decision["author"] == "human"
    assert MOMENT in reply["recorded"] and "typed in the chat" in reply["recorded"]
    code, again = _answer(folder, read, restatement=MOMENT, words=(TYPED,), request_id="synthetic-moment")
    assert code == 0 and again["replayed"] and again["decision"] == decision


def test_a_restated_prediction_moment_changes_no_computation(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    declared = tmp_path / "declared"
    shutil.copytree(folder, declared)
    code, reply = _answer(folder, read, restatement=MOMENT, words=(TYPED,), request_id="synthetic-moment")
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


def test_a_restated_moment_needs_the_persons_typed_words_and_is_refused_at_any_other_step(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    before = write_journal.entries(folder)
    for words in ((), ("Yes, that one.",)):
        code, refused = _answer(folder, read, restatement=MOMENT, words=words, request_id="synthetic-moment-refused")
        assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    assert write_journal.entries(folder) == before
    study, _ = _reach_split(tmp_path / "split")
    split = _read(study)
    assert split["pause"]["id"] == "split"
    before = write_journal.entries(study)
    code, refused = _answer(study, split, restatement=MOMENT, words=(TYPED,), request_id="synthetic-split-moment")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED", refused
    assert write_journal.entries(study) == before


def test_the_path_quotes_a_restated_moment_and_the_declared_one_otherwise(tmp_path, inputs):
    folder, read = _at_prediction_time(tmp_path, inputs)
    declared = tmp_path / "declared"
    shutil.copytree(folder, declared)
    code, reply = _answer(folder, read, restatement=MOMENT, words=(TYPED,), request_id="synthetic-moment")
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
