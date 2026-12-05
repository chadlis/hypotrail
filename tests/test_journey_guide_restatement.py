"""Owner decision A on chadlis/hypotrail#75 (comment 7282959254): a value with no fixed old text is restated by the guide.

The read marks such a value `restatement_by: "guide"` and holds no restatement of its own. `journey answer` then takes the
guide's sentence with `--restatement`, records it verbatim as the restatement of the Decision's question, and declares its
provenance in `source`. A value that has a fixed text refuses `--restatement`, and `decide` refuses a guide-restated value.
"""

import json
import re
import shutil

import pytest
from _parity_late_walk import late_walk_study, read_pause
from _parity_late_walk import walk as late_walk
from _study_helpers import run_cli, run_json
from test_tabular_comparison import command
from test_tabular_diagnostics import assessed_study  # noqa: F401 (a fixture)
from test_tabular_run import development_study, execute  # noqa: F401 (a fixture)

from hypotrail.core import decisions

ADOPT = "Do you adopt this decision?"
SOURCE = decisions.GUIDE_RESTATEMENT_SOURCE


def _answer(study, read, *, value=None, restatement=None, words=(), request_id, pause_id=None):
    arguments = [
        "journey", "answer", "--study", study, "--pause", pause_id or read["pause"]["id"], "--option", "adopt",
        "--channel", "chat_relayed" if words else "chat_choice", "--read-sequence", read["write_sequence"],
        "--request-id", request_id,
    ]
    if value is not None:
        arguments += ["--value", value]
    if restatement is not None:
        arguments += ["--restatement", restatement]
    for text in words:
        arguments += ["--words", text]
    code, reply, err = run_json(*arguments)
    assert code != 0 or err == "", err
    return code, reply


def _guide_pause(pause, value):
    assert pause["kind"] == "decision", pause
    assert pause["restatement_by"] == "guide"
    assert pause["value"] == {"id": value, "words": []}
    assert pause["question"] == ADOPT and pause["proposal"] is None
    assert [(option["id"], option["recommended"]) for option in pause["options"]] == [
        ("adopt", False), ("change", False), ("explain", False),
    ]


def _guide_recorded(reply, restatement, option_id):
    decision = reply["decision"]
    assert decision["question"] == f"{restatement}\n\n{ADOPT}"
    assert decision["option_id"] == option_id and decision["author"] == "human"
    assert decision["source"] == SOURCE
    assert restatement in reply["recorded"]
    return decision


# Step 3 (T17, D-620): keeping the uncertain column.


KEEP = 'keep:["acceleration"]'
KEEP_WORDS = "You keep acceleration with the five available columns, and list its uncertain timing as a limit."


def test_keeping_acceleration_is_restated_by_the_guide_and_recorded_verbatim(development_study, monkeypatch):
    from hypotrail.ml.tabular import journey

    study, _ = development_study
    selector = ("journey", "--study", study, "--part", "pause", "--step", "feature_availability")
    default = command(*selector)
    assert default["pause"]["value"]["id"] == "keep:[]" and "restatement_by" not in default["pause"]
    # "Change something" offers the uncertain column kept, labelled with the old engine's value words.
    assert default["pause"]["choice_options"] == [
        {"id": KEEP, "label": "1 uncertain, kept (acceleration)", "value": ["acceleration"]},
    ]
    proposed = command(*selector, "--value", KEEP)
    _guide_pause(proposed["pause"], KEEP)
    assert proposed["pause"]["cited_ids"] == default["pause"]["cited_ids"]
    native = journey.read

    def current(*args, **kwargs):
        return default if kwargs.get("step", "current") == "current" else native(*args, **kwargs)

    monkeypatch.setattr(journey, "read", current)
    before = command("status", "--study", study)
    code, refused = _answer(study, default, value=KEEP, request_id="synthetic-keep-without")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_REQUIRED"
    code, refused = _answer(study, default, restatement=KEEP_WORDS, request_id="synthetic-default-with")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED"
    # `decide` cannot declare who wrote the restatement: it refuses the guide-restated value.
    code, denied, _ = run_json(
        "decide", "--study", study, "--author", "human", "--question-id", "journey:feature_availability",
        "--option-id", KEEP, "--question", f"{KEEP_WORDS}\n\n{ADOPT}", "--option", "I adopt this decision",
        "--read-sequence", default["write_sequence"], "--request-id", "synthetic-keep-decide",
        *(arg for cited in default["pause"]["cited_ids"] for arg in ("--artifact", cited)),
    )
    assert code != 0 and "journey answer" in denied["error"]["message"]
    assert command("status", "--study", study) == before
    code, reply = _answer(study, default, value=KEEP, restatement=KEEP_WORDS, request_id="synthetic-keep")
    assert code == 0, reply
    decision = _guide_recorded(reply, KEEP_WORDS, KEEP)
    assert decision["words"] == {**decision["words"], "texts": ["I adopt this decision"], "channel": "chat_choice"}
    code, again = _answer(study, default, value=KEEP, restatement=KEEP_WORDS, request_id="synthetic-keep")
    assert code == 0 and again["replayed"] and again["decision"] == decision
    code, conflict = _answer(study, default, value=KEEP, restatement="Another sentence.", request_id="synthetic-keep")
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    history = decisions.history(study, question_id="journey:feature_availability")
    assert journey.applied_uncertain_features(_workload(study), history) == ("acceleration",)


