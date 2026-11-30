import json
from pathlib import Path

import pytest
from _study_helpers import run_json, seed_variant_proxy
from test_tabular_diagnostics import assessed_study
from test_tabular_run import development_study, execute


CURRENT = {"revision": "2" * 64, "revision_number": 2, "protocol_digest": "f" * 64}
EARLIER = {**CURRENT, "revision": "1" * 64, "revision_number": 1}
DECLARATION = {"variant_kinds": [
    "ridge_nested_cv", "ridge_stronger", "ridge_weaker", "drop_group:Body and performance", "ebm",
]}


def manifest(configuration_id, *, spec=CURRENT, status="completed", operation="execute", mode="native_ml", retry_of=None, revision=True):
    from hypotrail.core import revisions

    return {
        "kind": "attempt", "mode": mode, "operation": operation, "technical_status": status, "retry_of": retry_of,
        "effective_config": {
            "command": "run ml",
            "configuration": {"id": configuration_id, "declared": {"kind": configuration_id}},
            **({"study_revision": revisions.identity(spec)} if revision else {}),
        },
    }


@pytest.mark.parametrize(("identifier", "expected"), [
    ("ridge_nested_cv", {"kind": "ridge_nested_cv"}),
    ("ridge_stronger", {"kind": "ridge_stronger"}),
    ("ridge_weaker", {"kind": "ridge_weaker"}),
    ("drop_group:Body and performance", {"kind": "drop_group", "group": "Body and performance"}),
    ("drop_group:Unknown", None),
    ("drop_group:", None),
    ("ebm", {"kind": "ebm"}),
    ("hgb", None),
    ("ridge_unlisted", None),
])
def test_only_variants_declared_by_the_workload_are_selected(identifier, expected):
    from hypotrail.ml.tabular.variants import declared_variant

    assert declared_variant(DECLARATION, identifier) == expected


def test_selection_refuses_a_catalogue_member_the_workload_does_not_declare():
    from hypotrail.ml.tabular.variants import declared_variant

    assert declared_variant({"variant_kinds": ["ridge_nested_cv"]}, "ridge_weaker") is None


def test_variant_use_is_distinct_per_revision_and_independent_of_attempt_status():
    from hypotrail.ml.tabular.variants import used_variants

    attempts = [
        manifest("mean_baseline", revision=False),
        manifest("linear"),
        manifest("ridge_nested_cv", status="running"),
        manifest("ridge_nested_cv", status="completed", retry_of="nested-first"),
        manifest("ridge_stronger", status="failed"),
        manifest("ridge_stronger", status="interrupted", retry_of="stronger-first"),
        manifest("drop_group:Body and performance", status="completed", spec=EARLIER),
        manifest("ridge_weaker", operation="import", mode="external_unknown"),
        manifest("ridge_weaker", operation="import"),
        manifest("ridge_weaker", mode="scripted_fixture"),
        manifest("ridge_weaker", revision=False),
    ]

    assert used_variants(CURRENT, iter(attempts)) == {"ridge_nested_cv", "ridge_stronger"}
    assert used_variants(EARLIER, iter(attempts)) == {"drop_group:Body and performance"}


