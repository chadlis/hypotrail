import csv
import json
import math
from pathlib import Path

import pytest
from _study_helpers import EXAMPLES, run_json
from test_explore import explore_cli
from test_tabular_comparison import assess, command, compare, observations
from test_tabular_diagnostics import assessed_study
from test_tabular_init import initialize, tabular_inputs
from test_tabular_run import authorize_export, development_study, execute

from hypotrail.core import artifacts, canonical, decisions, journey as guide, study as layout
from hypotrail.core.errors import IntegrityError


_REFERENCE = Path(__file__).parent / "fixtures" / "parity" / "reference-en"


def auto_mpg():
    return json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())


def test_closed_feature_choices_apply_only_to_declared_uncertain_features():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    available = ("cylinders", "displacement", "horsepower", "weight", "origin")
    assert feature_availability(workload) == (available, ("acceleration",))
    assert feature_availability(workload, kept_uncertain=("acceleration",)) == (
        (*available[:4], "acceleration", *available[4:]), ("acceleration",),
    )
    # Availability metadata alone cannot add a feature to the closed alternatives.
    workload["columns"]["undocumented"] = {
        "role": "feature", "type": "numeric",
        "availability": {"value": "uncertain", "status": "unknown", "source": "Synthetic declaration"},
    }
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=("undocumented",))
    target = workload["target_column"]
    workload["uncertain_columns"].append(target)
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=(target,))


def test_the_named_target_cannot_be_promoted_even_with_conflicting_role_metadata():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    target = workload["target_column"]
    workload["columns"][target]["role"] = "feature"
    workload["columns"][target]["availability"]["value"] = "uncertain"
    workload["uncertain_columns"].append(target)
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=(target,))


def test_error_measure_defaults_and_closed_options_use_the_pinned_labels():
    from hypotrail.ml.tabular.journey import error_measure, error_measure_options

    workload = auto_mpg()
    assert error_measure_options(workload) == [
        {"id": "mae", "label": "Mean absolute error (MAE)", "recommended": True},
        {"id": "rmse", "label": "Root mean squared error (RMSE)", "recommended": False},
    ]
    assert error_measure(workload, "rmse") == "rmse"
    workload["error_metrics"] = ["rmse"]
    assert error_measure(workload) == "rmse"
    assert error_measure_options(workload) == [
        {"id": "rmse", "label": "Root mean squared error (RMSE)", "recommended": True},
    ]
    with pytest.raises(ValueError, match="declared error measure"):
        error_measure(workload, "mae")


def test_fixed_success_criterion_options_match_the_pinned_reference_without_evidence():
    from hypotrail.ml.tabular.journey import criterion_options

    workload = auto_mpg()
    path = _REFERENCE / "06-success_criterion-pause.change.json"
    expected = json.loads(path.read_bytes())["before_proposal"]["criterion_options"]["candidates"]
    candidates = criterion_options(workload)
    assert candidates == expected
    rmse = criterion_options(workload, "rmse")
    assert [item["value"] for item in rmse] == [
        {"metric": "rmse_reduction", "min_share": item["value"]["min_share"]} for item in expected
    ]
    assert [item["text"] for item in rmse] == [item["text"] for item in expected]


@pytest.mark.parametrize(
    "error,unit,expected_bar", [(4.75, "mpg", {"business_max_error": 4.75}), (0, "mpg", {}), (-1, "mpg", {}), (4.75, "litres", {})],
)
def test_a_business_bar_must_be_positive_and_in_the_target_unit(error, unit, expected_bar):
    from hypotrail.ml.tabular.journey import criterion_options

    workload = auto_mpg()
    workload["brief"]["current_method_error"] = {"value": error, "measure": "rmse", "unit": unit}
    assert [item["value"] for item in criterion_options(workload, "rmse")] == [
        {"metric": "rmse_reduction", "min_share": share, **expected_bar} for share in (0.05, 0.1, 0.2)
    ]


def test_choices_read_frozen_metadata_without_memberships_or_a_development_export(tmp_path):
    from hypotrail.ml.tabular.journey import criterion_options, error_measure

    inputs = tabular_inputs(tmp_path)
    original = json.loads(inputs[1].read_bytes())
    original["error_metrics"] = ["rmse"]
    original["brief"]["current_method_error"] = {"value": 9.25, "measure": "rmse", "unit": "mpg"}
    inputs[1].write_text(json.dumps(original), encoding="utf-8")
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    refs = {item["ref"]["role"]: item["ref"] for item in spec["artifacts"]}
    (study / refs["memberships"]["path"]).unlink()
    inputs[1].unlink()
    inputs[2].unlink()
    frozen = canonical.loads(artifacts.read_verified(study, refs["tabular_workload"]))
    assert error_measure(frozen) == "rmse"
    assert [item["value"] for item in criterion_options(frozen)] == [
        {"metric": "rmse_reduction", "min_share": share, "business_max_error": 9.25}
        for share in (0.05, 0.1, 0.2)
    ]


def structural_record(analysis, values, column=None):
    return {
        "analysis": analysis, "column": column, "partition": "dev", "reads_target": False,
        "study_revision": "revision", "membership_sha256": "membership", "development_sha256": "export",
        "values": {"partition": "dev", "n_rows": 100, **values},
    }


def test_preparation_drafts_the_pinned_rules_from_target_free_results():
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {
        "cardinality": [{"column": "origin", "n_distinct": 20, "rare_rows": 30, "rare": [{"n_rows": 1}]}],
        "missing": [{"column": "weight", "n_missing": 5}, {"column": "acceleration", "n_missing": 80}],
        "ranges": [
            {"column": "displacement", "n_below": 1, "n_above": 0, "skewness": 2},
            {"column": "cylinders", "max": 31, "quantiles": {"0.99": 10}, "skewness": 3},
            {"column": "horsepower", "skewness": 1},
        ],
    })
    distribution = structural_record("distribution", {"numeric": {"skewed": True}}, "weight")
    report = preprocessing_draft(auto_mpg(), ("quality-id", quality), {"weight": ("weight-id", distribution)})
    assert report["drafted"] is True
    assert report["value"] == {
        "rare_category_min_rows": {"origin": 30}, "missing": {"weight": "indicator"},
        "caps": {"displacement": [0.005, 0.995], "cylinders": [0.005, 0.995]},
        "log_transform": ["horsepower", "weight"], "motivated_by": ["quality-id", "weight-id"],
    }
    assert [
        (reason["rule"], reason["column"], reason["evidence"]) for reason in report["reasons"]
    ] == [
        ("rare_categories", "origin", {"result_id": "quality-id", "path": "cardinality.0.rare"}),
        ("missing_indicator", "weight", {"result_id": "quality-id", "path": "missing.0.n_missing"}),
        ("cap_declared_range", "displacement", {"result_id": "quality-id", "path": "ranges.0.n_below"}),
        ("cap_extreme_tail", "cylinders", {"result_id": "quality-id", "path": "ranges.1.max"}),
        ("signed_log", "horsepower", {"result_id": "quality-id", "path": "ranges.2.skewness"}),
        ("signed_log", "weight", {"result_id": "weight-id", "path": "numeric.skewed"}),
    ]
    assert report["reasons"][4]["text"] == (
        "The distribution of horsepower is strongly skewed (a long tail of large values): "
        "a signed log brings its scale closer to the others."
    )
    assert report["alternatives"] == [{
        "label": "Without transformation",
        "why": "Nothing is added, to compare: the model keeps only the fixed preparation.",
        "value": {
            "rare_category_min_rows": 0, "missing": "none", "caps": {}, "log_transform": [],
            "motivated_by": ["quality-id", "weight-id"],
        },
    }]