def _workload(study):
    from hypotrail.core import artifacts, canonical
    from hypotrail.core import study as layout

    spec = layout.read_spec(study)
    return canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))


# Step 11 (T17, D-620): the tuned ridge alone.


def test_the_tuned_ridge_alone_is_restated_by_the_guide(assessed_study, monkeypatch):  # noqa: F811
    from hypotrail.ml.tabular import journey

    study, *_ = assessed_study
    for variant in ("ridge_stronger", "ridge_weaker"):
        code, result, error = execute(study, variant, sequence=command("status", "--study", study)["write_sequence"])
        assert code == 0, (result, error)
    selector = ("journey", "--study", study, "--part", "pause", "--step", "model_variant")
    picker = command(*selector)
    assert picker["pause"]["kind"] == "choice"
    offered, = picker["pause"]["choice_options"]
    proposed = command(*selector, "--value", offered["id"])
    _guide_pause(proposed["pause"], offered["id"])
    native = journey.read

    def current(*args, **kwargs):
        return picker if kwargs.get("step", "current") == "current" else native(*args, **kwargs)

    monkeypatch.setattr(journey, "read", current)
    words = "You compare the ridge penalty chosen by nested cross-validation with the linear model."
    code, refused = _answer(study, picker, value=offered["id"], request_id="synthetic-tuned-without")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_REQUIRED"
    code, reply = _answer(study, picker, value=offered["id"], restatement=words, words=("Yes",), request_id="synthetic-tuned")
    assert code == 0, reply
    decision = _guide_recorded(reply, words, offered["id"])
    assert decision["words"]["texts"] == ["Yes"] and decision["words"]["channel"] == "chat_relayed"


# Steps 12 to 14 (D-630 lifted): every model leads to the end.


class _Stop(Exception):
    pass


@pytest.fixture(scope="module")
def model_choice_study(tmp_path_factory):
    """A synthetic Study walked to the Model choice picker (state 14 of the twin), and its folder for copies."""
    with pytest.MonkeyPatch.context() as patch:
        root = tmp_path_factory.mktemp("guide-restatement")
        study = late_walk_study(root, patch)

        def stop(state, read):
            if state == "14-model_choice-pause":
                raise _Stop

        with pytest.raises(_Stop):
            for _ in late_walk(study, stop):
                pass
        yield study, root, patch


def _branch(model_choice_study, name):
    study, root, _ = model_choice_study
    copy = root / f"branch-{name}"
    shutil.copytree(study, copy)
    return copy


def _advance(study, sequence, request_id):
    code, raw, err = run_cli(
        "journey", "advance", "--study", study, "--read-sequence", sequence, "--request-id", request_id, "--json",
    )
    assert err == "" and code == 0, raw
    return json.loads(raw)