def test_native_variant_selection_counts_an_interrupted_attempt_after_the_next_write(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from hypotrail.core import canonical, study as layout
    from hypotrail.ml.tabular import models_records

    attempts = [manifest("ridge_stronger"), manifest("ridge_weaker"), manifest("ebm", status="running")]
    identifiers = [f"00000000-0000-4000-8000-{index:012}" for index in range(1, len(attempts) + 1)]
    for identifier, record in zip(identifiers, attempts, strict=True):
        path = tmp_path / layout.attempt_manifest_path(identifier)
        path.parent.mkdir(parents=True)
        path.write_bytes(canonical.dumps({**record, "attempt_id": identifier}))

    def read_manifest(study, identifier):
        return canonical.loads((study / layout.attempt_manifest_path(identifier)).read_bytes())

    monkeypatch.setattr(layout, "read_manifest", read_manifest)
    monkeypatch.setattr(models_records, "models_diagnostics", lambda _: {"linear_checks": {"flags": []}})
    evidence = SimpleNamespace(
        study=tmp_path, spec={**CURRENT, "domain": "regression"}, declaration=DECLARATION,
        records=tuple(SimpleNamespace(ids=SimpleNamespace(assessment_id=name)) for name in ("baseline", "linear")),
    )
    entries = [
        {"phase": "end", "command": "run ml", "written": [{"kind": "attempt", "id": identifier}]}
        for identifier in identifiers[:2]
    ] + [{"phase": "begin", "command": "run ml"}, {"phase": "end", "command": "decide", "written": []}]

    assert models_records.variant_selection(evidence, entries)["draft"] == ()


def test_repeated_variant_can_reuse_the_budget_but_a_fourth_distinct_choice_is_refused():
    from hypotrail.core.errors import InvalidInputError
    from hypotrail.ml.tabular.variants import require_variant_slot

    attempts = [
        manifest("ridge_nested_cv", status="completed"),
        manifest("ridge_stronger", status="failed"),
        manifest("ebm", status="interrupted"),
    ]
    require_variant_slot(CURRENT, iter(attempts), "ridge_stronger")
    require_variant_slot(CURRENT, iter(attempts), "linear")
    with pytest.raises(InvalidInputError) as failure:
        require_variant_slot(CURRENT, iter(attempts), "ridge_weaker")
    assert failure.value.code == "VARIANT_BUDGET_EXHAUSTED"
    assert failure.value.stage == "request"
    assert failure.value.details == {"limit": 3, "used": 3, "configuration": "ridge_weaker"}
    require_variant_slot(EARLIER, iter(attempts), "ridge_weaker")


def test_third_variant_is_admitted_with_two_distinct_predecessors():
    from hypotrail.ml.tabular.variants import require_variant_slot

    attempts = [
        manifest("ridge_nested_cv"),
        manifest("ridge_nested_cv", status="failed", retry_of="nested-first"),
        manifest("ridge_stronger", status="interrupted"),
    ]
    require_variant_slot(CURRENT, iter(attempts), "ridge_weaker")


def test_verified_native_diagnostics_draft_the_reference_pair_without_a_write(assessed_study):
    from hypotrail.core import artifacts, canonical, study as layout
    from hypotrail.ml.tabular import diagnostics, variants

    study, _, _, assessments = assessed_study
    spec = layout.read_spec(study)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    before = run_json("status", "--study", study)
    observed = diagnostics.read_development(
        study, linear_assessment_id=assessments["linear"]["assessment_id"],
        baseline_assessment_id=assessments["mean_baseline"]["assessment_id"],
    )
    assert [(flag["check"], flag["feature"]) for flag in observed["linear_checks"]["flags"]] == [
        ("nonlinearity", "horsepower"), ("nonlinearity", "weight"),
    ]
    attempts = [layout.read_manifest(study, identifier) for identifier in layout.attempt_ids(study)]
    assert variants.draft_variants(workload, spec, attempts, observed) == ("ridge_nested_cv", "ebm")
    assert run_json("status", "--study", study) == before


def test_native_variant_selection_reads_only_the_verified_development_pair(assessed_study):
    from hypotrail.core import artifacts, canonical, study as layout
    from hypotrail.ml.tabular import variants

    study, _, _, assessments = assessed_study
    spec = layout.read_spec(study)
    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    before = run_json("status", "--study", study)
    assert variants.read_selection(study, spec, declaration) == {
        "draft": ("ridge_nested_cv", "ebm"), "adopted": (), "nonlinear_features": ("horsepower", "weight"),
        "cited_ids": tuple(assessments[name]["assessment_id"] for name in ("mean_baseline", "linear")),
    }
    approved = Path(__file__).parent / "fixtures" / "parity" / "reference-en" / "12-model_variant-pause.json"
    expected = json.loads(approved.read_bytes())["summary"]["next_action"]["pause"]
    code, response, err = run_json("journey", "--study", study, "--part", "pause", "--step", "model_variant")
    assert code == 0, err
    pause = response["pause"]
    assert pause["kind"] == expected["kind"] and pause["question"] == expected["question"]
    assert pause["value"]["id"] == variants.variant_choice_id(declaration, ("ridge_nested_cv", "ebm"))
    assert pause["cited_ids"] == [
        spec["revision"], *(assessments[name]["assessment_id"] for name in ("mean_baseline", "linear")),
    ]
    assert run_json("status", "--study", study) == before


def test_variant_selection_waits_for_the_development_pair(development_study, monkeypatch):
    from hypotrail.core import artifacts, canonical, study as layout
    from hypotrail.ml.tabular import diagnostics, variants

    study, _ = development_study
    spec = layout.read_spec(study)
    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))

    def unexpected_diagnostics(*args, **kwargs):
        pytest.fail("Do not read development points without both current Assessments")

    monkeypatch.setattr(diagnostics, "read_development", unexpected_diagnostics)
    assert variants.read_selection(study, spec, declaration) == {"draft": (), "adopted": (), "cited_ids": (), "nonlinear_features": ()}