def test_preparation_keeps_the_default_when_no_rule_fires():
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {
        "missing": [{"column": "weight", "n_missing": 4}],
        "cardinality": [{"column": "origin", "n_distinct": 19, "rare_rows": 30, "rare": [{"n_rows": 20}]}],
        "ranges": [{"column": "cylinders", "max": 30, "quantiles": {"0.99": 10}, "skewness": 0.99}],
    })
    distribution = structural_record("distribution", {"numeric": {"skewed": False}}, "cylinders")
    report = preprocessing_draft(auto_mpg(), ("q", quality), {"cylinders": ("d", distribution)})
    assert report["drafted"] is False
    assert report["reasons"] == []
    assert report["value"] == report["alternatives"][0]["value"]
    assert report["motivated_by"] == ["q", "d"]


@pytest.mark.parametrize("altered", [
    {"reads_target": True}, {"partition": "public_check"}, {"analysis": "special_values"},
    {"study_revision": "stale"}, {"membership_sha256": "different_membership"}, {"development_sha256": "different_export"},
])
def test_preparation_refuses_inapplicable_or_target_read_results(altered):
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {})
    distribution = {**structural_record("distribution", {"numeric": {"skewed": True}}, "weight"), **altered}
    with pytest.raises(ValueError, match="target-free development"):
        preprocessing_draft(auto_mpg(), ("q", quality), {"weight": ("d", distribution)})


def test_frozen_choices_use_verified_source_order_and_old_declaration_fallback(tmp_path):
    from hypotrail.ml.tabular.journey import feature_availability, preprocessing_draft

    inputs = tabular_inputs(tmp_path)
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    refs = {item["ref"]["role"]: item["ref"] for item in spec["artifacts"]}
    frozen = canonical.loads(artifacts.read_verified(study, refs["tabular_workload"]))
    source_order = canonical.loads(artifacts.read_verified(study, refs["tabular_sampling"]))["columns"]
    quality = structural_record("quality", {})
    distributions = {
        name: (name, structural_record("distribution", {"numeric": {"skewed": True}}, name))
        for name in ("acceleration", "weight")
    }

    legacy, _ = feature_availability(frozen, kept_uncertain=("acceleration",))
    assert legacy == ("acceleration", "cylinders", "displacement", "horsepower", "origin", "weight")
    resolved, _ = feature_availability(frozen, kept_uncertain=("acceleration",), column_order=source_order)
    assert resolved == ("cylinders", "displacement", "horsepower", "weight", "acceleration", "origin")

    old_draft = preprocessing_draft(frozen, ("q", quality), distributions, kept_uncertain=("acceleration",))
    draft = preprocessing_draft(
        frozen, ("q", quality), distributions, kept_uncertain=("acceleration",), column_order=source_order,
    )
    assert old_draft["value"]["log_transform"] == ["acceleration", "weight"]
    assert draft["value"]["log_transform"] == ["weight", "acceleration"]
    assert [reason["column"] for reason in draft["reasons"]] == ["weight", "acceleration"]
    assert draft["motivated_by"] == ["q", "weight", "acceleration"]


def test_supplied_source_order_must_cover_the_declared_columns_once():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    order = tuple(workload["columns"])
    for invalid in (order[:-1], (*order, order[0]), (*order[:-1], "undeclared")):
        with pytest.raises(ValueError, match="each declared column exactly once"):
            feature_availability(workload, column_order=invalid)


def test_applied_criterion_reopens_only_model_choice_and_conclusion(development_study):
    from hypotrail.ml.tabular import journey
    from hypotrail.ml.tabular.journey import applied_criterion, criterion_choices

    study, _ = development_study
    status = command("status", "--study", study)
    spec = layout.read_spec(study)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    options = criterion_choices(workload)
    captured = json.loads((_REFERENCE / "06-success_criterion-pause.change.json").read_bytes())
    assert [option["value"] for option in options] == [
        item["value"] for item in captured["before_proposal"]["criterion_options"]["candidates"]
    ]
    assert [option["label"] for option in options] == [
        item["text"] for item in captured["before_proposal"]["criterion_options"]["candidates"]
    ]
    chat = json.loads((_REFERENCE / "06-success_criterion.chat.json").read_bytes())
    picker, = (entry for entry in chat if entry.get("kind") == "choice")
    assert [
        {"id": option["id"], "label": option["label"], "rec": option["recommended"]}
        for option in options
    ] == picker["options"]

    step_order = json.loads((journey._CONTENT / "step_order.json").read_bytes())
    step_content = journey._catalog("steps")
    copy = journey._catalog("texts")["python"]["companion"]
    order = [
        {
            **entry,
            "name": copy["step_names"][entry["step"]],
            "short": copy["step_labels"][entry["step"]],
            "title": step_content["engine"][entry["step"]]["title"],
        }
        for entry in step_order
    ]
    moments = step_content["moments"]
    complete = {entry["step"]: {"complete": True, "results": []} for entry in order}
    # Simulate the Decisions as status rows. The synthetic Study has no final-test Exposure.
    def decision(step, option_id, sequence, *, applies=True):
        return {
            "question_id": f"journey:{step}", "decision_id": f"decision-{sequence}",
            "option_id": option_id, "option": "Synthetic Decision words",
            "write_sequence": sequence, "applies": applies, "level": "relayed",
        }

    initial_values = {"error_metric": "mae", "success_criterion": "mae_reduction:0.1"}
    rows = [
        decision(entry["step"], initial_values.get(entry["step"], "synthetic"), 4 + 2 * i)
        for i, entry in enumerate(order) if entry["decision"]
    ]
    default = guide.steps({**status, "decisions": rows}, order, moments, complete)
    assert default["current"] is None
    assert applied_criterion(workload, default) == options[1]["value"]

    changed = decision("success_criterion", "mae_reduction:0.2", 34)
    view = guide.steps({**status, "decisions": [changed, *rows]}, order, moments, complete)
    assert applied_criterion(workload, view) == options[2]["value"]
    assert [(step["n"], step["step"]) for step in view["list"] if step["reopened"]] == [
        (12, "model_choice"), (14, "conclusion"),
    ]
    assert view["current"] == {"step": "model_choice", "n": 12}
    stale = decision("success_criterion", "mae_reduction:0.05", 36, applies=False)
    view = guide.steps({**status, "decisions": [stale, changed, *rows]}, order, moments, complete)
    assert applied_criterion(workload, view) == options[2]["value"]
    assert command("status", "--study", study) == status


