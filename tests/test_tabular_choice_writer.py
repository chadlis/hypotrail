"""Scoped native Model choice writes on invented Development fits."""

import csv
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from _study_helpers import run_json, seed_variant_proxy
from test_tabular_run import authorize_export, development_study, execute

from hypotrail.core import artifacts, canonical, decisions, lock, study as layout, write_journal
from hypotrail.core.errors import HypotrailError, IntegrityError
from hypotrail.ml.tabular import comparison, development, journey, models_records, variants
from hypotrail.ml.tabular.configuration import Preparation


def test_locked_choice_projection_checks_the_owned_study_before_the_journal(tmp_path, monkeypatch):
    token = models_records.VariantEvidence(
        SimpleNamespace(study=tmp_path, spec={"domain": "regression"}), {}, (), (),
    )
    monkeypatch.setattr(layout, "read_owned_spec", lambda study: {"domain": "ranking", "partition": "held_out"})

    def no_journal(study):
        pytest.fail("The Choice projection read a protected Study's journal")

    monkeypatch.setattr(models_records, "owned_journal", no_journal)
    with pytest.raises(HypotrailError) as refused:
        models_records.choice_selection_under_lock(token, criterion_for=None)
    assert refused.value.code == "RANKING_HELD_OUT_REFUSED"


def _choice_prefix(development_study, metric, threshold):
    study, export = development_study
    spec = layout.read_spec(study)
    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    preparation = Preparation.from_workload(declaration)
    digest = canonical.sha256_hex(export.read_bytes())

    def decide(step, option, cited):
        sequence = write_journal.write_sequence(study)
        request_id = f"synthetic-{step}-{sequence}"
        answer = {
            "question_id": f"journey:{step}", "option_id": option, "question": "Synthetic question",
            "option": "Synthetic answer", "author": "proxy", "source": "Synthetic fixture", "words": None, "cited_ids": cited,
        }
        if step == "model_variant":
            return seed_variant_proxy(study, request_id, sequence, answer)
        record, _ = decisions.decide(
            study, author="proxy", request_id=request_id, read_sequence=sequence, prepare_answer=lambda _: answer,
        )
        return record

    def fit(name, request):
        code, result, err = execute(study, name, sequence=write_journal.write_sequence(study), request_id=request)
        assert code == 0 and not err, result
        return result["observation_set_id"]

    def score(observation):
        code, result, err = run_json("assess", "--study", study, "--observations", observation,
                                    "--scorer", f"regression_{metric}_v1", "--references", "tabular_dev")
        assert code == 0 and not err, result
        return result["assessment"]["assessment_id"]

    measure = decide("error_metric", metric, [spec["revision"]])
    criterion = decide("success_criterion", f"{metric}_reduction:{threshold}", [spec["revision"]])
    continuation = decide("train_eda", "continue", [spec["revision"]])
    pair = [score(fit(name, request)) for name, request in zip(
        ("mean_baseline", "linear"), models_records.model_requests(spec, continuation), strict=True,
    )]
    chosen = ("ridge_stronger", "drop_group:Engine")
    decision = decide("model_variant", variants.variant_choice_id(declaration, chosen), [spec["revision"], *pair])
    observations = [fit(name, request) for name, request in zip(chosen, models_records.variant_requests(spec, decision, chosen), strict=True)]
    assessments = [score(observation) for observation in observations]
    entries = write_journal.entries(study)
    records = models_records._recorded_models(
        study, spec, entries, continuation, development_sha256=digest, scorer_id=f"regression_{metric}_v1",
        linear_preparation=preparation.manifest(), owned_handles=True,
    )
    evidence = models_records.ModelsEvidence(
        study, spec, declaration, preparation, digest, records, continuation, f"regression_{metric}_v1", len(entries), canonical.digest(entries),
    )

    return evidence, decision, chosen, assessments, measure, criterion, decide