@pytest.mark.parametrize("diagnostics", [None, {}, {"linear_checks": {"flags": []}}])
def test_tuned_draft_stays_when_diagnostics_do_not_motivate_a_family(diagnostics):
    from hypotrail.ml.tabular.variants import draft_variants

    assert draft_variants(DECLARATION, CURRENT, (), diagnostics) == ("ridge_nested_cv",)


NONLINEAR = {"linear_checks": {"flags": [{"check": "nonlinearity", "feature": "weight"}]}}


def test_family_draft_counts_only_distinct_attempted_variants_of_this_revision():
    from hypotrail.ml.tabular.variants import draft_variants

    attempts = [
        manifest("ridge_stronger", status="failed"),
        manifest("ridge_stronger", status="interrupted", retry_of="stronger-first"),
        manifest("ridge_weaker", spec=EARLIER),
    ]
    assert draft_variants(DECLARATION, CURRENT, attempts, NONLINEAR) == ("ridge_nested_cv", "ebm")
    attempts.append(manifest("drop_group:Body and performance", status="running"))
    assert draft_variants(DECLARATION, CURRENT, attempts, NONLINEAR) == ("ridge_nested_cv",)


def test_draft_never_substitutes_an_undeclared_variant_or_hgb():
    from hypotrail.ml.tabular.variants import draft_variants

    assert draft_variants({"variant_kinds": ["ridge_nested_cv", "hgb"]}, CURRENT, (), NONLINEAR) == ("ridge_nested_cv",)
    assert draft_variants({"variant_kinds": ["ebm", "hgb"]}, CURRENT, (), NONLINEAR) == ()


def test_new_native_attempts_reduce_the_recommended_draft_to_tuned_alone(development_study):
    from hypotrail.core import artifacts, canonical, study as layout
    from hypotrail.ml.tabular.variants import draft_variants

    study, _ = development_study
    spec = layout.read_spec(study)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    for sequence, identifier in ((2, "ridge_stronger"), (4, "ridge_weaker")):
        code, result, stderr = execute(study, identifier, sequence=sequence)
        assert code == 0, (result, stderr)
    attempts = [layout.read_manifest(study, identifier) for identifier in layout.attempt_ids(study)]
    assert draft_variants(workload, spec, attempts, NONLINEAR) == ("ridge_nested_cv",)


def test_draft_does_not_offer_an_untried_variant_after_the_budget_is_spent(development_study):
    from hypotrail.core import artifacts, canonical, study as layout
    from hypotrail.ml.tabular.variants import draft_variants

    study, _ = development_study
    spec = layout.read_spec(study)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    attempts = [manifest(identifier, spec=spec) for identifier in ("ridge_stronger", "ridge_weaker", "hgb")]
    assert draft_variants(workload, spec, attempts, NONLINEAR) == ()
    attempts[0] = manifest("ridge_nested_cv", spec=spec)
    assert draft_variants(workload, spec, attempts, NONLINEAR) == ("ridge_nested_cv",)


def test_latest_applicable_variant_decision_supplies_the_ordered_selection(development_study):
    from hypotrail.core import artifacts, canonical, decisions, study as layout
    from hypotrail.ml.tabular.variants import applied_variants, variant_choice_id

    study, _ = development_study
    spec = layout.read_spec(study)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    assert applied_variants(workload, decisions.history(study)) == ()
    selections = [("ridge_nested_cv", "ebm"), ("hgb", "ridge_weaker")]
    for sequence, selection in zip((2, 4), selections, strict=True):
        # Supply a typed fixture answer without changing the pauses the CLI serves.
        record = seed_variant_proxy(
            study, f"synthetic-variants-{sequence}", sequence, {
                "question": "Which synthetic variants will be compared?", "option": "Synthetic variant selection",
                "author": "proxy", "source": "Synthetic test fixture", "cited_ids": [spec["revision"]],
                "question_id": "journey:model_variant", "option_id": variant_choice_id(workload, selection),
                "words": None,
            },
        )
        assert record["option_id"] == variant_choice_id(workload, selection)
    history = decisions.history(study)
    assert applied_variants(workload, history) == selections[-1]
    stale = {**history[-1], "applies": False, "write_sequence": 99, "option_id": 'variants:["ebm"]'}
    assert applied_variants(workload, [stale, *history]) == selections[-1]