def test_changing_measure_requires_a_matching_criterion_decision():
    from hypotrail.ml.tabular.journey import applied_criterion, criterion_choices

    workload = auto_mpg()
    step_view = {"list": [
        {"step": "error_metric", "reopened": False, "decision": {"option_id": "rmse"}},
        {"step": "success_criterion", "reopened": True, "decision": {"option_id": "mae_reduction:0.1"}},
    ]}
    assert applied_criterion(workload, step_view) is None
    step_view["list"][1].update(reopened=False, decision={"option_id": "rmse_reduction:0.1"})
    assert applied_criterion(workload, step_view) == criterion_choices(workload, "rmse")[1]["value"]
    step_view["list"][1]["decision"] = {"option_id": "rmse_reduction:0.3"}
    with pytest.raises(ValueError, match="declared success criterion"):
        applied_criterion(workload, step_view)


@pytest.mark.parametrize(("step", "capture", "decision_id"), [
    ("feature_availability", "03-feature_availability-pause", "keep:[]"),
    ("error_metric", "05-error_metric-pause", "mae"),
])
def test_native_feature_and_metric_default_previews_match_reference(development_study, step, capture, decision_id):
    study, _ = development_study
    before = command("status", "--study", study)
    expected = json.loads((_REFERENCE / f"{capture}.json").read_bytes())["summary"]["next_action"]["pause"]
    selector = ("journey", "--study", study, "--part", "pause", "--step", step)
    pause = command(*selector)["pause"]
    assert pause["kind"] == expected["kind"] and pause["question"] == expected["question"]
    assert pause["value"]["id"] == decision_id
    assert [option["id"] for option in pause["options"]] == expected["options"]
    if step == "error_metric":
        alternate = command(*selector, "--value", "rmse")["pause"]
        assert alternate["value"]["id"] == "rmse" and "(RMSE)" in alternate["question"]
    assert command("status", "--study", study) == before


def test_uncertain_feature_review_carries_the_pinned_inclusion_limit_without_writing(development_study):
    study, _ = development_study
    before = command("status", "--study", study)
    selector = ("journey", "--study", study, "--part", "pause", "--step", "feature_availability")
    selected = 'keep:["acceleration"]'
    restatement = (
        "You keep cylinders, displacement, horsepower, weight and origin, known when the technical characteristics are fixed. "
        "These features are used although their availability at prediction time is uncertain: acceleration."
    )
    code, reply, err = run_json(*selector, "--value", selected)
    assert code == 0 and not err, reply
    pause = reply["pause"]
    assert pause["kind"] == "decision" and pause["value"] == {"id": selected, "words": [{"text": restatement}]}
    assert pause["question"] == f"{restatement}\n\nDo you adopt this decision?"
    code, denied, _ = run_json(*selector, "--value", 'keep:["mpg"]')
    assert code != 0 and denied["error"]["code"] == "INVALID_ARGUMENTS"
    assert command("status", "--study", study) == before


def test_native_criterion_choice_and_selected_proposals_match_the_approved_reference(development_study):
    study, _ = development_study
    status = command("status", "--study", study)
    approved_chat = json.loads((_REFERENCE / "06-success_criterion.chat.json").read_bytes())
    picker, = (entry for entry in approved_chat if entry.get("kind") == "choice")
    selector = ("journey", "--study", study, "--part", "pause", "--step", "success_criterion")
    pause = command(*selector)["pause"]
    assert pause["kind"] == "choice" and pause["question"] == picker["question"]
    assert [
        {"id": option["id"], "label": option["label"], "rec": option["recommended"]}
        for option in pause["options"]
    ] == picker["options"]
    assert pause["position"]["n"] == 6

    for selected, capture in (("0.1", "06-success_criterion-pause"), ("0.2", "06-success_criterion-pause.20-percent")):
        expected = json.loads((_REFERENCE / f"{capture}.json").read_bytes())["summary"]["next_action"]["pause"]
        proposal = command(*selector, "--value", selected)["pause"]
        assert proposal["kind"] == expected["kind"] and proposal["question"] == expected["question"]
        assert [option["id"] for option in proposal["options"]] == expected["options"]
        assert {option["id"]: option["label"] for option in proposal["options"]} == expected["option_labels"]
        assert [option["id"] for option in proposal["options"] if option["recommended"]] == [expected["recommended_option"]]
        assert proposal["value"]["id"] == f"mae_reduction:{selected}"
        assert "".join(segment["text"] for segment in proposal["value"]["words"]) == expected["proposal_text"]

    code, refused, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "success_criterion", "--option", "adopt",
        "--value", "0.2", "--channel", "chat_choice", "--request-id", "synthetic-noncurrent-choice",
        "--read-sequence", status["write_sequence"],
    )
    assert code != 0 and refused["error"]["code"] == "PAUSE_NOT_WAITING"
    assert command("status", "--study", study) == status


