"""Native Step 11 fit receipts on invented Development rows."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from _study_helpers import run_json, seed_variant_proxy
from test_tabular_run import development_study, execute
from hypotrail.core import artifacts, canonical, decisions, revisions, study as layout, write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.tabular import models_records, variants
from hypotrail.ml.tabular.configuration import Preparation


def test_selected_variant_fits_use_the_exact_ordered_requests_and_development_records(development_study, monkeypatch):
    study, export = development_study
    spec = layout.read_spec(study)
    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    pair = []
    model_records = []
    for configuration in ("mean_baseline", "linear"):
        code, fitted, err = execute(study, configuration, sequence=write_journal.write_sequence(study))
        assert code == 0 and not err
        code, scored, err = run_json(
            "assess", "--study", study, "--observations", fitted["observation_set_id"],
            "--scorer", "regression_mae_v1", "--references", "tabular_dev",
        )
        assert code == 0 and not err
        pair.append(scored["assessment"]["assessment_id"])
        model_records.append(SimpleNamespace(ids=SimpleNamespace(assessment_id=pair[-1]), references=scored["assessment"]["references_ref"]))

    chosen = ("ridge_stronger", "drop_group:Engine")
    decision = seed_variant_proxy(
        study, "synthetic-variant-selection", write_journal.write_sequence(study), {
            "question_id": "journey:model_variant", "option_id": variants.variant_choice_id(declaration, chosen),
            "question": "Which synthetic variants?", "option": "Synthetic ridge and drop-group",
            "author": "proxy", "source": "Synthetic test fixture", "words": None, "cited_ids": [spec["revision"], *pair],
        },
    )
    evidence = SimpleNamespace(study=study, spec=spec, declaration=declaration, records=tuple(model_records), continuation={"write_sequence": 1},
                               preparation=Preparation.from_workload(declaration), scorer_id="regression_mae_v1",
                               development_sha256=canonical.sha256_hex(export.read_bytes()))
    plan = {"value": {"rules": [{"rule": "signed_log", "column": "horsepower"}]}}
    prepared = Preparation.from_workload(declaration).with_adopted(plan, "draft", {"synthetic-quality"})
    dropped = Preparation.from_workload(declaration, dropped_group="Engine").with_adopted(plan, "draft", {"synthetic-quality"})
    assert models_records._variant_preparation(
        SimpleNamespace(preparation=prepared, declaration=declaration), {"kind": "drop_group", "group": "Engine"},
    ) == dropped
    requests = models_records.variant_requests(spec, decision, chosen)
    assert len(set(requests)) == 2 and requests != models_records.variant_requests(spec, {**decision, "decision_id": "another"}, chosen)
    anchor = write_journal.entries(study)
    def read(entries):
        paths = []
        original = models_records._open_owned
        def owned(folder, relative):
            paths.append(relative)
            assert relative.endswith(("/attempt.json", "/observation_set.json"))
            return original(folder, relative)
        def forbidden(*_args, **_kwargs):
            pytest.fail("A variant receipt was verified through a general inventory")
        with monkeypatch.context() as guard:
            guard.setattr(models_records, "_open_owned", owned)
            guard.setattr(layout, "attempt_ids", forbidden)
            guard.setattr(layout, "find_observation_set", forbidden)
            guard.setattr(layout, "assessment_records", forbidden)
            guard.setattr(layout, "comparison_records", forbidden)
            return models_records.variant_fit_receipts(evidence, entries, decision, chosen), paths

    assert read(anchor) == ((), [])
    expected = []
    for configuration, request in zip(chosen, requests, strict=True):
        code, fitted, err = execute(study, configuration, sequence=write_journal.write_sequence(study), request_id=request)
        assert code == 0 and not err
        identifier = fitted["attempt"]["attempt_id"]
        expected.append((identifier, fitted["observation_set_id"]))
        actual, opened = read(write_journal.entries(study))
        assert actual == tuple(expected)
        assert opened == [path for attempt, _ in expected for path in (
            layout.attempt_manifest_path(attempt), f"attempts/{attempt}/observation_set.json",
        )]
    journal = write_journal.entries(study)
    unrelated_begin = {"phase": "begin", "command": "run ml", "request_id": "synthetic-unrelated-fit"}
    with monkeypatch.context() as entered:
        entered.setattr(models_records, "models_diagnostics", lambda *_: pytest.fail("Reopened point data for an entered step"))
        for prefix, count in ((journal[:-2], 1), (journal, 2)):
            selection = models_records.variant_selection(evidence, [*prefix, unrelated_begin], recorded_decisions=[decision])
            assert selection["decision"]["decision_id"] == decision["decision_id"]
            assert selection["fits"] == tuple(expected[:count])
        older = {**decision, "revision": "f" * 64}
        historical = models_records.variant_selection(evidence, [*journal, unrelated_begin], recorded_decisions=[older])
        assert historical["adopted"] == () and not historical["decision_history"][0]["applies"]
        assert historical["draft"] == ()
    assert read(journal[:-1])[0] == tuple(expected[:1])
    for changed in ([*anchor, *journal[-2:], *journal[-4:-2]], [*journal, *journal[-2:]]):
        with pytest.raises(IntegrityError):
            read(changed)
    stray = [{**entry, "request_id": "synthetic-unrelated-request"} for entry in journal[-2:]]
    with pytest.raises(IntegrityError):
        read([*journal, *stray])
    duplicate = deepcopy(journal)
    duplicate[-1]["written"][1]["id"] = expected[0][1]
    with pytest.raises(IntegrityError):
        read(duplicate)

    path = study / layout.attempt_manifest_path(expected[-1][0])
    original = path.read_bytes()
    manifest = canonical.loads(original)
    effective = manifest["effective_config"]
    for key, value in (
        ("study_revision", {**revisions.identity(spec), "revision": "f" * 64}),
        ("input_digests", {**effective["input_digests"], "dataset": "0" * 64}),
        ("configuration", {**effective["configuration"], "declared": {"kind": "drop_group", "group": "Engine"}}),
    ):
        tampered = {**effective, key: value}
        path.write_bytes(canonical.dumps({**manifest, "effective_config": tampered, "effective_config_digest": canonical.digest(tampered)}))
        with pytest.raises(IntegrityError):
            read(journal)
    path.write_bytes(original)
    assert write_journal.entries(study) == journal

    evidence.scorer_id = "regression_mae_v1"
    fits = tuple(models_records.VariantFit(*fit) for fit in expected)
    def choice(entries):
        original_open = models_records._open_owned
        def receipt_only(folder, relative):
            assert relative.endswith("/assessment.json")
            return original_open(folder, relative)
        with monkeypatch.context() as guard:
            guard.setattr(models_records, "_open_owned", receipt_only)
            return models_records.variant_assessment_receipts(evidence, entries, decision, fits)

    assert choice(journal) == ()
    assessed = []
    for fit in fits:
        code, scored, err = run_json(
            "assess", "--study", study, "--observations", fit.observation_set_id,
            "--scorer", evidence.scorer_id, "--references", "tabular_dev",
        )
        assert code == 0 and not err
        entries = write_journal.entries(study)
        assert choice(entries[:-1]) == tuple(assessed)
        assessed.append(scored["assessment"]["assessment_id"])
        assert choice(entries) == tuple(assessed)
    selection = models_records.variant_selection(evidence, entries, recorded_decisions=[decision])
    assert selection["assessments"] == tuple(assessed)
    assert selection["cited_ids"] == tuple(pair)
    manifest_path = study / "assessments" / assessed[-1] / "assessment.json"
    saved = manifest_path.read_bytes()
    assessment = canonical.loads(saved)
    for field, replacement in (
        ("references_ref", model_records[1].references),
        ("study_revision", {**assessment["study_revision"], "revision": "f" * 64}),
        ("scorer", {**assessment["scorer"], "config_digest": "f" * 64}),
        ("per_item_ref", {**assessment["per_item_ref"], "path": f"assessments/{assessed[0]}/per_item.csv"}),
    ):
        manifest_path.write_bytes(canonical.dumps({**assessment, field: replacement}))
        with pytest.raises(IntegrityError):
            choice(entries)
    manifest_path.write_bytes(saved)
    points = manifest_path.with_name("per_item.csv")
    moved = points.rename(points.with_suffix(".saved"))
    points.symlink_to(moved)
    with pytest.raises(IntegrityError):
        choice(entries)
    points.unlink()
    moved.rename(points)
    assert write_journal.entries(study) == entries
    with pytest.raises(IntegrityError):
        choice([*journal, *entries[-2:]])
    with pytest.raises(IntegrityError):
        choice([*entries, *entries[-2:]])

    comparisons = []
    for candidate in (pair[1], *assessed):
        code, payload, err = run_json("compare", "--study", study, "--control", pair[0], "--candidate", candidate)
        assert code == 0 and not err
        comparisons.append(payload["comparison"]["comparison_id"])
    complete = write_journal.entries(study)

    def project(journal):
        original_open = models_records._open_owned
        def metadata_only(folder, relative):
            assert relative.endswith("/comparison.json")
            return original_open(folder, relative)
        def forbidden(*args):
            pytest.fail("Comparison projection used a general inventory or artifact reader")
        with monkeypatch.context() as guard:
            guard.setattr(models_records, "_open_owned", metadata_only)
            for name in ("attempt_ids", "assessment_records", "comparison_records", "find_observation_set"):
                guard.setattr(layout, name, forbidden)
            guard.setattr(artifacts, "read_verified", forbidden)
            return models_records.choice_comparison_receipts(evidence, journal, decision, chosen, assessed)

    for count in range(2 * len(comparisons) + 1):
        assert project(complete[:len(entries) + count]) == tuple(comparisons[:count // 2])
    assert models_records.variant_selection(evidence, complete, recorded_decisions=[decision])["comparisons"] == tuple(comparisons)

    current_choice = {"question_id": "journey:model_choice", "revision": spec["revision"], "decision_id": "synthetic-model-choice"}
    final = models_records.CompletedFinal("synthetic-opening", ("selected", "control", "comparison"),
                                          len(complete) + 3, "synthetic-snapshot")

    def replay_with_opening(found, journal, metric, comparison_end, ids, *, completed_final):
        assert found is evidence and journal is complete and metric == "mae"
        assert comparison_end == len(complete) and ids == tuple(comparisons)
        assert completed_final is final
        return {"decision_id": "revised-criterion"}, current_choice, False, None

    with monkeypatch.context() as guard:
        guard.setattr(models_records, "_choice_state", replay_with_opening)
        selection = models_records.variant_selection(
            evidence, complete, recorded_decisions=[decision, current_choice], completed_final=final,
        )
    assert selection["model_choice"] == current_choice
    assert not selection["model_choice_active"] and "completed_final" not in selection

    for journal, recorded in ((complete, [decision]), (complete[:-2], [decision, current_choice]), (complete, [])):
        with pytest.raises(IntegrityError):
            models_records.variant_selection(evidence, journal, recorded_decisions=recorded, completed_final=final)
    for malformed in ([*entries, *complete[-2:]], [*complete, *complete[-2:]]):
        with pytest.raises(IntegrityError):
            project(malformed)
    wrong_kind = deepcopy(complete)
    wrong_kind[-1]["written"][0]["kind"] = "assessment"
    with pytest.raises(IntegrityError):
        project(wrong_kind)
    record_path = study / "comparisons" / comparisons[-1] / "comparison.json"
    record = canonical.loads(record_path.read_bytes())
    for key, value in (("comparison_id", comparisons[0]), ("right_assessment_id", assessed[0]),
                       ("roles", {**record["roles"], "control_assessment_id": pair[1]})):
        record_path.write_bytes(canonical.dumps({**record, key: value}))
        with pytest.raises(IntegrityError):
            project(complete)
    record_path.write_bytes(canonical.dumps(record))
    moved = record_path.rename(record_path.with_suffix(".saved"))
    record_path.symlink_to(moved)
    with pytest.raises(IntegrityError):
        project(complete)


def test_step_11_needs_an_assessment_for_each_selected_fit():
    from hypotrail.ml.tabular import journey

    content = journey._catalog("steps")
    copy = journey._catalog("texts")["python"]["companion"]
    decisions = [
        {"question_id": f"journey:{step}", "decision_id": str(i), "option_id": "synthetic", "option": "Synthetic",
         "write_sequence": i, "level": "relayed", "applies": True}
        for i, step in enumerate((row["step"] for row in canonical.loads((journey._CONTENT / "step_order.json").read_bytes())), 1)
    ]
    selection = {"adopted": ("a", "b"), "fits": (models_records.VariantFit("aa", "oa"), models_records.VariantFit("ab", "ob"))}
    for assessments, comparisons in (
        ((), ()), (("sa",), ()), (("sa", "sb"), ()), (("sa", "sb"), ("c1",)), (("sa", "sb"), ("c1", "c2", "c3")),
    ):
        steps = journey._steps_after_data_card(
            {"decisions": decisions}, content, copy, split_result="split", criterion_ready=True,
            structural_results=["structural"], preparation_ready=True, training_results=journey.TRAIN_EXPLORATIONS,
            model_results=["base", "linear"], variant_selection={**selection, "assessments": assessments, "comparisons": comparisons},
        )
        assert steps["current"]["n"] == (12 if len(assessments) == 2 else 11)
        assert steps["list"][10]["results"] == ["aa", "ab", *assessments]
        assert steps["list"][11]["results"] == list(comparisons)


def test_consumed_final_stays_complete_after_a_later_model_choice():
    from hypotrail.ml.tabular import journey

    content = journey._catalog("steps")
    copy = journey._catalog("texts")["python"]["companion"]
    order = canonical.loads((journey._CONTENT / "step_order.json").read_bytes())
    decisions = [
        {"question_id": f"journey:{row['step']}", "decision_id": row["step"], "option_id": "synthetic",
         "option": "Synthetic", "write_sequence": index, "level": "relayed", "applies": row["step"] != "final_test"}
        for index, row in enumerate(order, 1) if row["decision"]
    ]
    original_opening = next(row for row in decisions if row["decision_id"] == "final_test")
    decisions.extend([
        {**next(row for row in decisions if row["decision_id"] == "success_criterion"),
         "decision_id": "changed-criterion", "write_sequence": 15},
        {**next(row for row in decisions if row["decision_id"] == "model_choice"),
         "decision_id": "readopted-model", "write_sequence": 16},
    ])
    status = {"decisions": decisions}
    current = {
        "adopted": ("ridge",), "fits": (models_records.VariantFit("fit", "observation"),),
        "assessments": ("ridge-assessment",), "comparisons": ("dev-linear", "dev-ridge"), "model_choice_active": True,
    }

    def project(final):
        return journey._steps_after_data_card(
            status, content, copy, split_result="split", criterion_ready=True, structural_results=["structural"],
            preparation_ready=True, training_results=journey.TRAIN_EXPLORATIONS, model_results=["base", "linear"],
            variant_selection=current, completed_final=final,
        )

    citations = ("selected-final", "baseline-final", "final-comparison")
    consumed = models_records.CompletedFinal("final_test", citations, original_opening["write_sequence"], "synthetic-digest")
    view = project(consumed)
    final, conclusion = view["list"][-2:]
    assert final["state"] == "done" and not final["reopened"]
    assert final["decision"]["decision_id"] == "final_test"
    assert conclusion["state"] == "current" and conclusion["reopened"] and conclusion["results"] == list(citations)
    assert view["current"] == {"step": "conclusion", "n": 14}
    assert original_opening["applies"] is False

    for absent in (None, consumed._replace(decision_id="another-opening")):
        unopened = project(absent)
        assert unopened["current"] == {"step": "final_test", "n": 13}
        assert unopened["list"][-1]["results"] == []

    verified_conclusion = {**next(row for row in decisions if row["decision_id"] == "conclusion"),
                           "decision_id": "current-conclusion", "write_sequence": 17}
    decisions.append(verified_conclusion)
    current["conclusion"] = verified_conclusion
    finished = project(consumed)
    assert finished["current"] is None
    assert finished["list"][-1]["decision"]["decision_id"] == "current-conclusion"
    assert finished["list"][-1]["results"] == list(citations)
    decisions[-1] = {**verified_conclusion, "decision_id": "unverified-conclusion"}
    assert project(consumed)["current"] == {"step": "conclusion", "n": 14}
    decisions.pop()
    current.pop("conclusion")

    decisions.pop()
    current["model_choice_active"] = False
    revised = project(consumed)
    assert revised["current"] == {"step": "model_choice", "n": 12}
    assert revised["list"][-2]["state"] == "done"
    assert revised["list"][-1]["reopened"]