@pytest.mark.parametrize("metric", ["mae", "rmse"])
def test_scoped_writer_compares_only_the_next_bound_development_pair(development_study, monkeypatch, metric):
    evidence, decision, chosen, assessments, measure, criterion, _ = _choice_prefix(development_study, metric, 0.2)
    study, declaration = evidence.study, evidence.declaration
    pair = [record.ids.assessment_id for record in evidence.records]
    entries = write_journal.entries(study)
    fits = models_records.variant_fit_receipts(evidence, entries, decision, chosen)
    token = models_records.VariantEvidence(evidence, decision, chosen, fits)
    expected_diagnostics = models_records.models_diagnostics(evidence)

    def forbidden(*args, **kwargs):
        pytest.fail("The scoped Comparison used a general record inventory or artifact reader")

    for name in ("read_manifest", "find_observation_set", "assessment_records", "comparison_records"):
        monkeypatch.setattr(layout, name, forbidden)
    monkeypatch.setattr(artifacts, "read_verified", forbidden)
    monkeypatch.setattr(comparison, "_side", forbidden)

    manifest_path = study / layout.attempt_manifest_path(fits[-1].attempt_id)
    original = manifest_path.read_bytes()
    manifest = canonical.loads(original)
    effective = {**manifest["effective_config"], "partition": "public_check"}
    manifest_path.write_bytes(canonical.dumps({**manifest, "effective_config": effective, "effective_config_digest": canonical.digest(effective)}))
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(HypotrailError) as protected:
            comparison.compare_choice(study, token, pair[0], pair[1], read_sequence=len(entries))
    assert protected.value.code == "PUBLIC_CHECK_REFUSED"
    manifest_path.write_bytes(original)
    assert write_journal.entries(study) == entries

    extra_paths = []
    for name in ("ridge_nested_cv", "ridge_weaker"):
        identifier = str(uuid4())
        extra_config = {
            **manifest["effective_config"],
            "configuration": {"id": name, "declared": variants.declared_variant(declaration, name)},
        }
        extra = {**manifest, "attempt_id": identifier, "effective_config": extra_config, "effective_config_digest": canonical.digest(extra_config)}
        path = study / layout.attempt_manifest_path(identifier)
        path.parent.mkdir()
        path.write_bytes(canonical.dumps(extra))
        extra_paths.append(path)
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(IntegrityError):
            comparison.compare_choice(study, token, pair[0], pair[1], read_sequence=len(entries))
    assert write_journal.entries(study) == entries
    for path in extra_paths:
        path.unlink()
        path.parent.rmdir()

    model_attempts = [record.ids.attempt_id for record in evidence.records]
    all_candidates = list(zip((pair[1], *assessments), (model_attempts[1], *(fit.attempt_id for fit in fits)), strict=True))
    reference = models_records.read_owned_verified
    comparison_ids = []
    for candidate, attempt in all_candidates:
        with monkeypatch.context() as guard:
            guard.setattr(comparison, "_points", forbidden)
            guard.setattr(development, "_read_file", forbidden)
            assert models_records.choice_selection_evidence(token, include_diagnostics=True) is None
            for invalid in (
                token._replace(decision={**decision, "revision": "f" * 64}),
                token._replace(fits=tuple(reversed(fits))),
                token._replace(models=token.models._replace(journal_digest="f" * 64)),
            ):
                with pytest.raises(IntegrityError):
                    comparison.compare_choice(study, invalid, pair[0], candidate, read_sequence=len(entries))
            with pytest.raises(IntegrityError):
                comparison.compare_choice(study, token, candidate, pair[0], read_sequence=len(entries))
        assert write_journal.entries(study) == entries

        allowed = {"artifacts/memberships.csv"}
        for assessment_id, attempt_id in ((pair[0], model_attempts[0]), (candidate, attempt)):
            allowed.add(f"assessments/{assessment_id}/per_item.csv")
            allowed.update(f"attempts/{attempt_id}/{filename}" for filename in ("predictions.csv", "observations.csv", "references.csv"))

        def authorized(folder, ref):
            if ref["path"].endswith(".csv"):
                assert ref["path"] in allowed
            return reference(folder, ref)

        with monkeypatch.context() as guard:
            guard.setattr(models_records, "read_owned_verified", authorized)
            record = comparison.compare_choice(study, token, pair[0], candidate, read_sequence=len(entries))
        comparison_ids.append(record["comparison_id"])
        assert record["roles"] == {"control_assessment_id": pair[0], "candidate_assessment_id": candidate}
        refreshed = write_journal.entries(study)
        assert refreshed[-1]["written"] == [{"kind": "comparison", "id": record["comparison_id"]}]
        assert refreshed[:-2] == entries
        with pytest.raises(HypotrailError) as stale:
            comparison.compare_choice(study, token, pair[0], candidate, read_sequence=len(entries))
        assert stale.value.code == "STUDY_CHANGED"
        entries = refreshed
        token = token._replace(models=evidence._replace(sequence=len(entries), journal_digest=canonical.digest(entries)))
    with pytest.raises(IntegrityError):
        comparison.compare_choice(study, token, pair[0], assessments[-1], read_sequence=len(entries))
    assert write_journal.entries(study) == entries

    with lock.writer_lock(study), pytest.raises(HypotrailError) as busy:
        models_records.choice_selection_evidence(token)
    assert busy.value.code == "STUDY_LOCKED"
    record_path = study / layout.COMPARISONS_DIR / comparison_ids[-1] / "comparison.json"
    saved = record_path.read_bytes()
    changed = {**canonical.loads(saved), "right_assessment_id": pair[1]}
    record_path.write_bytes(canonical.dumps(changed))
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(IntegrityError):
            models_records.choice_selection_evidence(token)
    record_path.write_bytes(saved)
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_bootstrap", forbidden)
        result = models_records.choice_selection_evidence(token)
    assert result["comparison_ids"] == tuple(comparison_ids)
    assert result["metric"] == metric
    assert tuple(result["configurations"]) == ("linear", *chosen)
    assert result["one_se"]["pick"] == result["one_se"]["best"] == "linear"
    assert result["one_se"]["bound"] == pytest.approx(0, abs=1e-12)
    assert [row["mae"] for row in result["configurations"]["linear"]] == pytest.approx([0, 0], abs=1e-12)
    assert [row["mae"] for row in result["configurations"]["drop_group:Engine"]] == pytest.approx([6, 6])
    assert tuple(result["differences"]) == chosen
    with pytest.raises(IntegrityError):
        models_records.choice_selection_evidence(token._replace(models=evidence))
    assert write_journal.entries(study) == entries

    linear_path = study / layout.COMPARISONS_DIR / comparison_ids[0] / "comparison.json"
    linear_bytes = linear_path.read_bytes()
    path, = (study / decisions.DECISIONS_DIR).glob(f'*-{criterion["decision_id"]}.json')
    saved = path.read_bytes()
    path.write_bytes(canonical.dumps({**criterion, "cited_ids": []}))
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(IntegrityError):
            models_records.choice_selection_evidence(token, criterion_for="linear")
    path.write_bytes(saved)
    bootstrap = comparison._bootstrap
    checked = []
    def count_bootstrap(control, challenger, *args):
        checked.append(challenger["configuration"])
        return bootstrap(control, challenger, *args)
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_bootstrap", count_bootstrap)
        selection = models_records.choice_selection_evidence(token, criterion_for="linear")
        judged = selection["criterion"]
    proposal, templates = journey._model_choice_picker(selection, "fit.linear")
    capture = Path(__file__).parent / "fixtures/parity/reference-en/12-model_choice.chat.json"
    words = canonical.loads(capture.read_bytes())[4]["record"]["value"]
    assert proposal == {"restatement": words, "cited_ids": comparison_ids}
    assert templates["value"] == {"id": "fit.linear", "words": words}
    assert checked == ["linear"]
    assert judged["decision_id"] == criterion["decision_id"] and judged["measure_decision_id"] == measure["decision_id"]
    assert judged["value"]["min_share"] == 0.2
    assert judged["assessment"]["status"] == "met" and judged["assessment"]["gain"] == pytest.approx(1.0)
    assert judged["assessment"]["result_id"] == comparison_ids[0]
    changed = canonical.loads(linear_bytes)
    changed["tabular"]["relative_reductions"][metric]["low"] = -0.1
    linear_path.write_bytes(canonical.dumps(changed))
    with pytest.raises(IntegrityError):
        models_records.choice_selection_evidence(token, criterion_for="linear")
    linear_path.write_bytes(linear_bytes)
    other = models_records.choice_selection_evidence(token, criterion_for="drop_group:Engine")["criterion"]
    assert other["assessment"]["status"] == "not_met" and other["assessment"]["result_id"] == comparison_ids[-1]
    assert write_journal.entries(study) == entries

    reads = []
    convert = development.ProjectedDevelopment.cells
    def selected_cells(projected, ids, columns):
        assert set(columns) == {*evidence.preparation.numeric, *evidence.preparation.categorical, "mpg", "model_year"}
        assert ids == projected.ids
        reads.append("export")
        return convert(projected, ids, columns)
    native_points = comparison._points
    def points(folder, side, *args, **kwargs):
        reads.append(side["configuration"])
        return native_points(folder, side, *args, **kwargs)
    with monkeypatch.context() as guard:
        guard.setattr(development.ProjectedDevelopment, "cells", selected_cells)
        guard.setattr(comparison, "_points", points)
        guard.setattr(development, "read", forbidden)
        guard.setattr(models_records, "read_exposure_record", forbidden)
        diagnosed = models_records.choice_selection_evidence(token, criterion_for="linear", include_diagnostics=True)
    assert diagnosed["verified_comparison"] == {
        "comparison_id": comparison_ids[0], "tabular": canonical.loads(linear_bytes)["tabular"],
    }
    assert diagnosed["diagnostics"] == expected_diagnostics
    assert reads == ["mean_baseline", "linear", *chosen, "export"]
    assert write_journal.entries(study) == entries
    with monkeypatch.context() as guard:
        guard.setenv(development.PIN_ENV, "f" * 64)
        guard.setattr(development.ProjectedDevelopment, "cells", forbidden)
        with pytest.raises(IntegrityError, match="pin differs"):
            models_records.choice_selection_evidence(token, include_diagnostics=True)
    assert write_journal.entries(study) == entries