def test_direct_criterion_reply_binds_the_current_typed_choice(development_study, monkeypatch):
    from hypotrail.ml.tabular import journey

    study, _ = development_study
    selector = ("journey", "--study", study, "--part", "pause", "--step", "success_criterion")
    picker = command(*selector)
    twenty_percent = command(*selector, "--value", "0.2")
    selected = twenty_percent["pause"]
    native_read = journey.read

    def decision_args(proposed, option_id, request_id):
        pause = proposed["pause"]
        return (
            "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
            "--question-id", "journey:success_criterion", "--option-id", option_id,
            "--question", pause["question"], "--option", pause["options"][0]["label"],
            "--artifact", pause["cited_ids"][0], "--read-sequence", proposed["write_sequence"], "--request-id", request_id,
        )

    before = command("status", "--study", study)
    code, response, _ = run_json(*decision_args(twenty_percent, "mae_reduction:0.2", "not-current-criterion"))
    assert code != 0 and "current journey step" in response["error"]["message"]

    # Supply a synthetic current picker for this writer test. T17 does not serve the whole journey.
    def read_current(*args, **kwargs):
        if kwargs.get("step", "current") == "current":
            return picker
        return native_read(*args, **kwargs)

    monkeypatch.setattr(journey, "read", read_current)
    for invalid_id in ("0.2", "rmse_reduction:0.2"):
        code, response, _ = run_json(*decision_args(twenty_percent, invalid_id, "bad-criterion"))
        assert code != 0 and "recordable option" in response["error"]["message"]
    assert command("status", "--study", study) == before

    initial = decision_args(command(*selector, "--value", "0.1"), "mae_reduction:0.1", "typed-proxy-initial-criterion")
    first = command(*initial)["decision"]
    assert first["option_id"] == "mae_reduction:0.1"

    def applied():
        history = command("status", "--study", study)["decisions"]
        _, latest = guide.step_decisions(history)
        return journey.applied_criterion(auto_mpg(), {"list": [
            {"step": "success_criterion", "decision": latest["success_criterion"]},
        ]})

    assert applied() == journey.criterion_choices(auto_mpg())[1]["value"]
    accepted = decision_args(command(*selector, "--value", "0.2"), "mae_reduction:0.2", "typed-proxy-criterion")
    record = command(*accepted)["decision"]
    assert record["option_id"] == "mae_reduction:0.2"
    assert record["option"] == selected["options"][0]["label"]
    assert record["question"] == selected["question"]
    assert record["cited_ids"] == selected["cited_ids"]
    assert record["author"] == "proxy"
    assert record["write_sequence"] > first["write_sequence"]
    assert applied() == journey.criterion_choices(auto_mpg())[2]["value"]

    monkeypatch.setattr(journey, "read", native_read)
    before_replay = command("status", "--study", study)
    older_replay = command(*initial)
    assert older_replay["replayed"] and older_replay["decision"] == first
    replay = command(*accepted)
    assert replay["replayed"] and replay["decision"] == record
    assert command("status", "--study", study) == before_replay
    assert applied() == journey.criterion_choices(auto_mpg())[2]["value"]


@pytest.mark.parametrize(("words", "basis"), [
    (None, "endorsed"),
    ("Yes, I confirm this proposal.\n", "endorsed"),
    ("Use twenty percent less error.\n", "restated"),
    ("I adopt the threshold, which leaves eighty percent.", "restated"),
])
def test_criterion_answer_returns_the_full_recorded_card_without_snapshot_writes(development_study, monkeypatch, words, basis):
    from hypotrail.ml.tabular import journey

    study, _ = development_study
    selector = ("journey", "--study", study, "--part", "pause", "--step", "success_criterion")
    picker = command(*selector)
    proposal = command(*selector, "--value", "0.2")["pause"]
    before = command("status", "--study", study)
    current = {**picker, "steps": {"list": [{"step": "success_criterion", "name": "Success criterion"}]}}
    native_read = journey.read

    def read(*args, **kwargs):
        return current if kwargs.get("step", "current") == "current" else native_read(*args, **kwargs)

    def capture_only(_study, *, prepare_answer, **_):
        reply = prepare_answer(None)
        assert reply["option_id"] == "mae_reduction:0.2"
        assert reply["question"] == proposal["question"]
        assert reply["option"] == proposal["options"][0]["label"]
        return {**reply, "revision": layout.read_spec(study)["revision"]}, False

    # The CLI only constructs the reply here. The fixture deliberately intercepts its writer.
    monkeypatch.setattr(journey, "read", read)
    monkeypatch.setattr(decisions, "decide", capture_only)
    def capture_variant(study, *, prepare, **kw):
        return capture_only(study, prepare_answer=lambda recorded: prepare(recorded, captured["pause"]), **kw)

    monkeypatch.setattr(journey, "_write_model_decision", capture_variant)
    arguments = (
        "journey", "answer", "--study", study, "--pause", "success_criterion", "--option", "adopt", "--value", "0.2",
        "--request-id", "synthetic-captured-reply", "--read-sequence", picker["write_sequence"],
    )
    if words is None:
        arguments += ("--channel", "chat_choice")
        recorded_words, mode = proposal["options"][0]["label"], "picked"
    else:
        arguments += ("--channel", "chat_relayed", "--words", words)
        recorded_words, mode = words, "typed"
    receipt = command(*arguments)
    restatement = proposal["options"][0]["description"]
    assert receipt["recorded"] == (
        f'Recorded · Success criterion · {restatement} · your words: "{recorded_words}" · {basis} · guided · '
        f'{mode} in the chat, relayed, not authenticated'
    )
    assert receipt["decision"]["words"]["texts"] == [recorded_words]
    assert command("status", "--study", study) == before


@pytest.fixture(params=("feature_availability", "error_metric", "rmse", "preprocessing", "preprocessing_draft", "model_variant"))
def available_evidence_proposal(request):
    draft = request.param == "preprocessing_draft"
    step = {"preprocessing_draft": "preprocessing", "rmse": "error_metric"}.get(request.param, request.param)
    if step == "preprocessing":
        study, export = request.getfixturevalue("development_study")
        if draft:
            _skew_development(export, request.getfixturevalue("monkeypatch"))
        _structural_exploration(study, "quality")
        _structural_exploration(study, "distribution", column="horsepower")
        selected = ("--value", "default")
    elif step == "model_variant":
        study, *_ = request.getfixturevalue("assessed_study")
        selected = ()
    else:
        study, _ = request.getfixturevalue("development_study")
        selected = ("--value", "rmse") if request.param == "rmse" else ()
    read = ("journey", "--study", study, "--part", "pause", "--step", step)
    reviewed = command(*read, *selected)
    current = command(*read) if draft or request.param == "rmse" else reviewed
    if draft:
        assert current["pause"]["value"]["id"] == "draft"
        assert reviewed["pause"]["value"]["id"] == "default"
    if request.param == "rmse":
        assert current["pause"]["value"]["id"] == "mae"
        assert reviewed["pause"]["value"]["id"] == "rmse"
    return step, study, current, reviewed