@pytest.mark.parametrize("option_id", [
    None, "adopt", "variants:null", "variants:[]", "variants:[1]",
    'variants:["ebm","ebm"]', 'variants:["hgb"]', 'variants:["ebm", "ridge_nested_cv"]',
    'variants:["ridge_nested_cv","ridge_weaker","ridge_stronger","ebm"]',
])
def test_applied_variant_selection_refuses_noncanonical_or_out_of_scope_values(option_id):
    from hypotrail.ml.tabular.variants import applied_variants

    decision = {
        "question_id": "journey:model_variant", "option_id": option_id,
        "applies": True, "write_sequence": 4,
    }
    with pytest.raises(ValueError, match="declared variants"):
        applied_variants(DECLARATION, [decision])


@pytest.mark.parametrize("selection", [
    {"ridge_nested_cv", "ebm"}, {"ridge_nested_cv": True, "ebm": True}, None, "ebm",
], ids=["set", "mapping", "none", "string"])
def test_variant_choice_id_requires_an_ordered_sequence(selection):
    from hypotrail.ml.tabular.variants import variant_choice_id

    with pytest.raises(ValueError, match="ordered selection"):
        variant_choice_id(DECLARATION, selection)


def test_current_variant_pause_uses_the_verified_shape_signals_and_the_revision_budget():
    from hypotrail.core import journey as guide
    from hypotrail.ml.tabular import journey, variants

    reference = Path(__file__).parent / "fixtures" / "parity" / "reference-en"
    captured = json.loads((reference / "11-model_variant.chat.json").read_bytes())
    approved = json.loads((reference / "12-model_variant-pause.json").read_bytes())["summary"]["next_action"]["pause"]
    declaration = {**DECLARATION, "data_source": journey._AUTO_MPG_DATA_SOURCE}
    frame = {"current": {"step": "model_variant", "n": 11}, "total": 14,
             "list": [{"state": "done"}] * 10 + [{"state": "current"}] + [{"state": "upcoming"}] * 3}

    def render(features, attempts=(), recorded_questions=(), selected=None):
        flags = [{"check": "nonlinearity", "feature": feature} for feature in features]
        selection = variants.selection_from_diagnostics(
            declaration, CURRENT, attempts, {"linear_checks": {"flags": flags}}, ("baseline-evidence", "linear-evidence"),
            include_flags=True,
        )
        context, templates = journey._current_variant_pause(declaration, selection, set(recorded_questions), selected=selected)
        return guide.enrich(guide.pause(frame, CURRENT["revision"], context), templates, lambda *_: None)

    def visible(segments):
        return "".join(segment["text"] for segment in segments)

    pause = render(("horsepower", "weight"), [manifest("ebm", spec=EARLIER)])
    assert pause["position"] == {**approved["position"], "n": 11}
    assert pause["kind"] == approved["kind"] and pause["question"] == approved["question"]
    assert [opt["id"] for opt in pause["options"]] == approved["options"]
    assert {opt["id"]: opt["label"] for opt in pause["options"]} == approved["option_labels"]
    assert [opt["id"] for opt in pause["options"] if opt["recommended"]] == [approved["recommended_option"]]
    assert pause["options"][0]["description"] == approved["proposal_text"] == visible(pause["value"]["words"])
    assert visible(pause["proposal"]) == captured[1]["parts"][1]["text"]
    assert visible(pause["digest"]) + " Recommended: " + visible(pause["recommended"]["why"]) == captured[0]["parts"][1]["text"]
    assert pause["recommended"]["value_id"] == pause["value"]["id"]
    assert pause["explain"] == captured[2]["explain"]
    assert pause["cited_ids"] == [CURRENT["revision"], "baseline-evidence", "linear-evidence"]
    assert [{"code": entry["code"], "text": visible(entry["text"])} for entry in pause["limitations"]] == approved["limitations"]
    assert pause["then"] is None and pause["panel_line"] is None

    other = render(("invented feature",))
    assert "the shape of invented feature" in visible(other["recommended"]["why"])
    assert "horsepower" not in visible(other["value"]["words"])
    many = render(("one", "two", "three", "four"), recorded_questions=("journey:model_variant",))
    assert "the shape of one, two and three." in visible(many["value"]["words"])
    assert "the variant to compare" not in visible(many["limitations"][0]["text"])
    limited = render(("invented feature",), [manifest("ridge_weaker"), manifest("ridge_stronger")])
    assert [option["value"] for option in limited["choice_options"]] == [("ridge_nested_cv",)]
    assert "EBM" not in visible(limited["recommended"]["why"])
    offered, = limited["options"]
    selected = render(("invented feature",), [manifest("ridge_weaker"), manifest("ridge_stronger")], selected=offered["id"])
    assert selected["kind"] == "decision" and selected["cited_ids"] == limited["cited_ids"]
    assert visible(selected["value"]["words"]) == offered["label"] == "penalty chosen by nested cross-validation"
    assert selected["question"] == offered["label"] + "\n\nDo you adopt this decision?"
    assert selected["recommended"] == limited["recommended"]
    from hypotrail.core.errors import InvalidInputError
    with pytest.raises(InvalidInputError):
        render(("horsepower", "weight"), selected=offered["id"])
    assert render((), [manifest("ridge_weaker"), manifest("ridge_stronger"), manifest("ebm")])["kind"] == "blocked"