def test_later_criterion_reapplies_to_the_same_completed_comparisons(development_study, monkeypatch):
    study, export = development_study
    with export.open(newline="") as source:
        rows = list(csv.DictReader(source))
    for row in rows:
        row["cylinders"] = 4
        row["weight"] = (0, 1, 1, 0, 1, 2)[int(row["row_id"].removeprefix("dev-")) - 1]
    with export.open("w", newline="") as target:
        writer = csv.DictWriter(target, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, export)
    evidence, decision, chosen, assessments, measure, initial, decide = _choice_prefix(development_study, "mae", 0.1)
    entries = write_journal.entries(study)
    fits = models_records.variant_fit_receipts(evidence, entries, decision, chosen)
    token = models_records.VariantEvidence(evidence, decision, chosen, fits)
    def refresh():
        journal = write_journal.entries(study)
        return token._replace(models=evidence._replace(sequence=len(journal), journal_digest=canonical.digest(journal)))
    baseline, linear = (record.ids.assessment_id for record in evidence.records)
    comparisons = []
    for candidate in (linear, *assessments):
        current = refresh()
        record = comparison.compare_choice(study, current, baseline, candidate, read_sequence=current.models.sequence)
        comparisons.append(record["comparison_id"])
    first = models_records.choice_selection_evidence(refresh(), criterion_for=chosen[-1])
    assert first["criterion"]["decision_id"] == initial["decision_id"]
    assert first["criterion"]["assessment"]["status"] == "uncertain"
    assert 0.1 < first["criterion"]["assessment"]["gain"] < 0.2
    revised = decide("success_criterion", "mae_reduction:0.2", [evidence.spec["revision"]])
    after = write_journal.entries(study)
    current = refresh()
    def forbidden(*args, **kwargs):
        pytest.fail("Reapplying a criterion used an inventory or a write")
    with monkeypatch.context() as guard:
        for name in ("assessment_records", "comparison_records", "find_observation_set", "read_manifest"):
            guard.setattr(layout, name, forbidden)
        guard.setattr(decisions, "records", forbidden)
        guard.setattr(comparison, "compare_choice", forbidden)
        second = models_records.choice_selection_evidence(current, criterion_for=chosen[-1])
    assert second["comparison_ids"] == first["comparison_ids"] == tuple(comparisons)
    assert second["one_se"] == first["one_se"]
    linear_choice = models_records.choice_selection_evidence(current, criterion_for="linear")
    assert linear_choice["criterion"]["assessment"]["status"] == "not_met"
    assert linear_choice["criterion"]["decision_id"] == revised["decision_id"]
    proposal, templates = journey._model_choice_picker(linear_choice, "fit.linear")
    assert proposal == {"restatement": "The linear model", "cited_ids": comparisons}
    assert templates["value"] == {"id": "fit.linear", "words": "The linear model"}
    assert models_records.choice_selection_evidence(current)["comparison_ids"] == tuple(comparisons)
    assert second["criterion"]["measure_decision_id"] == measure["decision_id"]
    assert second["criterion"]["decision_id"] == revised["decision_id"]
    assert second["criterion"]["assessment"] == {**first["criterion"]["assessment"], "status": "not_met"}
    assert write_journal.entries(study) == after
    path, = (study / decisions.DECISIONS_DIR).glob(f'*-{revised["decision_id"]}.json')
    saved = path.read_bytes()
    path.write_bytes(canonical.dumps({**revised, "option_id": "rmse_reduction:0.2"}))
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(IntegrityError):
            models_records.choice_selection_evidence(current, criterion_for=chosen[-1])
    path.write_bytes(saved)
    decide("preprocessing", "default", [evidence.spec["revision"]])
    with monkeypatch.context() as guard:
        guard.setattr(comparison, "_points", forbidden)
        with pytest.raises(IntegrityError):
            models_records.choice_selection_evidence(refresh(), criterion_for=chosen[-1])