def test_direct_typed_decision_binds_to_the_current_verified_proposal(available_evidence_proposal, monkeypatch, request):
    from hypotrail.ml.tabular import journey

    step, study, current, reviewed = available_evidence_proposal
    pause = reviewed["pause"]
    before = command("status", "--study", study)
    native_read = journey.read
    base = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", f"journey:{step}", "--option-id", pause["value"]["id"],
        "--question", pause["question"], "--option", pause["options"][0]["label"],
        "--read-sequence", reviewed["write_sequence"],
    )
    citations = tuple(arg for cited in pause["cited_ids"] for arg in ("--artifact", cited))
    code, reply, _ = run_json(*base, *citations, "--request-id", "synthetic-review-is-not-current")
    assert code != 0 and "current journey step" in reply["error"]["message"]

    def read(*args, **kwargs):
        if kwargs.get("step", "current") != "current":
            return native_read(*args, **kwargs)
        if step == "model_variant":
            from types import SimpleNamespace
            from hypotrail.core import write_journal

            assessments = request.getfixturevalue("assessed_study")[3]
            entries = write_journal.entries(study)
            evidence = SimpleNamespace(sequence=len(entries), journal_digest=canonical.digest(entries))
            citations = (layout.read_spec(study)["revision"], *(assessments[name]["assessment_id"] for name in ("mean_baseline", "linear")))
            kwargs["capture_model_proposal"]((evidence, citations))
        return current

    # Confirm a real Study write through the direct Decision CLI, using a synthetic current frame.
    monkeypatch.setattr(journey, "read", read)
    wrong_citations = citations[:2] if len(citations) > 2 else (
        "--artifact", layout.read_spec(study)["artifacts"][0]["artifact_id"],
    )
    code, reply, _ = run_json(*base, *wrong_citations, "--request-id", "synthetic-missing-citations")
    assert code != 0 and "must cite the current journey proposal" in reply["error"]["message"]
    assert command("status", "--study", study) == before

    if step == "feature_availability":
        code, reply, _ = run_json(
            *base, *citations, "--option-id", 'keep:["acceleration"]', "--request-id", "synthetic-unbound-words",
        )
        assert code != 0 and reply["error"]["code"] == "INVALID_ARGUMENTS"
        assert "text of the current journey question" in reply["error"]["message"]
        assert command("status", "--study", study) == before

    if step == "preprocessing":
        from hypotrail.core import explorations, study_write
        from hypotrail.ml.tabular.development import PIN_ENV

        replay_record = study_write.Write.replay_record

        def unexpected_body(*args, **kwargs):
            pytest.fail("Check the current preparation pin under the lock before authenticating any cited body")

        with monkeypatch.context() as changed:
            def change_pin_after_replay(writer, read_recorded):
                recorded = replay_record(writer, read_recorded)
                changed.setenv(PIN_ENV, "f" * 64)
                changed.setattr(explorations, "verify_body", unexpected_body)
                return recorded

            changed.setattr(study_write.Write, "replay_record", change_pin_after_replay)
            code, reply, _ = run_json(*base, *citations, "--request-id", "synthetic-stale-preparation-pin")
            assert code != 0 and reply["error"]["code"] == "ARTIFACT_INTEGRITY"
        assert command("status", "--study", study) == before

    arguments = (*base, *citations, "--request-id", "synthetic-reviewed-proposal")
    accepted = command(*arguments)
    assert accepted["decision"]["option_id"] == pause["value"]["id"]
    assert accepted["decision"]["cited_ids"] == sorted(pause["cited_ids"])
    monkeypatch.setattr(journey, "read", native_read)
    replayed = command(*arguments)
    assert replayed["replayed"] and replayed["decision"] == accepted["decision"]



def test_current_drafted_preparation_allows_the_verified_default_comparison(development_study, monkeypatch):
    from hypotrail.ml.tabular import journey

    study, export = development_study
    _skew_development(export, monkeypatch)
    _structural_exploration(study, "quality")
    _structural_exploration(study, "distribution", column="horsepower")
    selector = ("journey", "--study", study, "--part", "pause", "--step", "preprocessing")
    proposed = command(*selector)
    default = command(*selector, "--value", "default")["pause"]
    assert proposed["pause"]["value"]["id"] == "draft" and default["value"]["id"] == "default"
    assert default["question"] != proposed["pause"]["question"]
    native_read = journey.read

    def read(*args, **kwargs):
        return proposed if kwargs.get("step", "current") == "current" else native_read(*args, **kwargs)

    monkeypatch.setattr(journey, "read", read)
    arguments = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:preprocessing", "--option-id", "default",
        "--question", default["question"], "--option", default["options"][0]["label"],
        "--read-sequence", proposed["write_sequence"], "--request-id", "synthetic-current-preparation-default",
        *(arg for cited in default["cited_ids"] for arg in ("--artifact", cited)),
    )
    decision = command(*arguments)["decision"]
    assert decision["option_id"] == "default"
    assert decision["question"] == default["question"] and decision["cited_ids"] == sorted(default["cited_ids"])
    assert command(*arguments)["replayed"]


def test_tuned_only_review_requires_a_current_authenticated_proposal_for_a_write(assessed_study, monkeypatch):
    from hypotrail.ml.tabular import journey

    study, *_ = assessed_study
    for variant in ("ridge_stronger", "ridge_weaker"):
        sequence = command("status", "--study", study)["write_sequence"]
        code, result, error = execute(study, variant, sequence=sequence)
        assert code == 0, (result, error)
    selector = ("journey", "--study", study, "--part", "pause", "--step", "model_variant")
    proposed = command(*selector)
    assert proposed["pause"]["kind"] == "choice"
    offered, = proposed["pause"]["options"]
    assert offered["label"] == "penalty chosen by nested cross-validation"
    before = command("status", "--study", study)
    code, refused, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "current", "--value", offered["id"])
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"
    selected = command(*selector, "--value", offered["id"])
    pause = selected["pause"]
    assert pause["kind"] == "decision" and [option["id"] for option in pause["options"]] == ["adopt", "change", "explain"]
    assert pause["value"] == {"id": offered["id"], "words": [{"text": offered["label"]}]}
    assert pause["question"] == offered["label"] + "\n\nDo you adopt this decision?"
    assert pause["options"][0]["description"] == offered["label"]
    assert pause["cited_ids"] == proposed["pause"]["cited_ids"] and selected["write_sequence"] == proposed["write_sequence"]
    assert command("status", "--study", study) == before
    native_read = journey.read

    def read(*args, **kwargs):
        return proposed if kwargs.get("step", "current") == "current" else native_read(*args, **kwargs)

    monkeypatch.setattr(journey, "read", read)
    before = command("status", "--study", study)
    arguments = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:model_variant", "--option-id", offered["id"],
        "--question", offered["label"] + "\n\nDo you adopt this decision?", "--option", "I adopt this decision",
        "--read-sequence", proposed["write_sequence"], "--request-id", "synthetic-current-tuned-option",
        *(arg for cited in proposed["pause"]["cited_ids"] for arg in ("--artifact", cited)),
    )
    code, denied, _ = run_json(*arguments)
    assert code == 2 and denied["error"]["code"] == "INVALID_ARGUMENTS"
    assert "--option-id must name a recordable option" in denied["error"]["message"]
    assert command("status", "--study", study) == before