@pytest.mark.parametrize(("flags", "signal"), [
    ([{"check": "interaction", "feature": "model year"}], "an effect that varies with model year"),
    ([{"check": "calibration_slope", "feature": None}], "the spread of its scores (their calibration)"),
    ([
        {"check": "interaction", "feature": "model year"},
        {"check": "calibration_slope", "feature": None},
        {"check": "nonlinearity", "feature": "weight"},
    ], "the shape of weight, an effect that varies with model year and the spread of its scores (their calibration)"),
])
def test_current_variants_uses_the_legacy_signal_order_in_proposal_and_recommendation(flags, signal):
    from hypotrail.ml.tabular import journey, variants

    selection = variants.selection_from_diagnostics(
        DECLARATION, CURRENT, (), {"linear_checks": {"flags": flags}}, ("baseline-evidence", "linear-evidence"),
        include_flags=True,
    )
    assert selection["draft"] == ("ridge_nested_cv", "ebm")
    context, templates = journey._current_variant_pause(DECLARATION, selection, set())
    assert context["restatement"].endswith(f"because the diagnostics flag {signal}.")
    assert templates["value"]["words"] == context["restatement"]
    assert templates["recommended"]["why"].startswith(f"The diagnostics of the linear model flag {signal}:")


def test_native_variants_decision_binds_the_completed_models_pair_and_its_write(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from hypotrail.core import contracts, decisions, study as layout
    from hypotrail.ml.tabular import journey, models_records, variants

    pair = tuple(f"00000000-0000-4000-8000-{index:012}" for index in (1, 2))
    evidence = SimpleNamespace(
        study=tmp_path, spec={**CURRENT, "domain": "regression"}, declaration=DECLARATION, continuation={"write_sequence": 1},
        records=tuple(SimpleNamespace(ids=SimpleNamespace(assessment_id=name)) for name in pair),
    )
    entries = []
    def append(command, request, written):
        begin = {"phase": "begin", "command": command, "request_id": request}
        end = {**begin, "phase": "end", "outcome": "completed", "written": written}
        for entry in (begin, end):
            contracts.validate(entry)
        entries.extend((begin, end))

    # The ModelsEvidence producer already authenticated the two run/Assessment pairs.
    append("decide", "synthetic-continue", [{"kind": "decision", "id": "continue-id"}])
    for index, assessment in enumerate(pair):
        append("run ml", f"synthetic-model-{index}", [{"kind": "attempt", "id": f"attempt-{index}"}])
        append("assess", None, [{"kind": "assessment", "id": assessment}])

    def choice(selection, citations):
        position = len(entries) + 1
        record = {
            "kind": "decision", "schema_version": "decision/2", "revision": CURRENT["revision"],
            "decision_id": f"00000000-0000-4000-8000-{position:012}", "request_id": f"synthetic-choice-{position}",
            "question": "Which synthetic variants?", "option": "Synthetic selection", "author": "proxy",
            "source": "Synthetic fixture", "question_id": "journey:model_variant",
            "option_id": variants.variant_choice_id(DECLARATION, selection), "words": None,
            "read_sequence": position - 1, "write_sequence": position, "cited_ids": citations,
        }
        contracts.validate(record)
        append("decide", record["request_id"], [{"kind": "decision", "id": record["decision_id"]}])
        return record

    selected = ("ridge_weaker", "ridge_stronger")
    kept = choice(selected, [pair[1], CURRENT["revision"], pair[0]])
    outside = choice(("ebm",), [CURRENT["revision"], pair[0]])
    monkeypatch.setattr(models_records, "models_diagnostics", lambda _: NONLINEAR)
    def forbidden(*args, **kwargs):
        pytest.fail("The native Variants Decision read opened an unrelated inventory")
    monkeypatch.setattr(decisions, "history", forbidden)
    monkeypatch.setattr(layout, "assessment_records", forbidden)
    monkeypatch.setattr(layout, "comparison_records", forbidden)
    def project(*records, journal=entries):
        return models_records.variant_selection(evidence, journal, recorded_decisions=records)

    with monkeypatch.context() as entered:
        entered.setattr(models_records, "models_diagnostics", forbidden)
        assert project(kept)["adopted"] == selected
    result = project(kept, outside)
    from hypotrail.core import journey as guide
    def reopened(selection, previous, *, unchanged):
        recorded, applying = guide.step_decisions(selection["decision_history"])
        assert not recorded["model_variant"]["applies"]
        assert applying["model_variant"]["decision_id"] == previous["decision_id"]
        assert applying["model_variant"]["level"] is None
        assert selection["adopted"] == () and "decision" not in selection
        context, templates = journey._current_variant_pause(DECLARATION, selection, {kept["question_id"]})
        frame = {"current": {"step": "model_variant", "n": 1}, "total": 1, "list": [{"state": "current", "reopened": True}]}
        pause = guide.enrich(guide.pause(frame, CURRENT["revision"], context), templates, lambda *_: None)
        assert pause["kind"] == "decision" and pause["then"] is None
        assert [option["id"] for option in pause["options"]] == ["adopt", "change", "explain"]
        closed = "Do you confirm the variant to compare again?" if unchanged else "Do you adopt this decision?"
        assert pause["question"] == pause["value"]["words"][0]["text"] + "\n\n" + closed
        assert pause["cited_ids"] == [CURRENT["revision"], *pair]

    reopened(result, kept, unchanged=False)
    old_draft = {**kept, "option_id": variants.variant_choice_id(DECLARATION, result["draft"])}
    reopened(project(old_draft, outside), old_draft, unchanged=True)
    with monkeypatch.context() as linear:
        linear.setattr(models_records, "models_diagnostics", lambda _: {"linear_checks": {"flags": []}})
        tuned = {**kept, "option_id": variants.variant_choice_id(DECLARATION, ("ridge_nested_cv",))}
        reconfirmation = project(tuned, outside)
        reopened(reconfirmation, tuned, unchanged=True)
        from hypotrail.core.errors import InvalidInputError
        with pytest.raises(InvalidInputError) as refused:
            journey._current_variant_pause(DECLARATION, reconfirmation, {kept["question_id"]}, selected=tuned["option_id"])
        assert refused.value.code == "INVALID_ARGUMENTS"
        reopened(reconfirmation, tuned, unchanged=True)
    assert project(outside)["adopted"] == ()
    assert project({**kept, "revision": EARLIER["revision"]})["adopted"] == ()
    assert project({**kept, "cited_ids": [*kept["cited_ids"], "outside"]})["adopted"] == ()

    from hypotrail.core.errors import IntegrityError
    with pytest.raises(IntegrityError):
        project(kept, journal=[*entries[:11], {**entries[11], "outcome": "refused"}, *entries[12:]])
    with pytest.raises(IntegrityError):
        project({**kept, "option_id": 'variants:["ridge_weaker", "ridge_stronger"]'})

    # Even a canonical selection cannot spend two new places when only one remains.
    for n, name in enumerate(("ebm", "ridge_nested_cv"), start=30):
        identifier = f"00000000-0000-4000-8000-{n:012}"
        path = tmp_path / layout.attempt_manifest_path(identifier)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({**manifest(name), "attempt_id": identifier}))
    monkeypatch.setattr(layout, "read_manifest", lambda study, identifier: json.loads((study / layout.attempt_manifest_path(identifier)).read_text()))
    assert project(kept)["adopted"] == ()
    repeated = choice(("ebm", "ridge_weaker"), list(kept["cited_ids"]))
    assert project(repeated)["adopted"] == ("ebm", "ridge_weaker")