def _end(study):
    done = read_pause(study)
    assert done["pause"]["kind"] == "complete" and done["steps"]["current"] is None
    code, path, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == ""
    return path


def test_the_model_choice_explain_is_the_old_engines_text_with_cited_figures(model_choice_study):
    study, *_ = model_choice_study
    from hypotrail.ml.tabular import journey

    content = journey._catalog("steps")["steps"]["model_choice"]
    term = journey._catalog("glossary")["terms"]["mae"]
    picker = read_pause(study)["pause"]
    proposal = read_pause(study, "--step", "model_choice", "--value", "linear")["pause"]
    for pause in (picker, proposal):
        joined = "".join(segment["text"] for segment in pause["explain"])
        parts = joined.split("\n\n")
        assert parts[0].startswith(f'**{term["term"]}**: {term["definition"]} Here the linear model')
        # The Auto MPG Workload's intended use and the twin's literal spacing around each figure (D-628, T25).
        approved = journey._catalog("texts")["python"]["comparison_work"]["model_choice"]
        assert parts[1] == content["context"].replace("{{fact:intended_use|not stated by the case}}", approved["intended_use"])
        assert parts[2] == content["method"] and parts[4] == content["consequence"]
        assert re.sub(r"-?\d+\.\d\d", "N", parts[3]) == re.sub(r"\{\{slot:[^}]*\}\}", "N", approved["interpretation"])
        cited = {segment["record_id"] for segment in pause["explain"] if "record_id" in segment}
        assert len(cited) == 1 and cited <= set(pause["cited_ids"])
    code, raw, _ = run_cli("journey", "--study", study, "--part", "pause", "--step", "model_choice", "--value", "hgb", "--json")
    assert code != 0 and json.loads(raw)["error"]["code"] == "INVALID_ARGUMENTS"  # not among the four offered models


def test_choosing_the_tuned_ridge_is_restated_by_the_guide_through_the_end(model_choice_study):
    study = _branch(model_choice_study, "ridge")
    picker = read_pause(study)
    _guide_pause(read_pause(study, "--step", "model_choice", "--value", "ridge_nested_cv")["pause"], "ridge_nested_cv")
    chosen = "You choose the ridge with its penalty chosen by nested cross-validation."
    code, reply = _answer(study, picker, value="ridge_nested_cv", restatement=chosen, words=("Yes",), request_id="ridge-12")
    assert code == 0, reply
    _guide_recorded(reply, chosen, "ridge_nested_cv")
    final = read_pause(study)
    assert final["pause"]["id"] == "final_test"
    _guide_pause(final["pause"], "open")
    assert final["pause"]["then"]["commands"][2]["arguments"][1] == "--config=ridge_nested_cv"
    # The digest describes the chosen configuration while the guide still supplies the restatement.
    digest = "".join(segment["text"] for segment in final["pause"]["digest"])
    assert digest.count("Recommended:") == 1 and digest.endswith(
        "Recommended: This is the configuration you chose; the holdout (final test) measures it once. It holds 40 rows."
    )
    opened = "You open the final test once, for the tuned ridge and the criterion fixed in advance."
    code, reply = _answer(study, final, restatement=opened, request_id="ridge-13")
    assert code == 0, reply
    _guide_recorded(reply, opened, "open")
    ran = _advance(study, reply["write_sequence"], "ridge-13-work")
    assert [item["command"] for item in ran["ran"]] == ["run", "assess", "run", "assess", "compare"]
    verdicts = read_pause(study)
    assert [option["id"] for option in verdicts["pause"]["options"]] == ["adopt_model", "keep_baseline", "inconclusive"]
    _guide_pause(read_pause(study, "--step", "conclusion", "--value", "adopt_model")["pause"], "adopt_model")
    concluded = "You adopt the tuned ridge, with the limits the study lists."
    code, reply = _answer(study, verdicts, value="adopt_model", restatement=concluded, request_id="ridge-14")
    assert code == 0, reply
    decision = _guide_recorded(reply, concluded, "adopt_model")
    assert decision["option"] == concluded  # the conclusion's text is the guide's sentence the person confirmed
    assert decision["words"]["texts"] == ["I adopt this decision"]  # a pick records its label, never that sentence
    path = _end(study)
    assert [row["state"] for row in path["steps"]["list"]] == ["done"] * 14
    assert path["claims"]["difference"]["configuration"] == "ridge_nested_cv"