def test_chat_receipt_preserves_words_and_replays_without_reading_the_selected_proposal(available_evidence_proposal, monkeypatch):
    from hypotrail.ml.tabular import journey

    step, study, current, reviewed = available_evidence_proposal
    pause = reviewed["pause"]
    native_read = journey.read
    before_chat = command("status", "--study", study)
    captured = {**current, "steps": {"list": [{"step": step, "name": "Synthetic step"}]}}
    record = None

    def capture_only(_study, *, prepare_answer, **_):
        nonlocal record
        prepared = prepare_answer(record)
        if record is not None:
            assert all(record[key] == value for key, value in prepared.items())
            return record, True
        assert prepared["option_id"] == pause["value"]["id"]
        assert prepared["question"] == pause["question"]
        assert prepared["cited_ids"] == sorted(pause["cited_ids"])
        record = {
            **prepared, "decision_id": "synthetic-captured", "revision": layout.read_spec(study)["revision"],
            "write_sequence": before_chat["write_sequence"] + 1,
        }
        return record, False

    def read_chat(*args, **kwargs):
        return captured if kwargs.get("step", "current") == "current" else native_read(*args, **kwargs)

    monkeypatch.setattr(journey, "read", read_chat)
    monkeypatch.setattr(decisions, "decide", capture_only)
    def capture_variant(study, *, prepare, **kw):
        return capture_only(study, prepare_answer=lambda recorded: prepare(recorded, captured["pause"]), **kw)

    monkeypatch.setattr(journey, "_write_model_decision", capture_variant)
    chat = (
        "journey", "answer", "--study", study, "--pause", step, "--option", "adopt",
        "--read-sequence", before_chat["write_sequence"],
        "--request-id", "synthetic-captured-step",
    )
    if current["pause"]["value"]["id"] == pause["value"]["id"]:
        words = {
            "feature_availability": "uncertain", "error_metric": "metric",
            "preprocessing": "caps", "model_variant": "unpenalised",
        }[step]
        chat += ("--channel", "chat_relayed", "--words", words)
        basis, mode = "restated", "typed"
    else:
        words = pause["options"][0]["label"]
        chat += ("--channel", "chat_choice", "--value", pause["value"]["id"])
        basis, mode = "endorsed", "picked"
    receipt = command(*chat)
    assert receipt["decision"]["words"]["texts"] == [words]
    assert receipt["recorded"] == (
        f'Recorded · Synthetic step · {pause["options"][0]["description"]} · your words: "{words}" · {basis} · guided · '
        f'{mode} in the chat, relayed, not authenticated'
    )

    def no_selected_reread(*args, **kwargs):
        if kwargs.get("step", "current") != "current":
            pytest.fail("An exact typed answer replay must not read the approval again")
        return captured

    monkeypatch.setattr(journey, "read", no_selected_reread)
    repeated = command(*chat)
    assert repeated["replayed"] and repeated["recorded"] == receipt["recorded"]
    code, conflict, _ = run_json(*chat, "--value", "synthetic-other-value")
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    assert command("status", "--study", study) == before_chat


def test_criterion_reads_both_measures_from_a_native_development_comparison(development_study, monkeypatch):
    from hypotrail.ml.tabular.journey import criterion_assessment, criterion_choices

    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    _, candidate = assess(study, "linear")
    sequence = command("status", "--study", study)["write_sequence"]
    comparison = command(*compare(study, control, candidate, sequence))["comparison"]
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")

    # Re-open the kept aggregate after removing access to the synthetic export.
    status = command("status", "--study", study)
    record, = layout.comparison_records(study)
    assert record == comparison
    for measure in ("mae", "rmse"):
        criterion = criterion_choices(auto_mpg(), measure)[1]["value"]
        judged = criterion_assessment(criterion, record, configuration="linear")
        relative = record["tabular"]["relative_reductions"][measure]
        assert judged == {
            "status": "met", "result_id": record["comparison_id"],
            "gain": relative["point"], "low": relative["low"], "high": relative["high"],
            "business_met": True if measure == "mae" else None,
        }
    assert criterion_assessment(criterion, record, configuration="ebm")["status"] == "not_assessed"
    assert command("status", "--study", study) == status


@pytest.mark.parametrize(("point", "low", "high", "outcome"), [
    (0.1, 0.03, 0.35, "met"),
    (0.09, 0.03, 0.35, "not_met"),
    (0.09, -0.01, 0.35, "not_met"),
    (0.11, 0.0, 0.35, "uncertain"),
    (None, None, None, "not_assessed"),
    (0.11, 0.35, 0.1, "not_assessed"),
])
def test_criterion_state_obeys_the_old_threshold_and_interval_rule(point, low, high, outcome):
    from hypotrail.ml.tabular.journey import criterion_assessment

    record = {
        "comparison_id": "synthetic-comparison",
        "tabular": {
            "models": {"control": {"configuration": "mean_baseline"}, "candidate": {"configuration": "linear", "mae": 5}},
            "relative_reductions": {"mae": {"point": point, "low": low, "high": high}},
        },
    }
    value = {"metric": "mae_reduction", "min_share": 0.1, "business_max_error": 4.5}
    judged = criterion_assessment(value, record, configuration="linear")
    assert judged["status"] == outcome
    assert judged["business_met"] is False
    assert criterion_assessment(value, None, configuration="linear")["status"] == "not_assessed"


