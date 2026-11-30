"""Native Step 11 fit receipts on invented Development rows."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from _study_helpers import run_json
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
    decision, _ = decisions.decide(
        study, author="proxy", request_id="synthetic-variant-selection", read_sequence=write_journal.write_sequence(study),
        prepare_answer=lambda _: {
            "question_id": "journey:model_variant", "option_id": variants.variant_choice_id(declaration, chosen),
            "question": "Which synthetic variants?", "option": "Synthetic ridge and drop-group",
            "author": "proxy", "source": "Synthetic test fixture", "words": None, "cited_ids": [spec["revision"], *pair],
        },
    )
    evidence = SimpleNamespace(study=study, spec=spec, declaration=declaration, records=tuple(model_records), continuation={"write_sequence": 1},
                               preparation=Preparation.from_workload(declaration), development_sha256=canonical.sha256_hex(export.read_bytes()))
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