def test_choosing_the_ebm_uses_its_fixed_text_then_opens_the_final_test_for_it(model_choice_study):
    study = _branch(model_choice_study, "ebm")
    picker = read_pause(study)
    proposal = read_pause(study, "--step", "model_choice", "--value", "ebm")["pause"]
    assert "restatement_by" not in proposal
    assert proposal["question"] == f"Choose the Explainable Boosting Machine.\n\n{ADOPT}"
    # #588 item 3: the one-standard-error rule does not pick the EBM here, so its adoption is not marked recommended.
    assert {option["id"]: option["recommended"] for option in proposal["options"]}["adopt"] is False
    code, refused = _answer(study, picker, value="ebm", restatement="Another sentence.", request_id="ebm-12-refused")
    assert code != 0 and refused["error"]["code"] == "RESTATEMENT_NOT_ACCEPTED"
    code, reply = _answer(study, picker, value="ebm", request_id="ebm-12")
    assert code == 0 and reply["decision"]["source"] is None, reply
    final = read_pause(study)
    _guide_pause(final["pause"], "open")
    opened = "You open the final test once, for the Explainable Boosting Machine."
    code, reply = _answer(study, final, restatement=opened, request_id="ebm-13")
    assert code == 0, reply
    _advance(study, reply["write_sequence"], "ebm-13-work")
    verdicts = read_pause(study)
    keep = read_pause(study, "--step", "conclusion", "--value", "keep_baseline")["pause"]
    assert keep["question"] == f"Keep the reference (predict the mean).\n\n{ADOPT}" and "restatement_by" not in keep
    code, reply = _answer(study, verdicts, value="keep_baseline", request_id="ebm-14")
    assert code == 0, reply
    assert reply["decision"]["option"] == "Keep the reference (predict the mean)." and reply["decision"]["source"] is None
    path = _end(study)
    assert path["claims"]["difference"]["configuration"] == "ebm"


def test_choosing_the_reference_leaves_the_final_test_sealed_and_concludes(model_choice_study):
    study = _branch(model_choice_study, "reference")
    picker = read_pause(study)
    proposal = read_pause(study, "--step", "model_choice", "--value", "mean_baseline")["pause"]
    assert proposal["question"] == f"Choose the mean baseline.\n\n{ADOPT}"
    # The rule does not rank the reference: its adoption keeps the twin's mark (#588 item 3 concerns the candidates only).
    assert {option["id"]: option["recommended"] for option in proposal["options"]}["adopt"] is True
    code, reply = _answer(study, picker, value="mean_baseline", request_id="reference-12")
    assert code == 0, reply
    verdicts = read_pause(study)
    # The old engine's final test is optional: a study that keeps the reference opens nothing (`preconditions`).
    assert verdicts["pause"]["id"] == "conclusion" and verdicts["pause"]["kind"] == "choice"
    rows = {row["step"]: row for row in run_json("journey", "--study", study, "--part", "path")[1]["steps"]["list"]}
    assert rows["final_test"]["state"] == "done" and rows["final_test"]["decision"] is None
    assert [option["id"] for option in verdicts["pause"]["options"]] == ["keep_baseline", "inconclusive"]
    code, refused, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "conclusion", "--value", "adopt_model")
    assert code != 0
    code, reply = _answer(study, verdicts, value="inconclusive", request_id="reference-14")
    assert code == 0, reply
    assert reply["decision"]["option"] == "Do not conclude (inconclusive)."
    assert reply["decision"]["words"]["texts"] == ["I adopt this decision"]
    path = _end(study)
    assert path["pills"]["final_test"]["state"] == "sealed" and path["pills"]["final_test"]["exposures"] == 0
    assert path["claims"]["conclusion"]["verdict"] == "inconclusive"
    assert all(row["final"] is None for row in path["claims"]["configurations"])