def _record_synthetic_choice(study, step, option_id, *, evidence=()):
    status = command("status", "--study", study)
    revision = layout.read_spec(study)["revision"]
    # Supply a typed answer from the test fixture without changing which pauses the CLI serves.
    record, replayed = decisions.decide(
        study, author="proxy", request_id=f'synthetic-{step}-{status["write_sequence"]}',
        read_sequence=status["write_sequence"],
        prepare_answer=lambda _: {
            "question": "Which synthetic value will be kept?", "option": "Synthetic choice",
            "author": "proxy", "source": "Synthetic test fixture", "cited_ids": sorted([revision, *evidence]),
            "question_id": f"journey:{step}", "option_id": option_id, "words": None,
        },
    )
    assert not replayed
    assert decisions.history(study)[-1]["applies"]
    return record


def test_legacy_untyped_decision_does_not_prevent_native_choice_reads_or_fit(development_study):
    study, _ = development_study
    revision = layout.read_spec(study)["revision"]
    identifier = "b14ce8eb-2265-44fd-833f-8e51c23c7e1f"
    record = {
        "kind": "decision", "schema_version": "decision/1", "decision_id": identifier,
        "author": "proxy", "source": "Synthetic legacy fixture", "request_id": "synthetic-legacy-fixture",
        "question": "What was selected in the fixture?", "option": "Synthetic selection",
        "cited_ids": [revision], "revision": revision, "read_sequence": 0, "write_sequence": 1,
    }
    artifacts.publish_record(study, f"decisions/000001-{identifier}.json", record, role="decision")
    assert decisions.history(study)[0]["decision_id"] == identifier
    assert decisions.history(study, question_id="journey:discover_data") == []
    selector = ("journey", "--study", study, "--part", "pause", "--step", "success_criterion", "--value", "0.2")
    assert command(*selector)["pause"]["value"]["id"] == "mae_reduction:0.2"
    before = command("status", "--study", study)
    code, reply, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "success_criterion", "--option", "adopt",
        "--value", "0.2", "--channel", "chat_choice", "--request-id", record["request_id"],
        "--read-sequence", before["write_sequence"],
    )
    assert code != 0 and reply["error"]["code"] == "REQUEST_CONFLICT"
    assert command("status", "--study", study) == before
    code, output, error = execute(study)
    assert code == 0, (output, error)


def test_native_fit_keeps_frozen_preparation_without_an_adopted_decision(development_study):
    study, _ = development_study
    assert decisions.history(study) == []
    code, result, err = execute(study)
    assert code == 0, (result, err)
    assert result["attempt"]["effective_config"]["configuration"]["declared"]["preparation"] == {
        "numeric": ["cylinders", "displacement", "horsepower", "weight"],
        "categorical": ["origin"],
        "log_transform": ["horsepower"],
        "missing_indicators": ["horsepower"],
    }


def test_native_fit_and_diagnostics_agree_on_applied_uncertain_features(development_study, monkeypatch):
    from hypotrail.ml.tabular.diagnostics import read_development

    study, _ = development_study
    _record_synthetic_choice(study, "feature_availability", 'keep:["acceleration"]')
    _, baseline = assess(study, "mean_baseline")
    fitted, linear = assess(study, "linear")
    resolved = fitted["effective_config"]["configuration"]["declared"]["preparation"]
    assert "acceleration" in resolved["numeric"]
    assert resolved["log_transform"] == ["horsepower"]
    assert resolved["missing_indicators"] == ["horsepower"]
    arguments = {"linear_assessment_id": linear["assessment_id"], "baseline_assessment_id": baseline["assessment_id"]}
    assert "acceleration" in {item["column"] for item in read_development(study, **arguments)["by_feature"]}

    _record_synthetic_choice(study, "feature_availability", "keep:[]")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    with pytest.raises(IntegrityError, match="recorded features"):
        read_development(study, **arguments)


def test_fit_refuses_a_feature_choice_outside_the_frozen_alternatives_before_export(development_study, monkeypatch):
    from hypotrail.ml.tabular import development

    study, _ = development_study
    _record_synthetic_choice(study, "feature_availability", 'keep:["mpg"]')
    current = command("status", "--study", study)["write_sequence"]

    def unexpected_read(*args):
        pytest.fail("An invalid choice must be refused before reading the development export.")

    monkeypatch.setattr(development, "read", unexpected_read)
    code, refused, _ = execute(study, sequence=current)
    assert code == 2 and refused["error"]["code"] == "WORKLOAD_DECLARATION_INVALID"
    assert command("status", "--study", study)["write_sequence"] == current


def _structural_exploration(study, analysis, *, column=None, request_id=None):
    sequence = command("status", "--study", study)["write_sequence"]
    code, result, err = explore_cli(study, analysis, sequence=sequence, column=column, request_id=request_id)
    assert code == 0, (result, err)
    return result["exploration"]["exploration_id"]


def test_preparation_preview_refuses_stale_evidence_before_body_reads(development_study, monkeypatch):
    from hypotrail.core import explorations
    from hypotrail.ml.tabular.development import PIN_ENV

    study, _ = development_study
    quality = _structural_exploration(study, "quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    _record_synthetic_choice(study, "discover_data", "continue", evidence=(quality,))
    monkeypatch.setenv(PIN_ENV, "f" * 64)

    def unexpected_body(*args, **kwargs):
        pytest.fail("Do not read stale structural evidence bodies in a current preparation preview")

    monkeypatch.setattr(explorations, "verify_body", unexpected_body)
    code, response, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "preprocessing")
    assert code != 0 and response["error"]["code"] == "ARTIFACT_INTEGRITY"


def _skew_development(export, monkeypatch):
    with export.open(newline="") as source:
        rows = list(csv.DictReader(source))
    for row, horsepower in zip(rows, [10, 12, 11, 11, 12, 100], strict=True):
        row["horsepower"] = horsepower
        row["mpg"] = 2 + 3 * math.log1p(horsepower)
    with export.open("w", newline="") as target:
        writer = csv.DictWriter(target, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, export)


def test_adopted_preparation_changes_native_fit_and_preserves_the_fixed_missing_indicator(development_study, monkeypatch):
    from hypotrail.ml.tabular import configuration
    from hypotrail.ml.tabular.diagnostics import read_development

    study, export = development_study
    _skew_development(export, monkeypatch)

    legacy, _ = assess(study, "linear")
    quality = _structural_exploration(study, "quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower")
    expected = json.loads((_REFERENCE / "08-preprocessing-pause.json").read_bytes())["summary"]["next_action"]["pause"]
    selector = ("journey", "--study", study, "--part", "pause", "--step", "preprocessing")
    pause = command(*selector)["pause"]
    assert pause["kind"] == expected["kind"] and pause["question"] == expected["question"]
    assert pause["cited_ids"] == [layout.read_spec(study)["revision"], quality, distribution]
    assert pause["value"]["id"] == "draft"
    comparison = command(*selector, "--value", "default")["pause"]
    assert comparison["value"]["id"] == "default"
    assert comparison["cited_ids"] == pause["cited_ids"]
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    sequence = command("status", "--study", study)["write_sequence"]
    code, adopted, err = execute(study, sequence=sequence, request_id="synthetic-adopted-draft")
    assert code == 0, (adopted, err)
    declared = adopted["attempt"]["effective_config"]["configuration"]["declared"]["preparation"]
    assert declared["log_transform"] == []
    assert declared["missing_indicators"] == ["horsepower"]
    assert declared["fold_preparation"]["log_transform"] == ["horsepower"]
    assert declared["fold_preparation"]["motivated_by"] == [quality]
    assert declared["fold_preparation"]["cited_explorations"] == sorted([quality, distribution])
    assert observations(study, adopted["attempt"]) == pytest.approx(observations(study, legacy))

    original_prepare = configuration.prepare_fold
    for family in ("ridge_nested_cv", "hgb"):
        splits = []

        def observe_splits(training, evaluation, *args, **kwargs):
            splits.append((len(training), len(evaluation)))
            return original_prepare(training, evaluation, *args, **kwargs)

        with monkeypatch.context() as nested:
            nested.setattr(configuration, "prepare_fold", observe_splits)
            sequence = command("status", "--study", study)["write_sequence"]
            code, nested_fit, err = execute(study, family, sequence=sequence)
        assert code == 0, (nested_fit, err)
        assert set(splits) == {(2, 1), (3, 3)} and splits.count((3, 3)) == 2

    _, baseline = assess(study, "mean_baseline")
    draft_assessment = command(
        "assess", "--study", study, "--observations", adopted["observation_set_id"],
        "--scorer", "regression_mae_v1", "--references", "tabular_dev",
        "--read-sequence", command("status", "--study", study)["write_sequence"],
    )["assessment"]
    assert read_development(
        study, linear_assessment_id=draft_assessment["assessment_id"], baseline_assessment_id=baseline["assessment_id"],
    )["unit"] == "mpg"

    _record_synthetic_choice(study, "preprocessing", "default", evidence=(quality, distribution))
    sequence = command("status", "--study", study)["write_sequence"]
    code, unchanged, err = execute(study, sequence=sequence, request_id="synthetic-default-preparation")
    assert code == 0, (unchanged, err)
    declared = unchanged["attempt"]["effective_config"]["configuration"]["declared"]["preparation"]
    assert declared["log_transform"] == declared["fold_preparation"]["log_transform"] == []
    assert declared["missing_indicators"] == ["horsepower"]
    assert observations(study, unchanged["attempt"]) != pytest.approx(observations(study, adopted["attempt"]))


def test_fit_refuses_a_preparation_that_cites_superseded_structural_evidence(development_study, monkeypatch):
    from hypotrail.ml.tabular import development

    study, _ = development_study
    quality = _structural_exploration(study, "quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    _structural_exploration(study, "quality", request_id="synthetic-newer-quality")
    sequence = command("status", "--study", study)["write_sequence"]

    def unexpected_read(*args):
        pytest.fail("A stale preparation must be refused before reading development values.")

    monkeypatch.setattr(development, "read", unexpected_read)
    code, refused, _ = execute(study, sequence=sequence)
    assert code != 0 and refused["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert command("status", "--study", study)["write_sequence"] == sequence


@pytest.mark.parametrize(("count", "mae", "shown"), [(80, 2.881, "2.88"), (75.0, 3.456, "3.46")])
def test_linear_conclusion_copy_cites_verified_final_aggregates(count, mae, shown):
    from hypotrail.ml.tabular.journey import _linear_conclusion_copy
    from hypotrail.ml.tabular.models_records import CompletedFinal

    workload = auto_mpg()
    workload["memberships"]["public_check"] = count
    opening = CompletedFinal("synthetic-opening", ("candidate", "control", "synthetic-final"), 20, "snapshot")
    comparison = {
        "comparison_id": "synthetic-final",
        "tabular": {
            "models": {"control": {"configuration": "mean_baseline"}, "candidate": {"configuration": "linear", "mae": mae}},
        },
    }
    criterion = {"metric": "mae_reduction", "min_share": 0.2}
    result = {"status": "met", "result_id": "synthetic-final", "gain": 0.4, "low": 0.1, "high": 0.6, "business_met": None}

    def render():
        return _linear_conclusion_copy(workload, "synthetic-workload", opening, criterion, result, comparison)

    restatement, option = render()
    assert "".join(segment["text"] for segment in restatement) == (
        f"You adopt the linear model: on the final test it is off by {shown} mpg on average "
        "and the criterion fixed in advance is met, with its limits."
    )
    assert "".join(segment["text"] for segment in option) == (
        f"On the {int(count)} rows of the final test, set aside before any look, the linear model is off by "
        f"{shown} mpg on average. The criterion fixed in advance is met. The study says nothing about cars "
        "more recent than these data, nor about why: weight is associated with fuel efficiency, nothing more."
    )
    error = {
        "text": shown, "record_id": "synthetic-final", "path": "tabular.models.candidate.mae",
        "value": mae, "format": "f2",
    }
    assert [item for item in restatement if "record_id" in item] == [error]
    assert [item for item in option if "record_id" in item] == [{
        "text": str(int(count)), "record_id": "synthetic-workload", "path": "memberships.public_check",
        "value": count, "format": "int",
    }, error]

    for obj, key, wrong in [
        (comparison, "comparison_id", "development-comparison"),
        (workload["memberships"], "public_check", 2.5),
        (workload["data_source"], "sha256", "different-dataset"),
        (workload, "target_unit", "km/l"),
        (workload, "target_column", "weight"),
        (criterion, "metric", "rmse_reduction"),
        (result, "status", "uncertain"),
        (result, "result_id", "development-comparison"),
        (comparison["tabular"]["models"]["candidate"], "configuration", "ridge"),
        (comparison["tabular"]["models"]["candidate"], "mae", float("nan")),
    ]:
        original = obj[key]
        obj[key] = wrong
        assert render() is None
        obj[key] = original
