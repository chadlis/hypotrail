"""Verify the Models prefix with real Development writers on invented data."""

from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import os
import shutil

import pytest

from _study_helpers import run_json, seed_variant_proxy
from test_final_opening_receipts import metadata as opening_metadata, uid
from test_journey_read import REFERENCE
from test_parity_walk import _adopt_drafted_preparation
from test_tabular_run import execute
from test_tabular_split_pause import _advance

from hypotrail.core import artifacts, canonical, decisions, exposure, lock, revisions, scorers, study as layout, study_write, write_journal
from hypotrail.core.errors import HypotrailError, IntegrityError, InvalidInputError
from hypotrail.ml.tabular import development, diagnostics, exploration_records, journey, models_records, variants as variant_configs
from hypotrail.ml.tabular.configuration import Preparation


def test_models_progress_recovers_the_exact_recorded_development_prefix(tmp_path, monkeypatch):
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    pin = os.environ[development.PIN_ENV]
    spec = layout.read_spec(study)
    prepared, = (row for row in decisions.records(study) if row["question_id"] == "journey:preprocessing")
    selected = exploration_records.preparation_evidence(
        study, spec, write_journal.entries(study), development_sha256=pin, distribution_columns=("horsepower",),
        marked_only=True, selected_only=True,
    )
    assert selected is not None
    code, explored, err = _advance(study, queued["write_sequence"], "synthetic-models-training")
    assert code == 0 and err == "", explored

    pause = explored["pause"]
    code, continued, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:train_eda", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--request-id", "synthetic-models-continue",
        "--read-sequence", explored["write_sequence"], "--artifact", spec["revision"],
    )
    assert code == 0 and err == "", continued
    decision = continued["decision"]
    anchor = write_journal.entries(study)
    scorer_id = "regression_mae_v1"
    requests = models_records.model_requests(spec, decision)
    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    linear_preparation = Preparation.from_study(study, spec, declaration).manifest()
    read_verified = artifacts.read_verified

    def progress(entries=None, *, source=pin, scorer=scorer_id):
        before = write_journal.entries(study)

        def metadata_only(folder, ref):
            assert ref["role"] == "observation_set"
            return read_verified(folder, ref)

        with monkeypatch.context() as shield:
            shield.setattr(artifacts, "read_verified", metadata_only)
            shield.setattr(development, "read", lambda *_args, **_kwargs: pytest.fail("Models prefix opened the export"))
            result = models_records.models_progress(
                study, spec, before if entries is None else entries, decision,
                development_sha256=source, scorer_id=scorer, linear_preparation=linear_preparation,
            )
        assert write_journal.entries(study) == before
        return result

    def bind(entries=None, *, preparation=prepared, full=False):
        before = write_journal.entries(study)

        def forbidden_scan(*_args, **_kwargs):
            pytest.fail("The Models handoff scanned an unrelated record or opened the export")

        def verified(folder, ref):
            assert ref["role"] in ("tabular_sampling", "observation_set")
            return read_verified(folder, ref)

        with monkeypatch.context() as guard:
            guard.setattr(decisions, "history", forbidden_scan)
            guard.setattr(decisions, "latest_applicable", forbidden_scan)
            guard.setattr(layout, "assessment_records", forbidden_scan)
            guard.setattr(layout, "attempt_ids", forbidden_scan)
            guard.setattr(development, "read", forbidden_scan)
            guard.setattr(artifacts, "read_verified", verified)
            result = models_records.models_evidence(
                study, spec, declaration, before if entries is None else entries, decision,
                preparation=preparation, evidence=selected, kept_uncertain=(), measure="mae",
                development_sha256=pin,
            )
        assert write_journal.entries(study) == before
        return result if full else result.progress

    assert progress() == bind() == (None, None)
    with pytest.raises(IntegrityError, match="Models"):
        bind(preparation={**prepared, "cited_ids": [spec["revision"]]})
    _, distributions = selected
    distribution_id, distribution = distributions["horsepower"]
    distribution_end = next(
        index for index, entry in enumerate(anchor) if any(item["id"] == distribution_id for item in entry.get("written", ()))
    )
    preparation_end = prepared["write_sequence"]
    assert 2 < distribution_end < preparation_end
    misplaced = deepcopy(anchor)
    misplaced[preparation_end - 1:preparation_end + 1] = anchor[distribution_end - 1:distribution_end + 1]
    misplaced[distribution_end - 1:distribution_end + 1] = anchor[preparation_end - 1:preparation_end + 1]
    with pytest.raises(IntegrityError, match="Models"):
        bind(misplaced, preparation={**prepared, "write_sequence": distribution_end})

    for wrong in (None, "synthetic-other-structure-request"):
        mismatched = deepcopy(anchor)
        for entry in mismatched[distribution_end - 1:distribution_end + 1]:
            assert entry["request_id"] == distribution["request_id"]
            entry["request_id"] = wrong
        with pytest.raises(IntegrityError, match="Models"):
            bind(mismatched)

    marked_target = deepcopy(anchor)
    marked_target[distribution_end]["written"][1]["kind"] = study_write.TARGET_LOOK
    with pytest.raises(IntegrityError, match="Models"):
        bind(marked_target)

    duplicate = deepcopy(anchor)
    duplicate[0:2] = anchor[distribution_end - 1:distribution_end + 1]
    with pytest.raises(IntegrityError, match="Models"):
        bind(duplicate)
    initial = bind(full=True)
    results = []
    for index, configuration in enumerate(("mean_baseline", "linear")):
        code, ran, err = execute(study, configuration, sequence=len(anchor) + 4 * index, request_id=requests[index])
        assert code == 0 and err == "", ran
        attempt_id = ran["attempt"]["attempt_id"]
        observations = ran["observation_set_id"]
        entries = write_journal.entries(study)
        partial = (attempt_id, observations, None)
        assert progress() == bind() == tuple([*results, partial, *([None] if index == 0 else [])])

        if index == 1:
            manifest = ran["attempt"]
            read_manifest = layout.read_manifest
            drifted = deepcopy(manifest)
            effective = drifted["effective_config"]
            effective["configuration"]["declared"]["preparation"]["numeric"] = ["horsepower"]
            drifted["effective_config_digest"] = canonical.digest(effective)
            with monkeypatch.context() as tampered:
                tampered.setattr(layout, "read_manifest", lambda folder, identifier: (
                    drifted if identifier == attempt_id else read_manifest(folder, identifier)
                ))
                with pytest.raises(IntegrityError, match="Models"):
                    progress()

            duplicate = deepcopy(entries)
            duplicate[-1]["written"][1]["id"] = results[0][1]

            def no_linear_observation(folder, ref):
                assert ref["path"] != f"attempts/{attempt_id}/observation_set.json"
                return read_verified(folder, ref)

            with monkeypatch.context() as guard:
                guard.setattr(artifacts, "read_verified", no_linear_observation)
                with pytest.raises(IntegrityError, match="Models"):
                    models_records.models_progress(
                        study, spec, duplicate, decision, development_sha256=pin, scorer_id=scorer_id,
                        linear_preparation=linear_preparation,
                    )

        if index == 0:
            with pytest.raises(IntegrityError, match="Models"):
                progress(entries[:-1])
            with pytest.raises(IntegrityError, match="Models"):
                progress(source="0" * 64)

            recorded = ran["attempt"]
            wrong_partition = {**recorded, "effective_config": {**recorded["effective_config"], "partition": "public_check"}}
            with monkeypatch.context() as shield:
                shield.setattr(layout, "read_manifest", lambda *_: wrong_partition)
                shield.setattr(artifacts, "read_verified", lambda *_: pytest.fail("Opened an artifact before refusing"))
                with pytest.raises(InvalidInputError) as caught:
                    models_records.models_progress(
                        study, spec, entries, decision, development_sha256=pin, scorer_id=scorer_id,
                        linear_preparation=linear_preparation,
                    )
                assert caught.value.code == "PUBLIC_CHECK_REFUSED"

        # The normal writer on an identical Study supplies every expected output field and byte.
        twin = tmp_path / f"ordinary-{index}"
        shutil.copytree(study, twin)
        code, scored, err = run_json(
            "assess", "--study", twin, "--observations", observations, "--scorer", scorer_id,
            "--references", "tabular_dev", "--read-sequence", len(entries),
        )
        assert code == 0 and err == "", scored

        def score(folder=study, identifier=observations, scorer=scorer_id, handoff=initial):
            return models_records.assess_model(
                folder, handoff, identifier, scorer, "tabular_dev", read_sequence=len(entries),
            )

        with monkeypatch.context() as guard:
            def forbidden(*args, **kwargs):
                pytest.fail("Models Assessment opened unrelated evidence")

            guard.setattr(layout, "find_observation_set", forbidden)
            guard.setattr(layout, "assessment_records", forbidden)
            with pytest.raises(IntegrityError, match="Models"):
                score(folder=twin)
            with pytest.raises(IntegrityError, match="Models"):
                score(identifier=attempt_id)
            with pytest.raises(IntegrityError, match="Models"):
                score(scorer="regression_rmse_v1")

            # An old receipt with the same Observation cannot certify a first Assessment.
            duplicate = deepcopy(entries)
            duplicate[1]["written"] = list(duplicate[1]["written"]) + [duplicate[-1]["written"][1]]
            duplicate_handoff = bind(duplicate[:len(anchor)], full=True)
            with monkeypatch.context() as synthetic:
                synthetic.setattr(write_journal, "entries", lambda _: duplicate)
                with pytest.raises(IntegrityError, match="Models"):
                    score(handoff=duplicate_handoff)

            if index == 1:
                # The generic writer created this real Assessment of the linear
                # Observation on the twin. Its receipt cannot satisfy the baseline slot.
                other = scored["assessment"]["assessment_id"]
                shutil.copytree(twin / "assessments" / other, study / "assessments" / other)
                misplaced = deepcopy(entries)
                misplaced[-3]["written"] = [{"kind": study_write.ASSESSMENT, "id": other}]
                with monkeypatch.context() as synthetic:
                    synthetic.setattr(write_journal, "entries", lambda _: misplaced)
                    with pytest.raises(IntegrityError, match="Models"):
                        score()

            for name in ("predictions.csv", "references.csv", "observations.csv"):
                point = study / "attempts" / attempt_id / name
                backup = point.with_suffix(".backup")
                point.rename(backup)
                point.symlink_to(backup)
                original_open = Path.open

                def refuse_alias(path, *args, **kwargs):
                    assert path not in (point, backup), "opened an aliased point before checking ownership"
                    return original_open(path, *args, **kwargs)

                try:
                    with monkeypatch.context() as synthetic:
                        synthetic.setattr(Path, "open", refuse_alias)
                        with pytest.raises(IntegrityError, match="Models"):
                            score()
                finally:
                    point.unlink()
                    backup.rename(point)
            manifest_path = study / layout.attempt_manifest_path(attempt_id)
            original_manifest = manifest_path.read_bytes()
            mismatched = canonical.loads(original_manifest)
            mismatched["output_refs"][0]["sha256"] = "0" * 64
            manifest_path.write_bytes(canonical.dumps(mismatched))
            try:
                with pytest.raises(IntegrityError, match="Models"):
                    score()
            finally:
                manifest_path.write_bytes(original_manifest)
            assert write_journal.entries(study) == entries
            record = score()
        ordinary = dict(scored["assessment"])
        def content(folder, result):
            result = dict(result)
            result.pop("recorded_at")
            result.pop("assessment_id")
            ref = result.pop("per_item_ref")
            return result, artifacts.read_verified(folder, ref), {key: val for key, val in ref.items() if key != "path"}

        assert content(study, record) == content(twin, ordinary)
        results.append((attempt_id, observations, record["assessment_id"]))
        assert progress() == tuple([*results, *([None] if index == 0 else [])])
        if index == 0:
            with pytest.raises(IntegrityError, match="Models"):
                progress(scorer="regression_rmse_v1")
            duplicate = write_journal.entries(study)
            with pytest.raises(IntegrityError, match="Models"):
                progress([*duplicate, *duplicate[-2:]])

    journal = write_journal.entries(study)
    assert journal[:len(anchor)] == anchor and len(journal) == len(anchor) + 8
    forged = deepcopy(journal)
    forged[-1]["written"] = journal[-5]["written"]
    with pytest.raises(IntegrityError, match="Models"):
        progress(forged)
    assert bind() == progress()
    baseline, linear = bind()
    assert baseline is not None and linear is not None
    verified = diagnostics.read_development(
        study, baseline_assessment_id=baseline.assessment_id, linear_assessment_id=linear.assessment_id,
    )
    assert verified["unit"] == "mpg"

    def no_inventory(*_args, **_kwargs):
        pytest.fail("Models diagnostics used a broad lookup")

    model_folders = {f"attempts/{model.attempt_id}" for model in (baseline, linear)}
    assessment_paths = {study / "assessments" / model.assessment_id / "assessment.json" for model in (baseline, linear)}
    opened_assessments = []
    export_pins = []
    original_open, read_export = Path.open, development.read

    def exact_artifact(reader):
        def read(folder, ref):
            if ref["role"] not in ("memberships", "tabular_sampling"):
                assert str(Path(ref["path"]).parent) in model_folders
            return reader(folder, ref)
        return read

    def exact_assessment(path, *args, **kwargs):
        if path.name == "assessment.json":
            assert path in assessment_paths
            opened_assessments.append(path)
        assert path.name != "per_item.csv"
        return original_open(path, *args, **kwargs)

    def pinned_export(folder, spec, declared, *, expected_digest, read_verified):
        assert expected_digest == pin
        export_pins.append(expected_digest)
        return read_export(folder, spec, declared, expected_digest=expected_digest, read_verified=read_verified)

    def bind_frozen(entries):
        return models_records.models_evidence(
            study, spec, declaration, entries, decision, preparation=prepared, evidence=selected,
            kept_uncertain=(), measure="mae", development_sha256=pin,
        )

    def diagnose(entries):
        return models_records.models_diagnostics(bind_frozen(entries))

    with monkeypatch.context() as guard:
        guard.setattr(decisions, "history", no_inventory)
        guard.setattr(decisions, "latest_applicable", no_inventory)
        guard.setattr(layout, "assessment_records", no_inventory)
        guard.setattr(layout, "attempt_ids", no_inventory)
        guard.setattr(layout, "find_assessment", no_inventory)
        guard.setattr(layout, "find_observation_set", no_inventory)
        guard.setattr(Preparation, "from_study", no_inventory)
        guard.setattr(artifacts, "read_verified", exact_artifact(read_verified))
        guard.setattr(models_records, "read_owned_verified", exact_artifact(models_records.read_owned_verified))
        guard.setattr(Path, "open", exact_assessment)
        guard.setattr(development, "read", pinned_export)
        with pytest.raises(IntegrityError, match="Models"):
            diagnose(anchor)
        assert not opened_assessments and not export_pins
        assert diagnose(journal) == verified
    assert set(opened_assessments) == assessment_paths and len(opened_assessments) == 2
    assert export_pins == [pin]

    bound = bind_frozen(journal)
    unrelated = study / "synthetic-unrelated.txt"
    unrelated.write_bytes(b"synthetic unrelated sentinel")
    frozen_inputs = {
        entry["ref"]["role"]: study / entry["ref"]["path"]
        for entry in spec["artifacts"] if entry["ref"]["role"] in ("memberships", "tabular_sampling")
    }
    for role in ("tabular_sampling", "memberships"):
        frozen = frozen_inputs[role]
        backup = frozen.with_name(f"{frozen.name}.backup")
        frozen.rename(backup)
        frozen.symlink_to(unrelated)

        def refuse_open(path, *args, **kwargs):
            assert path not in (frozen, unrelated), "Opening an aliased frozen input"
            return original_open(path, *args, **kwargs)

        try:
            with monkeypatch.context() as guard:
                guard.setattr(Path, "open", refuse_open)
                with pytest.raises(IntegrityError, match="Models"):
                    bind_frozen(journal)
                with pytest.raises(IntegrityError, match="Models"):
                    models_records.models_diagnostics(bound)
        finally:
            frozen.unlink()
            backup.rename(frozen)
    assert write_journal.entries(study) == journal


def test_models_owned_read_rejects_an_alias_substituted_at_open(tmp_path, monkeypatch):
    attempt = tmp_path / "attempts" / "synthetic"
    attempt.mkdir(parents=True)
    point = attempt / "references.csv"
    point.write_bytes(b"synthetic references")
    elsewhere = tmp_path / "unrelated"
    elsewhere.write_bytes(b"synthetic unrelated bytes")
    original_open = os.open

    def substitute(name, flags, *args, **kwargs):
        if name == point.name:
            point.unlink()
            point.symlink_to(elsewhere)
        return original_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", substitute)
    with pytest.raises(IntegrityError, match="Models"):
        models_records._owned_bytes(tmp_path, "attempts/synthetic/references.csv")
    assert point.is_symlink()


def test_models_refuses_the_unrelated_assessment_before_the_body(tmp_path, monkeypatch):
    assessment_id = "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
    observation_set_id = "b" * 8 + "-bbbb-bbbb-bbbb-" + "b" * 12
    unrelated_id = "c" * 8 + "-cccc-cccc-cccc-" + "c" * 12
    folder = tmp_path / "assessments" / assessment_id
    folder.mkdir(parents=True)
    path = folder / "assessment.json"
    prefix = {
        "assessment_id": assessment_id,
        "counts": {
            "expected": 5, "attempted": 5, "produced": 5, "scored": 5,
            "correct": None, "incorrect": None, "unscored": 0, "errored": 0,
        },
        "kind": "assessment", "limitations": ["These are development errors on out-of-fold predictions."],
        "metrics": [
            {"id": name, "value": 0.25, "unit": "mpg", "denominator": 5, "status": "scored", "reason": None,
             "direction": "descriptive" if name == "mean_residual" else "lower_is_better"}
            for name in ("mae", "rmse", "mean_residual")
        ],
        "observation_set_id": unrelated_id,
    }
    header = canonical.dumps(prefix).removesuffix(b"}") + b","
    data = header + b'"rescoring":{"changed_items":["synthetic opaque sentinel"]}}'
    path.write_bytes(data)
    opened = []
    original_open = Path.open

    class MetadataOnly(BytesIO):
        def read(self, size=-1):
            assert 0 < size <= len(header) - self.tell(), "Reading past the Observation set link"
            return super().read(size)

    def guarded_open(candidate, *args, **kwargs):
        if candidate == path:
            opened.append(candidate)
            return MetadataOnly(data)
        return original_open(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    spec = {"memberships": {}, "primary_metric": {"unit": "mpg"}}
    with pytest.raises(IntegrityError, match="Models"):
        models_records._verify_assessment(
            tmp_path, spec, assessment_id, observation_set_id, {}, scorers.get("regression_mae_v1"), 5,
        )
    assert opened == [path]


@pytest.mark.parametrize("first_fit_already_written", [False, True])
def test_native_advance_records_two_development_models_and_stops_at_variants(tmp_path, monkeypatch, first_fit_already_written):
    study, prepared = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    code, explored, err = _advance(study, prepared["write_sequence"], "synthetic-native-models-training")
    assert code == 0 and err == "", explored
    pause = explored["pause"]
    spec = layout.read_spec(study)
    code, continued, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:train_eda", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--request-id", "synthetic-native-models-continue",
        "--read-sequence", explored["write_sequence"], "--artifact", spec["revision"],
    )
    assert code == 0 and err == "", continued
    before = write_journal.entries(study)
    expected_requests = models_records.model_requests(spec, continued["decision"])

    code, stale, err = _advance(study, len(before) - 2, "synthetic-native-models-stale")
    assert code != 0 and err.startswith("STUDY_CHANGED [sequence]:") and stale["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == before
    sequence = len(before)
    commands = ["run", "assess", "run", "assess"]
    if first_fit_already_written:
        code, fitted, err = execute(study, "mean_baseline", sequence=sequence, request_id=expected_requests[0])
        assert code == 0 and err == "", fitted
        sequence += 2
        commands = commands[1:]
    folder = f"{layout.ASSESSMENTS_DIR}/fff00000-0000-4000-8000-000000000001"
    artifacts.publish_bytes(
        study, f"{folder}/assessment.json", b"Synthetic unrelated Assessment body.\n",
        media_type="application/json", role="assessment",
    )
    code, advanced, err = _advance(study, sequence, "synthetic-native-models")

    assert code == 0 and err == "", advanced
    assert [record["command"] for record in advanced["ran"]] == commands
    assert all(record["line"] for record in advanced["ran"])
    assert advanced["not_run"] == [] and advanced["write_sequence"] == len(before) + 8
    assert advanced["pause"]["id"] == "model_variant"
    assert advanced["pause"]["position"]["n"] == 11
    chat = canonical.loads(REFERENCE.with_name("10-models.chat.json").read_bytes())
    panel, = (part["text"] for part in chat[0]["parts"] if part.get("text", "").startswith(">"))
    assert advanced["panel_line"] == [{"text": panel}]
    after = write_journal.entries(study)
    assert after[:len(before)] == before
    writes = after[len(before):]
    assert [record["command"] for record in writes] == [
        study_write.RUN_ML, study_write.RUN_ML, study_write.ASSESS, study_write.ASSESS,
    ] * 2
    run_receipts = writes[1::4]
    assert [record["request_id"] for record in run_receipts] == list(expected_requests)
    for configuration, receipt in zip(("mean_baseline", "linear"), run_receipts, strict=True):
        if first_fit_already_written and configuration == "mean_baseline":
            assert receipt["request_id"] not in advanced["details_line"]
            continue
        observation_id, = (record["id"] for record in receipt["written"] if record["kind"] == "observation_set")
        assert all(word in advanced["details_line"] for word in (configuration, receipt["request_id"], observation_id))

    if first_fit_already_written:
        _check_native_tuned_adoption(tmp_path, study, spec, run_receipts[-1]["written"][0]["id"], monkeypatch)
        # Seed a historical proxy selection. The unrelated sentinel stays on disk.
        pair = [receipt["written"][0]["id"] for receipt in writes[3::4]]
        cited = [spec["revision"], *pair]
        chosen = ("ridge_weaker", "ridge_stronger")
        option_id = variant_configs.variant_choice_id({"variant_kinds": chosen}, chosen)
        kept = seed_variant_proxy(study, "synthetic-chosen-variants", len(after), {
            "question_id": "journey:model_variant", "option_id": option_id,
            "question": "Which synthetic variant?", "option": "Synthetic stronger penalty",
            "author": "proxy", "source": "Synthetic fixture", "words": None, "cited_ids": cited,
        })

        journal = write_journal.entries(study)
        bound = []
        select = models_records.variant_selection
        def capture(evidence, *args, **kwargs):
            bound.append(evidence)
            return select(evidence, *args, **kwargs)

        with monkeypatch.context() as guard:
            guard.setattr(models_records, "variant_selection", capture)
            def no_inventory(*_args, **_kwargs):
                pytest.fail("The native Variants Decision opened a generic evidence inventory")

            guard.setattr(layout, "assessment_records", no_inventory)
            guard.setattr(layout, "comparison_records", no_inventory)
            code, held, err = run_json("journey", "--study", study, "--part", "pause")
        assert code == 0 and not err
        variants = next(step for step in held["steps"]["list"] if step["step"] == "model_variant")
        assert variants["state"] == "current" and variants["results"] == []
        assert variants["decision"] == {"option_id": kept["option_id"], "decision_id": kept["decision_id"], "level": None}
        assert variants["value_words"] == kept["option"] and held["steps"]["current"]["n"] == 11
        assert held["pause"] is None
        assert [command["arguments"][1] for command in held["steps"]["current"]["work"]["commands"]] == [
            f"--config={configuration}" for configuration in chosen
        ]
        approved = canonical.loads(REFERENCE.with_name("11-model_variant.chat.json").read_bytes())
        lines = [item["text"] for item in approved[-1]["parts"] if item.get("k") == "eng"]
        choice_approved = canonical.loads(REFERENCE.with_name("12-model_choice.chat.json").read_bytes())
        comparison_line = next(item["text"] for item in choice_approved[0]["parts"] if item.get("k") == "eng")
        preview = held["steps"]["current"]["work"]
        assert preview["text"][0]["text"].splitlines() == [*lines[:2], *lines[:2], *([comparison_line] * 3)]
        assert preview["deferred_commands"] == ["assess", "assess", "compare", "compare", "compare"]
        assert write_journal.entries(study) == journal

        # A fresh Advance owns the authorized fits, Assessments and subsequent Model choice Comparisons.
        # Check its fit receipts against the ordinary writer and reject wrong slots before reading points.
        native = tmp_path / "synthetic-native-variant-fits"
        shutil.copytree(study, native)
        from hypotrail.ml.tabular import journey as tabular_journey, run as tabular_run
        token = tabular_journey.models_handoff(native, spec, layout.tabular_workload_ref(spec))
        requests = models_records.variant_requests(spec, kept, chosen)
        with monkeypatch.context() as guard:
            guard.setattr(development, "read", no_inventory)
            guard.setattr(Preparation, "from_study", no_inventory)
            with pytest.raises(IntegrityError):
                tabular_run.fit_model(native, token, chosen[1], requests[1], read_sequence=len(journal))
            with pytest.raises(IntegrityError):
                tabular_run.fit_model(native, token, chosen[0], "synthetic-wrong-request", read_sequence=len(journal))
            decision_path, = (native / decisions.DECISIONS_DIR).glob(f"*-{kept['decision_id']}.json")
            original = decision_path.read_bytes()
            decision_path.write_bytes(canonical.dumps({**kept, "cited_ids": cited[:-1]}))
            with pytest.raises(IntegrityError):
                tabular_run.fit_model(native, token, chosen[0], requests[0], read_sequence=len(journal))
            decision_path.write_bytes(original)
            # Unjournaled Attempt manifests already consume revision budget. The
            # writer must count them again after the selection was captured.
            outside_budget = {}
            manifest = layout.read_manifest(native, token.models.progress[1].attempt_id)
            for digit, configuration in enumerate(("ridge_nested_cv", "drop_group:Engine"), 1):
                identifier = f"bbbbbbbb-0000-4000-8000-{digit:012d}"
                effective = {**manifest["effective_config"], "study_revision": revisions.identity(spec),
                             "configuration": {"id": configuration, "declared": {"kind": configuration}}}
                path = native / layout.attempt_manifest_path(identifier)
                path.parent.mkdir()
                outside_budget[identifier] = canonical.dumps({
                    **manifest, "attempt_id": identifier, "request_id": f"synthetic-used-{digit}",
                    "effective_config": effective, "effective_config_digest": canonical.digest(effective),
                })
                path.write_bytes(outside_budget[identifier])
            with pytest.raises(IntegrityError):
                tabular_run.fit_model(native, token, chosen[0], requests[0], read_sequence=len(journal))
            for digit in (1, 2):
                path = native / layout.attempt_manifest_path(f"bbbbbbbb-0000-4000-8000-{digit:012d}")
                path.unlink()
                path.parent.rmdir()
        assert write_journal.entries(native) == journal
        code, advanced_variants, err = _advance(native, len(journal), "synthetic-advance-variants")
        assert code == 0 and err == "", advanced_variants
        assert [item["command"] for item in advanced_variants["ran"]] == ["run", "run", "assess", "assess", *["compare"] * 3]
        picker = advanced_variants["pause"]
        assert picker["position"]["n"] == 12 and picker["kind"] == "choice"
        assert picker["question"] == choice_approved[2]["question"]
        assert [option["label"] for option in picker["options"]] == [
            "The linear model", "The first variant · weaker regularisation",
            "The second variant · stronger regularisation", "The mean baseline",
        ]
        assert all(not option["recommended"] for option in picker["options"])
        assert advanced_variants["pause"]["then"] is None
        snapshot = write_journal.entries(native)
        proposals = {}
        for step, slot, words in (
            ("current", "fit.baseline", "Choose the mean baseline."),
            ("model_choice", "fit.baseline", "Choose the mean baseline."),
            ("current", "fit.variant", picker["options"][1]["label"]),
        ):
            code, selected, err = run_json(
                "journey", "--study", native, "--part", "pause", "--step", step, "--value", slot,
            )
            assert code == 0 and not err, selected
            assert [row["step"] for row in selected["steps"]["list"]] == ["model_choice"]
            chat = {key: selected[key] for key in ("write_sequence", "steps", "pause")}
            assert len(canonical.dumps(chat)) + len(f'Write sequence {selected["write_sequence"]}. 0 to handle.\n') <= 8000
            proposal = selected["pause"]
            assert proposal["kind"] == "decision" and proposal["cited_ids"] == picker["cited_ids"]
            assert proposal["question"] == f"{words}\n\nDo you adopt this decision?"
            assert proposal["value"] == {"id": slot, "words": [{"text": words}]}
            proposals[slot] = proposal
        assert write_journal.entries(native) == snapshot
        with monkeypatch.context() as guard:
            def no_statistics(*_args, **_kwargs):
                pytest.fail("Model choice chat preflight checked statistics before acquiring the writer lock")

            guard.setattr(models_records, "choice_selection_under_lock", no_statistics)
            answer = [
                "journey", "answer", "--study", native, "--pause", "model_choice", "--option", "adopt",
                "--request-id", "synthetic-model-choice-preflight", "--channel", "chat_choice",
            ]
            with lock.writer_lock(native):
                code, denied, _ = run_json(*answer, "--value", "fit.variant:3", "--read-sequence", len(snapshot))
            assert code != 0 and denied["error"]["code"] == "OPTION_NOT_OFFERED"
            code, stale, _ = run_json(*answer, "--value", "fit.baseline", "--read-sequence", len(snapshot) - 2)
            assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
        assert write_journal.entries(native) == snapshot
        _check_selected_model_decision(tmp_path, native, proposals["fit.baseline"], monkeypatch)
        code, linear, err = run_json("journey", "--study", native, "--part", "pause", "--value", "fit.linear")
        assert code == 0 and not err, linear
        _check_linear_conclusion_on_selected_model(tmp_path, native, spec, linear["pause"], monkeypatch)
        assert [item["line"] for item in advanced_variants["ran"][:2]] == lines[:2]
        assert advanced_variants["panel_line"] == [{"text": lines[-1]}]
        written = write_journal.entries(native)[len(journal):]
        fit_ends, assessment_ends, comparison_ends = written[1:4:2], written[5:8:2], written[9:14:2]
        assert picker["cited_ids"] == [spec["revision"], *(end["written"][0]["id"] for end in comparison_ends)]
        assert [entry["request_id"] for entry in fit_ends] == list(requests)
        assert [entry["command"] for entry in assessment_ends] == [study_write.ASSESS] * len(chosen)
        native_manifests = [layout.read_manifest(native, end["written"][0]["id"]) for end in fit_ends]
        for fit_end, assessment_end in zip(fit_ends, assessment_ends, strict=True):
            assessment = layout.find_assessment(native, assessment_end["written"][0]["id"])
            assert assessment["observation_set_id"] == fit_end["written"][1]["id"]
        candidates = [pair[1], *(entry["written"][0]["id"] for entry in assessment_ends)]
        for entry, expected_candidate in zip(comparison_ends, candidates, strict=True):
            assert entry["command"] == study_write.COMPARE
            identifier = entry["written"][0]["id"]
            record = layout.read_record(native, f"{layout.COMPARISONS_DIR}/{identifier}/comparison.json")
            assert record["left_assessment_id"] == pair[0]
            assert record["right_assessment_id"] == expected_candidate
        with monkeypatch.context() as guard:
            guard.setattr(development, "read", no_inventory)
            with pytest.raises(HypotrailError) as stale_token:
                tabular_run.fit_model(native, token, chosen[0], requests[0], read_sequence=len(journal))
        assert stale_token.value.code == "STUDY_CHANGED"
        assert write_journal.entries(native) == [*journal, *written]
        receipt_study = tmp_path / "synthetic-variant-receipts"
        shutil.copytree(study, receipt_study)
        receipt_journal = journal
        attempts = []
        requests = models_records.variant_requests(spec, kept, chosen)
        with monkeypatch.context() as fixture:
            fixture.setattr(Preparation, "from_study", lambda *_args, **_kwargs: bound[0].preparation)
            for config, request in zip(chosen, requests, strict=True):
                code, ran, err = execute(receipt_study, config, sequence=len(receipt_journal), request_id=request)
                assert code == 0 and not err, ran
                attempts.append(ran["attempt"]["attempt_id"])
                receipt_journal = write_journal.entries(receipt_study)
                with monkeypatch.context() as guard:
                    guard.setattr(layout, "assessment_records", no_inventory)
                    guard.setattr(layout, "comparison_records", no_inventory)
                    guard.setattr(models_records, "models_diagnostics", no_inventory)
                    code, progress, err = run_json("journey", "--study", receipt_study, "--part", "pause")
                assert code == 0 and not err, progress
                row = next(item for item in progress["steps"]["list"] if item["step"] == "model_variant")
                assert row["results"] == attempts
                assert row["state"] == "current"
                assert progress["steps"]["current"]["n"] == 11
                if len(attempts) == len(chosen):
                    assert progress["pause"] is None
                    assert [item["command"] for item in progress["steps"]["current"]["work"]["commands"]] == ["assess", "assess"]
                else:
                    assert progress["pause"] is None and len(progress["steps"]["current"]["work"]["commands"]) == 1
                    resume = tmp_path / "synthetic-resume-variants"
                    shutil.copytree(receipt_study, resume)
                    code, resumed, err = _advance(resume, len(receipt_journal), "synthetic-resume-variants")
                    assert code == 0 and not err
                    assert [item["command"] for item in resumed["ran"]] == ["run", "assess", "assess", *["compare"] * 3]
                    assert write_journal.entries(resume)[:len(receipt_journal)] == receipt_journal
                ordinary = ran["attempt"]
                recorded = native_manifests[len(attempts) - 1]
                assert recorded["effective_config"] == ordinary["effective_config"]
                assert [(ref["role"], ref["sha256"]) for ref in recorded["output_refs"][:-1]] == [
                    (ref["role"], ref["sha256"]) for ref in ordinary["output_refs"][:-1]
                ]
                assert write_journal.entries(receipt_study) == receipt_journal

        assessments = []
        fit_rows = [
            models_records.VariantFit(a, canonical.loads((receipt_study / f"attempts/{a}/observation_set.json").read_bytes())["observation_set_id"])
            for a in attempts
        ]
        for index, fit in enumerate(fit_rows):
            with monkeypatch.context() as guard:
                guard.setattr(models_records, "variant_selection", capture)
                code, _, err = run_json("journey", "--study", receipt_study, "--part", "pause")
                assert code == 0 and not err
            token = models_records.VariantEvidence(bound[-1], kept, chosen, tuple(fit_rows))
            sequence = write_journal.write_sequence(receipt_study)
            scorer = token.models.scorer_id
            def score(obs=fit.observation_set_id, registered=scorer, refs="tabular_dev", seq=sequence, captured=token):
                return models_records.assess_variant(receipt_study, captured, obs, registered, refs, read_sequence=seq)

            with monkeypatch.context() as guard:
                guard.setattr(models_records.assess, "read_development_observations", no_inventory)
                for args in ((fit_rows[1-index].observation_set_id,), (fit.observation_set_id, "regression_rmse_v1"),
                             (fit.observation_set_id, scorer, "other")):
                    with pytest.raises(IntegrityError):
                        score(*args)
                with pytest.raises(IntegrityError):
                    score(captured=token._replace(fits=tuple(reversed(fit_rows))))
                decision_file, = (receipt_study / decisions.DECISIONS_DIR).glob(f"*-{kept['decision_id']}.json")
                original = decision_file.read_bytes()
                decision_file.write_bytes(canonical.dumps({**kept, "cited_ids": cited[:-1]}))
                with pytest.raises(IntegrityError):
                    score()
                decision_file.write_bytes(original)
                for identifier, data in outside_budget.items():
                    path = receipt_study / layout.attempt_manifest_path(identifier)
                    path.parent.mkdir()
                    path.write_bytes(data)
                with pytest.raises(IntegrityError):
                    score()
                for identifier in outside_budget:
                    path = receipt_study / layout.attempt_manifest_path(identifier)
                    path.unlink()
                    path.parent.rmdir()
                if assessments:
                    prior = receipt_study / layout.ASSESSMENTS_DIR / assessments[0] / "assessment.json"
                    original = prior.read_bytes()
                    prior.write_bytes(canonical.dumps({**canonical.loads(original), "observation_set_id": fit.observation_set_id}))
                    with pytest.raises(IntegrityError):
                        score()
                    prior.write_bytes(original)
                with pytest.raises(HypotrailError) as stale:
                    score(seq=sequence - 1)
                assert stale.value.code == "STUDY_CHANGED"
                assert write_journal.write_sequence(receipt_study) == sequence
            with monkeypatch.context() as guard:
                guard.setattr(layout, "assessment_records", no_inventory)
                guard.setattr(layout, "comparison_records", no_inventory)
                guard.setattr(layout, "read_manifest", no_inventory)
                guard.setattr(layout, "read_spec", no_inventory)
                guard.setattr(layout, "find_observation_set", no_inventory)
                guard.setattr(artifacts, "read_verified", no_inventory)
                read = models_records.read_owned_verified
                points = []
                def owned(folder, ref):
                    assert lock.is_held(folder)
                    if ref["path"].endswith(".csv"):
                        points.append(ref["path"])
                        assert ref["path"] == "artifacts/memberships.csv" or ref["path"].startswith(f"attempts/{fit.attempt_id}/")
                    return read(folder, ref)
                guard.setattr(models_records, "read_owned_verified", owned)
                assessed = score()
            assert len(points) == 4
            assessments.append(assessed["assessment_id"])
            before_read = write_journal.entries(receipt_study)
            with monkeypatch.context() as guard:
                guard.setattr(layout, "assessment_records", no_inventory)
                guard.setattr(layout, "comparison_records", no_inventory)
                guard.setattr(models_records, "models_diagnostics", no_inventory)
                code, progress, err = run_json("journey", "--study", receipt_study, "--part", "pause")
            assert code == 0 and not err, progress
            row = progress["steps"]["list"][10]
            assert row["results"] == [*attempts, *assessments]
            assert progress["steps"]["current"]["n"] == (11 if index == 0 else 12)
            assert row["state"] == ("current" if index == 0 else "done")
            if index == 1:
                assert progress["pause"] is None
                assert [item["command"] for item in progress["steps"]["current"]["work"]["commands"]] == ["compare"] * 3
                assert row["panel_line"] == [{"text": lines[-1]}]
            else:
                assert progress["pause"] is None
                assert [item["command"] for item in progress["steps"]["current"]["work"]["commands"]] == ["assess"]
            assert write_journal.entries(receipt_study) == before_read

        seed_variant_proxy(study, "synthetic-outside-variants", len(journal), {
            "question_id": kept["question_id"], "option_id": kept["option_id"], "question": kept["question"],
            "option": "Synthetic outside selection", "author": "proxy", "source": "Synthetic fixture",
            "words": None, "cited_ids": cited[:-1],
        })
        snapshot = write_journal.entries(study)
        with monkeypatch.context() as guard:
            guard.setattr(layout, "assessment_records", no_inventory)
            guard.setattr(layout, "comparison_records", no_inventory)
            guard.setattr(models_records, "models_diagnostics", lambda _: {
                "linear_checks": {"flags": [{"check": "nonlinearity", "feature": "synthetic-shape"}]},
            })
            code, refreshed, err = run_json("journey", "--study", study, "--part", "pause")
        assert code == 0 and not err
        row = next(step for step in refreshed["steps"]["list"] if step["step"] == "model_variant")
        assert row["state"] == "current" and row["reopened"] and row["decision"] == variants["decision"]
        assert row["value_words"] == kept["option"] and row["results"] == []
        assert refreshed["pause"]["kind"] == "decision" and refreshed["pause"]["question"].endswith("Do you adopt this decision?")
        assert refreshed["pause"]["then"] is None and "work" not in refreshed["steps"]["current"]
        assert write_journal.entries(study) == snapshot
        proposal = refreshed["pause"]
        adopt, = (entry for entry in proposal["options"] if entry["id"] == "adopt")
        option_id = proposal["value"]["id"]
        answer = {
            "question_id": "journey:model_variant", "option_id": option_id,
            "question": proposal["question"], "option": adopt["label"], "author": "proxy",
            "source": "Synthetic fixture", "words": None, "cited_ids": sorted(cited),
        }
        arguments = [
            "decide", "--study", study, "--author", "proxy", "--source", answer["source"],
            "--question-id", answer["question_id"], "--option-id", option_id,
            "--question", answer["question"], "--option", answer["option"],
            "--request-id", "synthetic-verified-variant-proposal",
        ]
        with monkeypatch.context() as guard:
            guard.setattr(models_records, "models_diagnostics", lambda _: {
                "linear_checks": {"flags": [{"check": "nonlinearity", "feature": "synthetic-shape"}]},
            })
            guard.setattr(decisions, "held_ids", no_inventory)
            guard.setattr(layout, "assessment_records", no_inventory)
            guard.setattr(layout, "comparison_records", no_inventory)
            with pytest.raises(InvalidInputError):
                decisions.decide(
                    study, author="proxy", request_id="synthetic-bypassed-variant",
                    read_sequence=len(snapshot), prepare_answer=lambda _: answer,
                )
            with pytest.raises(InvalidInputError):
                decisions.decide(
                    study, author="proxy", request_id="synthetic-revision-only-variant",
                    read_sequence=len(snapshot), prepare_answer=lambda _: {**answer, "cited_ids": [spec["revision"]]},
                )
            cite = [argument for identifier in cited for argument in ("--artifact", identifier)]
            code, wrong, _ = run_json(*arguments, "--read-sequence", len(snapshot), *cite[:-2])
            assert code != 0 and wrong["error"]["code"] == "INVALID_ARGUMENTS"
            with monkeypatch.context() as display:
                native_read = journey.read

                def incomplete_display(*args, **kwargs):
                    view = native_read(*args, **kwargs)
                    return {**view, "pause": {**view["pause"], "cited_ids": cited[:-1]}}

                display.setattr(journey, "read", incomplete_display)
                code, incomplete, _ = run_json(*arguments, "--read-sequence", len(snapshot), *cite[:-2])
                assert code != 0 and incomplete["error"]["code"] == "INVALID_ARGUMENTS"
            code, stale, _ = run_json(*arguments, "--read-sequence", len(snapshot) - 2, *cite)
            assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
            assert write_journal.entries(study) == snapshot
            code, accepted, err = run_json(*arguments, "--read-sequence", len(snapshot), *cite)
            assert code == 0 and not err, accepted
            assert accepted["decision"]["cited_ids"] == sorted(cited)
            code, replay, err = run_json(*arguments, "--read-sequence", len(snapshot), *cite)
            assert code == 0 and not err and replay["replayed"] and replay["decision"] == accepted["decision"]
            code, conflict, _ = run_json(*arguments, "--option", "Another answer", "--read-sequence", len(snapshot), *cite)
            assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
            assert len(write_journal.entries(study)) == len(snapshot) + 2
        return
    with pytest.raises(SystemExit), lock.writer_lock(study), write_journal.writing(
        study, study_write.RUN_ML, "synthetic-interrupted-variant", has_attempt=True,
    ) as write:
        write.begin()
        raise SystemExit("Synthetic interruption")
    def no_proposal_without_known_budget(_evidence):
        pytest.fail("Variants started diagnostics before the interrupted writer's budget was known")

    with monkeypatch.context() as guard:
        guard.setattr(models_records, "models_diagnostics", no_proposal_without_known_budget)
        code, pending, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "", pending
    assert pending["pause"]["id"] == "model_variant"
    assert pending["pause"]["kind"] == "blocked" and pending["pause"]["options"] == []


def _check_selected_model_decision(tmp_path, native, proposal, monkeypatch):
    def no_inventory(*args, **kwargs):
        pytest.fail("Model choice used an inventory, a nested lock, or reopened the proposal on replay")

    snapshot = write_journal.entries(native)
    choice_study = tmp_path / "synthetic-selected-model-decision"
    shutil.copytree(native, choice_study)
    decide = (
        "decide", "--study", choice_study, "--author", "proxy", "--source", "Synthetic fixture",
        "--question-id", "journey:model_choice", "--option-id", "fit.baseline",
        "--question", proposal["question"], "--option", proposal["options"][0]["label"],
        "--read-sequence", len(snapshot), "--request-id", "synthetic-selected-model-choice",
    )
    citations = tuple(arg for cited in proposal["cited_ids"] for arg in ("--artifact", cited))
    code, refused, _ = run_json(*decide, *citations[:-2])
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.entries(choice_study) == snapshot
    with monkeypatch.context() as guard:
        guard.setattr(lock, "reader_lock", no_inventory)
        guard.setattr(layout, "assessment_records", no_inventory)
        guard.setattr(layout, "comparison_records", no_inventory)
        code, wrong_step, _ = run_json(*decide, *citations, "--question-id", "journey:model_variant")
        assert code != 0 and "current journey step" in wrong_step["error"]["message"]
        code, receipt, err = run_json(*decide, *citations)
    assert code == 0 and not err, receipt
    assert receipt["decision"]["author"] == "proxy"
    assert receipt["decision"]["cited_ids"] == sorted(proposal["cited_ids"])
    code, refreshed, err = run_json("journey", "--study", choice_study, "--part", "pause")
    assert code == 0 and not err, refreshed
    assert refreshed["pause"]["id"] == "final_test" and refreshed["pause"]["kind"] == "blocked"
    preview = refreshed["pause"]
    assert preview["cited_ids"] == [receipt["decision"]["revision"], receipt["decision"]["decision_id"]]
    assert preview["question"] is None and preview["options"] == [] and preview["choice_options"] == []
    assert preview["proposal"] is None and preview["value"] is None and preview["then"] is None
    assert preview["delegable"] is False
    assert preview["recommended"] is None
    count, = (segment for segment in preview["digest"] if "path" in segment)
    spec = layout.read_spec(choice_study)
    workload = layout.tabular_workload_ref(spec)
    declaration = canonical.loads(artifacts.read_verified(choice_study, workload))
    workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
    assert count["path"] == "memberships.public_check" and count["record_id"] == workload_id
    assert count["value"] == declaration["memberships"]["public_check"]
    _check_completed_path(choice_study, spec, workload, receipt["decision"], monkeypatch)
    assert "".join(segment["text"] for segment in preview["digest"]) == (
        "Holdout (final test): rows sealed since the start. Opened once, it measures the chosen configuration "
        "on rows no choice used; it is the study's only independent evidence. After the opening, any change "
        "is reported as made after the final test. Recommended: This is the configuration you chose; "
        f"the holdout (final test) measures it once. It holds {count['text']} rows."
    )
    with monkeypatch.context() as guard:
        guard.setattr(journey, "_current_model_offer", no_inventory)
        code, replay, err = run_json(*decide, *citations)
    assert code == 0 and not err and replay["replayed"] and replay["decision"] == receipt["decision"]
    assert len(write_journal.entries(choice_study)) == len(snapshot) + 2

    # The ordinary unflagged Decision inventories Assessments before it checks the current pause.
    shutil.rmtree(choice_study / layout.ASSESSMENTS_DIR / "fff00000-0000-4000-8000-000000000001")
    code, reviewed, err = run_json("journey", "--study", choice_study, "--step", "success_criterion", "--value", "0.2", "--part", "pause")
    assert code == 0 and not err, reviewed
    criterion = reviewed["pause"]
    revise = (
        "decide", "--study", choice_study, "--author", "proxy", "--source", "Synthetic fixture",
        "--question-id", "journey:success_criterion", "--option-id", criterion["value"]["id"],
        "--question", criterion["question"], "--option", criterion["options"][0]["label"],
        "--artifact", proposal["cited_ids"][0], "--read-sequence", len(snapshot) + 2, "--request-id", "synthetic-revised-criterion",
    )
    code, denied, _ = run_json(*revise)
    assert code != 0 and denied["error"]["code"] == "INVALID_ARGUMENTS"
    explicit = (*revise, "--review-step", "success_criterion")
    before_review = write_journal.entries(choice_study)
    for step in ("error_metric", "success_criterion"):
        prior, = (row for row in models_records.owned_decisions(choice_study) if row.get("question_id") == f"journey:{step}")
        prior_path, = (choice_study / decisions.DECISIONS_DIR).glob(f'*-{prior["decision_id"]}.json')
        original = prior_path.read_bytes()
        prior_path.write_bytes(canonical.dumps({**prior, "question": "Changed synthetic proposal"}))
        code, refused, _ = run_json(*explicit)
        assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"
        assert write_journal.entries(choice_study) == before_review
        prior_path.write_bytes(original)
    for overrides, expected in (
        (("--question-id", "journey:split"), "INVALID_ARGUMENTS"),
        (("--option-id", "rmse_reduction:0.2"), "INVALID_ARGUMENTS"),
        (("--question", "Synthetic mismatched threshold"), "INVALID_ARGUMENTS"),
        (("--artifact", proposal["cited_ids"][1]), "INVALID_ARGUMENTS"),
        (("--read-sequence", len(snapshot)), "STUDY_CHANGED"),
    ):
        code, refused, _ = run_json(*explicit, *overrides)
        assert code != 0 and refused["error"]["code"] == expected
        assert write_journal.entries(choice_study) == before_review
    with monkeypatch.context() as guard:
        guard.setattr(layout, "assessment_records", no_inventory)
        guard.setattr(layout, "comparison_records", no_inventory)
        guard.setattr(development, "read", no_inventory)
        guard.setattr(journey, "read", no_inventory)
        code, revised, err = run_json(*explicit)
    assert code == 0 and not err, revised
    assert revised["decision"]["option_id"] == "mae_reduction:0.2" and revised["decision"]["author"] == "proxy"
    code, replay, err = run_json(*explicit)
    assert code == 0 and not err and replay["replayed"] and replay["decision"] == revised["decision"]
    code, conflict, _ = run_json(*explicit, "--option", "Synthetic changed text")
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    code, reopened, err = run_json("journey", "--study", choice_study, "--part", "pause")
    assert code == 0 and not err, reopened
    assert reopened["pause"]["id"] == "model_choice" and reopened["pause"]["kind"] == "choice"
    assert reopened["pause"]["cited_ids"] == proposal["cited_ids"]
    code, path, err = run_json("journey", "--study", choice_study, "--part", "path")
    assert code == 0 and not err, path
    reopened_rows = [row for row in path["steps"]["list"] if row["reopened"]]
    assert [row["step"] for row in reopened_rows] == ["model_choice"]
    prior, = reopened_rows
    assert prior["state"] == "current" and prior["results"] == proposal["cited_ids"][1:]
    assert prior["decision"] == {"decision_id": receipt["decision"]["decision_id"], "option_id": "fit.baseline", "level": None}
    assert prior["value_words"] == receipt["decision"]["option"]
    code, later, err = run_json(*decide, *citations, "--read-sequence", len(snapshot) + 4, "--request-id", "synthetic-readoption")
    assert code == 0 and not err and not later["replayed"], later
    code, held, err = run_json("journey", "--study", choice_study, "--part", "pause")
    assert code == 0 and not err and held["pause"]["id"] == "final_test" and held["pause"]["kind"] == "blocked"
    assert held["pause"]["cited_ids"] == [later["decision"]["revision"], later["decision"]["decision_id"]]
    model_choice = next(row for row in held["steps"]["list"] if row["step"] == "model_choice")
    assert model_choice["decision"]["decision_id"] == later["decision"]["decision_id"]
    assert model_choice["state"] == "done" and not any(row["reopened"] for row in held["steps"]["list"])
    assert model_choice["results"] == prior["results"]
    assert [entry["command"] for entry in write_journal.entries(choice_study)[len(snapshot):]] == [study_write.DECIDE] * 6



def _check_linear_conclusion_on_selected_model(tmp_path, native, spec, proposal, monkeypatch):
    with lock.writer_lock(native), pytest.raises(InvalidInputError, match="final-test opening proposal is unavailable"):
        journey.opening_preview_under_lock(native, write_journal.write_sequence(native))
    study = tmp_path / "synthetic-linear-conclusion"
    shutil.copytree(native, study)
    code, accepted, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic fixture",
        "--question-id", "journey:model_choice", "--option-id", "fit.linear",
        "--question", proposal["question"], "--option", proposal["options"][0]["label"],
        "--read-sequence", write_journal.write_sequence(study), "--request-id", "synthetic-linear-choice",
        *(argument for item in proposal["cited_ids"] for argument in ("--artifact", item)),
    )
    assert code == 0 and not err, accepted
    workload = layout.tabular_workload_ref(spec)
    journal = write_journal.entries(study)
    criterion, = (row for row in decisions.records(study) if row["question_id"] == "journey:success_criterion")
    with lock.reader_lock(study):
        preview = journey.opening_preview_under_lock(study, len(journal))
        historic = canonical.loads(REFERENCE.with_name("13-final_test.chat.json").read_bytes())[3]
        assert preview.restatement == historic["record"]["value"]
        assert preview.question == historic["question"]
        assert preview.choice.option_id == '{"model":"fit.linear","rule":null}'
        assert preview.choice.configuration == "linear"
        assert preview.cited_ids == tuple(sorted([spec["revision"], accepted["decision"]["decision_id"], criterion["decision_id"]]))
        assert preview.read_sequence == len(journal)
        assert preview.snapshot_digest == canonical.digest([spec["study_id"], journal])
        source = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
        assert (preview.sealed_rows.value, preview.sealed_rows.record_id, preview.sealed_rows.path) == (
            1, source, "memberships.public_check",
        )
        with pytest.raises(HypotrailError) as stale:
            journey.opening_preview_under_lock(study, len(journal) - 2)
        assert stale.value.code == "STUDY_CHANGED"
        with monkeypatch.context() as guard:
            verified = models_records.verified_decision_index(study, journal)
            guard.setattr(models_records, "verified_decision_index", lambda *_: {
                **verified, "synthetic-prior-opening": {"question_id": "journey:final_test"},
            })
            with pytest.raises(InvalidInputError, match="final-test opening proposal is unavailable"):
                journey.opening_preview_under_lock(study, len(journal))
    assert write_journal.entries(study) == journal
    _check_completed_path(study, spec, workload, accepted["decision"], monkeypatch)


def _write_synthetic_final_metadata(study, spec, journal, records, opening, criterion_id):
    from hypotrail.ml.tabular.final_opening import OpeningChoice, opening_fit_requests

    model = next(record for record in records.values() if record["question_id"] == "journey:model_choice")
    choice = OpeningChoice(opening["option_id"], "linear", spec["revision"], model["decision_id"], criterion_id)
    anchor = {"command": study_write.DECIDE, "request_id": opening["request_id"]}
    prefix = [*journal, dict(anchor, phase=write_journal.BEGIN), dict(
        anchor, phase=write_journal.END, outcome=write_journal.COMPLETED,
        written=[{"kind": study_write.DECISION, "id": opening["decision_id"]}],
    )]
    requests = opening_fit_requests(
        choice=choice, confirmed_opening=opening, records=[*records.values(), opening],
        journal=prefix, exposures=[], read_sequence=len(prefix),
    )
    assert requests is not None
    writes, exposures = opening_metadata()
    for index, row in enumerate(writes[:4]):
        row["request_id"] = requests[index // 2]
    for index, row in enumerate([*prefix[len(journal):], *writes], len(journal) + 1):
        (study / write_journal.JOURNAL_DIR / f"{index:06d}.json").write_bytes(canonical.dumps(row))
    exposures_path = study / exposure.JOURNAL_DIR
    exposures_path.mkdir()
    for index, row in enumerate(exposures, 1):
        (exposures_path / f'{index:06d}-{row["entry_id"]}.json').write_bytes(canonical.dumps(row))
    revision_number = spec.get("revision_number", 1)
    frozen = study / exposure.freeze_path(revision_number)
    frozen.parent.mkdir(parents=True, exist_ok=True)
    frozen.write_bytes(canonical.dumps({
        "kind": "freeze", "schema_version": "freeze/1", "freeze_id": uid(5), "study_id": spec["study_id"],
        "revision_number": revision_number, "protocol_digest": spec["protocol_digest"],
        "dataset_source": "study_copy", "configuration_digests": {},
        "environment": {"python": "3.13", "dependency_lock_sha256": None},
        "code": {"revision": "a" * 40, "dirty": False}, "recorded_at": "2026-01-01T00:00:00Z",
    }))
    folder = f"{layout.COMPARISONS_DIR}/{uid(11)}"
    comparison = study / folder / "comparison.json"
    comparison.parent.mkdir()
    bounds = {"low": 0.4, "high": 0.7}
    models = {
        role: {"configuration": config, "mae": mae, "rmse": 4.0, "mean_residual": 0.0,
               "intervals": {"mae": bounds, "rmse": bounds}}
        for role, config, mae in (("control", "mean_baseline", 6.55), ("candidate", "linear", 2.881))
    }
    pairs = {metric: {"point": 0.56, **bounds} for metric in ("mae", "rmse")}
    manifest = canonical.dumps({
        "kind": "comparison", "schema_version": "comparison/1", "comparison_id": uid(11),
        "left_assessment_id": uid(9), "right_assessment_id": uid(7),
        "roles": {"control_assessment_id": uid(9), "candidate_assessment_id": uid(7)},
        "comparability": {"status": "compatible", "checks": []}, "coverage": {}, "limitations": [],
        "population_ref": {"path": f"{folder}/population.json", "sha256": "a" * 64, "size_bytes": 1,
                           "media_type": "application/json", "role": "comparison_population"},
        "paired_deltas_ref": None,
        "tabular": {
            "models": models, "differences": pairs, "relative_reductions": pairs, "level": 0.95, "seed": 42,
            "replicates": 10, "method": "paired percentile bootstrap over validation rows",
        },
    })
    comparison.write_bytes(manifest)
    return choice, comparison, manifest, [*prefix, *writes]


def _check_completed_path(study, spec, workload, model_choice, monkeypatch):
    prior_journal = write_journal.entries(study)
    records = models_records.verified_decision_index(study, prior_journal)
    criterion = max(
        (row for row in records.values() if row["question_id"] == "journey:success_criterion"),
        key=lambda row: row["write_sequence"],
    )
    opening_id = "eeeeeeee-0000-4000-8000-000000000001"
    opening = {
        **model_choice, "decision_id": opening_id, "author": "human", "source": None,
        "question_id": "journey:final_test",
        "option_id": canonical.dumps({"model": model_choice["option_id"], "rule": None}).decode(),
        "option": "Synthetic opening", "read_sequence": len(prior_journal), "write_sequence": len(prior_journal) + 1,
        "request_id": "synthetic-final-confirmation",
        "cited_ids": sorted([spec["revision"], criterion["decision_id"], model_choice["decision_id"]]),
    }
    linear = model_choice["option_id"] == "fit.linear"
    journal = prior_journal
    if linear:
        choice, comparison, manifest, journal = _write_synthetic_final_metadata(
            study, spec, prior_journal, records, opening, criterion["decision_id"],
        )
        citations = (uid(7), uid(9), uid(11))
    else:
        citations = ("synthetic-selected-assessment", "synthetic-control-assessment", "synthetic-final-comparison")
    final = models_records.CompletedFinal(
        opening_id, citations, opening["write_sequence"], canonical.digest([spec["study_id"], journal]),
    )
    replay = models_records._choice_state
    split = journey.current_split
    preparation_evidence = journey.preparation_evidence
    superseded = False
    verified_conclusion = None

    def selected_split(*args, **kwargs):
        assert kwargs["selected_only"]
        return split(*args, **kwargs)

    def selected_preparation_evidence(*args, **kwargs):
        assert kwargs["selected_only"]
        return preparation_evidence(*args, **kwargs)

    def observed_replay(evidence, entries, metric, comparison_end, comparisons, *, completed_final):
        assert completed_final is final
        assert entries == journal
        criterion, choice, active, conclusion = replay(evidence, prior_journal, metric, comparison_end, comparisons)
        return criterion, choice, active and not superseded, verified_conclusion or conclusion

    with monkeypatch.context() as guard:
        guard.setattr(models_records, "verified_decision_index", lambda study, entries: {**records, opening_id: opening})
        guard.setattr(models_records, "_choice_state", observed_replay)
        guard.setattr(journey, "current_split", selected_split)
        guard.setattr(journey, "preparation_evidence", selected_preparation_evidence)
        if linear:
            inputs = dict(
                choice=choice, confirmed_opening=opening, read_sequence=len(journal),
                preview_digest=canonical.digest([spec["study_id"], prior_journal]),
                comparison_sha256=canonical.sha256_hex(manifest),
            )
            comparison.write_bytes(manifest + b"\n")
            with lock.reader_lock(study):
                assert models_records.completed_final_summary_under_lock(study, **inputs) is None
            comparison.write_bytes(manifest)
        with lock.reader_lock(study):
            if linear:
                summary = models_records.completed_final_summary_under_lock(study, **inputs)
                assert summary.opening == final
                final = summary.opening
            view = journey.read(study, spec, workload, part="path", since=None, language="en", completed_final=final)
            with pytest.raises(IntegrityError):
                journey.read(study, spec, workload, part="path", since=None, language="en",
                             completed_final=final._replace(snapshot_digest="another-snapshot"))
            approved = canonical.loads(REFERENCE.with_name("14-conclusion.chat.json").read_bytes())[1]
            picker = journey.read(study, spec, workload, part="pause", since=None, language="en", completed_final=final)["pause"]
            assert picker["kind"] == approved["kind"] == "choice"
            assert picker["position"] == {"step_id": "conclusion", "n": 14, "total": 14, "completed": 13}
            assert picker["question"] == approved["question"]
            assert picker["options"] == [
                {"id": item["id"], "label": item["label"], "recommended": item["rec"]}
                for item in approved["options"]
            ]
            assert picker["recommended"] is None and not picker["delegable"]
            assert picker["cited_ids"] == [spec["revision"], *citations]
            assert picker["evidence"] == []
            if linear:
                _check_linear_conclusion_proposal(study, spec, workload, summary)
            else:
                _check_alternative_conclusion_proposals(study, spec, workload, final)
            with pytest.raises(IntegrityError):
                journey.read(study, spec, workload, part="pause", since=None, language="en", step="success_criterion",
                             completed_final=final)
            superseded = True
            changed = journey.read(study, spec, workload, part="path", since=None, language="en", completed_final=final)
            assert changed["steps"]["list"][-2]["state"] == "done"
            assert changed["pills"]["final_test"]["state"] == "changed"
            with pytest.raises(IntegrityError):
                journey.read(study, spec, workload, part="pause", since=None, language="en", completed_final=final)
            superseded = False
            verified_conclusion = {
                **opening, "decision_id": "synthetic-conclusion", "question_id": "journey:conclusion",
                "write_sequence": opening["write_sequence"] + 12, "option_id": "keep_baseline",
                "option": "Synthetic conclusion", "level": "relayed", "applies": True,
            }
            finished = journey.read(study, spec, workload, part="path", since=None, language="en", completed_final=final)
            assert finished["steps"]["current"] is None
            assert finished["steps"]["list"][-1]["decision"]["decision_id"] == "synthetic-conclusion"
            assert finished["steps"]["list"][-1]["results"] == list(citations)
            with pytest.raises(IntegrityError):
                journey.read(study, spec, workload, part="pause", since=None, language="en", completed_final=final)
    final_step, conclusion = view["steps"]["list"][-2:]
    assert final_step["state"] == "done" and final_step["decision"]["decision_id"] == opening_id
    assert view["steps"]["current"] == {"step": "conclusion", "n": 14}
    assert conclusion["results"] == list(citations)
    assert view["pills"]["final_test"]["state"] == "opened"
    assert view["pills"]["final_test"]["exposures"] == 3
    assert write_journal.entries(study) == journal
    if linear:
        _check_criterion_reopens_only_after_final(study, spec, workload, inputs, records, criterion, monkeypatch)


def _check_criterion_reopens_only_after_final(study, spec, workload, inputs, records, criterion, monkeypatch):
    opening = inputs["confirmed_opening"]
    synthetic_records = {**records, opening["decision_id"]: opening}

    def append_fixture(record, *, identifier, request_id):
        with lock.writer_lock(study):
            sequence = write_journal.write_sequence(study)
            record = dict(record, decision_id=identifier, request_id=request_id,
                          read_sequence=sequence, write_sequence=sequence + 1)
            anchor = {"command": study_write.DECIDE, "request_id": request_id}
            for position, item in enumerate((
                dict(anchor, phase=write_journal.BEGIN),
                dict(anchor, phase=write_journal.END, outcome=write_journal.COMPLETED,
                     written=[{"kind": study_write.DECISION, "id": identifier}]),
            ), sequence + 1):
                file = study / write_journal.JOURNAL_DIR / f"{position:06d}.json"
                file.write_bytes(canonical.dumps(item))
            # The confirmed and personal Decisions exist only inside the test.
            synthetic_records[identifier] = record
        return record

    def read():
        with lock.reader_lock(study):
            sequence = write_journal.write_sequence(study)
            summary = models_records.completed_final_summary_under_lock(study, **{**inputs, "read_sequence": sequence})
            assert summary is not None
            return journey.read(study, spec, workload, part="path", since=None, language="en", completed_final=summary.opening)

    with monkeypatch.context() as guard:
        guard.setattr(models_records, "verified_decision_index", lambda *_: synthetic_records)
        citations = (uid(7), uid(9), uid(11))
        conclusion = {
            **opening, "question_id": "journey:conclusion", "option_id": "keep_baseline",
            "option": "Synthetic conclusion", "cited_ids": sorted([spec["revision"], *citations]),
        }
        append_fixture(conclusion, identifier=uid(200), request_id="synthetic-completed-conclusion")
        before = read()
        assert before["steps"]["current"] is None
        before_rows = {row["step"]: row for row in before["steps"]["list"]}
        assert before_rows["success_criterion"]["decision"]["option_id"] == "mae_reduction:0.1"
        changed = append_fixture(
            {**criterion, "option_id": "mae_reduction:0.2", "option": "Synthetic 20% criterion"},
            identifier=uid(201), request_id="synthetic-later-criterion",
        )
        after = read()

    assert after["steps"]["current"] == {"step": "model_choice", "n": 12}
    assert [row["step"] for row in after["steps"]["list"] if row["reopened"]] == ["model_choice", "conclusion"]
    rows = {row["step"]: row for row in after["steps"]["list"]}
    assert rows["success_criterion"]["decision"]["option_id"] == changed["option_id"]
    assert rows["model_choice"]["results"] == before_rows["model_choice"]["results"]
    assert rows["final_test"] == before_rows["final_test"]
    assert rows["conclusion"]["results"] == list(citations)
    assert after["pills"]["final_test"]["state"] == "changed"
    assert after["pills"]["final_test"]["exposures"] == 3


def _check_alternative_conclusion_proposals(study, spec, workload, final):
    def read(value, part="pause"):
        return journey.read(study, spec, workload, part=part, since=None, language="en",
                            value=value, completed_final=final)["pause"]

    for verdict, capture in (("keep_baseline", "keep-reference"), ("inconclusive", "do-not-conclude")):
        approved = canonical.loads(REFERENCE.with_name(f"17-conclusion-pause.{capture}.json").read_bytes())
        expected = approved["summary"]["next_action"]["pause"]
        restatement = approved["proposal"]["result"]["restatement"]
        pause = read(verdict)
        assert pause["kind"] == expected["kind"] == "decision"
        assert {key: pause["position"][key] for key in expected["position"]} == expected["position"]
        assert "".join(segment["text"] for segment in pause["question"]) == expected["question"]
        assert pause["value"] == {"id": verdict, "words": [{"text": restatement}]}
        assert pause["options"][0]["description"] == [{"text": restatement}]
        assert [(option["id"], option["label"], option["recommended"]) for option in pause["options"]] == [
            (option, expected["option_labels"][option], option == expected["recommended_option"])
            for option in expected["options"]
        ]
        assert not pause["delegable"] and pause["cited_ids"] == [spec["revision"], *final.citations]

    for value, part in (("unknown", "pause"), ("keep_baseline", "path")):
        with pytest.raises(IntegrityError):
            read(value, part)


@pytest.mark.parametrize("words", [{"yes": "no"}, iter(["Synthetic words"])], ids=["mapping", "iterator"])
def test_linear_conclusion_answer_refuses_nonsequence_words_before_reading(monkeypatch, words):
    def unexpected_read(*args, **kwargs):
        pytest.fail("Invalid relayed words reached the Study read")

    monkeypatch.setattr(journey, "read", unexpected_read)
    with pytest.raises(InvalidInputError):
        journey.prepare_linear_conclusion_answer(None, None, None, None, None, words=words)


def _check_linear_conclusion_proposal(study, spec, workload, summary):
    final, choice, comparison = summary
    comparison_id = final.citations[2]

    def with_reduction(point, low, high):
        other = deepcopy(comparison)
        other["tabular"]["relative_reductions"]["mae"] = {"point": point, "low": low, "high": high}
        return summary._replace(comparison=other)

    def read(evidence, value="adopt_model"):
        return journey.read(study, spec, workload, part="pause", since=None, language="en",
                            value=value, completed_final=final, final_conclusion=evidence)["pause"]

    chat = canonical.loads(REFERENCE.with_name("14-conclusion.chat.json").read_bytes())
    digest = chat[0]["parts"][1]["text"]
    met = " The success criterion is met on the holdout (final test)."
    assert digest.endswith(met)
    lead = digest.removesuffix(met)
    for evidence, expected in (
        (None, lead),
        (summary, digest),
        (with_reduction(None, None, None), lead),
        (with_reduction(0.099, 0.03, 0.5),
         f"{lead} The success criterion is not met on the holdout (final test)."),
        (with_reduction(0.1, None, None), digest),
        (with_reduction(0.56, -0.1, 0.7),
         f"{lead} The success criterion is uncertain (its confidence interval includes 0) on the holdout (final test)."),
    ):
        picker = read(evidence, value=None)
        assert picker["kind"] == "choice" and picker["recommended"] is None
        assert picker["cited_ids"] == [spec["revision"], *final.citations]
        assert "".join(segment["text"] for segment in picker["digest"]) == expected

    proposal = read(summary)
    assert proposal["kind"] == chat[3]["kind"] == "decision"
    assert "".join(segment["text"] for segment in proposal["question"]) == chat[3]["question"]
    assert "".join(segment["text"] for segment in proposal["proposal"]) == chat[2]["parts"][1]["text"]
    assert [{key: option[key] for key in ("id", "label", "recommended")} for option in proposal["options"]] == [
        {"id": option["id"], "label": option["label"], "recommended": option["rec"]} for option in chat[3]["options"]
    ]
    assert proposal["cited_ids"] == [spec["revision"], *final.citations]
    assert proposal["value"]["id"] == "adopt_model" and not proposal["delegable"]
    words = ["  Synthetic confirmation, in the person's own words.\n", "A separate line.  "]
    answer = journey.prepare_linear_conclusion_answer(
        study, spec, workload, final, summary, words=words,
    )
    assert answer == {
        "question": chat[3]["question"],
        "question_id": "journey:conclusion",
        "option": (
            "On the 1 rows of the final test, set aside before any look, the linear model is off by 2.88 mpg "
            "on average. The criterion fixed in advance is met. The study says nothing about cars more recent "
            "than these data, nor about why: weight is associated with fuel efficiency, nothing more."
        ),
        "option_id": "adopt_model",
        "cited_ids": sorted([spec["revision"], *final.citations]),
        "words": {"texts": words, "channel": "chat_relayed", "by": None, "authenticated": False},
    }
    assert answer["words"]["texts"] is not words
    for missing in ([], [""], ["x" * 16001]):
        with pytest.raises(InvalidInputError):
            journey.prepare_linear_conclusion_answer(study, spec, workload, final, summary, words=missing)
    with pytest.raises(IntegrityError):
        journey.prepare_linear_conclusion_answer(
            study, spec, workload, final, summary._replace(choice=replace(choice, criterion_id="different-criterion")), words=words,
        )
    for field in (proposal["question"], proposal["proposal"], proposal["value"]["words"]):
        cited, = (part for part in field if "record_id" in part)
        assert cited == {
            "text": "2.88", "value": 2.881, "path": "tabular.models.candidate.mae", "record_id": comparison_id, "format": "f2",
        }
    with pytest.raises(IntegrityError):
        read(None)
    for invalid in (
        summary._replace(choice=replace(choice, criterion_id="different-criterion")),
        summary._replace(choice=replace(choice, choice_id="different-model-choice")),
        summary._replace(opening=final._replace(snapshot_digest="foreign-snapshot")),
        summary._replace(comparison={**comparison, "comparison_id": "development-comparison"}),
    ):
        for value in (None, "adopt_model"):
            with pytest.raises(IntegrityError):
                read(invalid, value=value)


def _check_native_tuned_adoption(tmp_path, source, spec, linear_id, monkeypatch):
    study = tmp_path / "synthetic-tuned-adoption"
    shutil.copytree(source, study)
    linear = layout.read_manifest(study, linear_id)
    # Two unrelated historical variant Attempts reserve places in the revision budget.
    for digit, configuration in enumerate(("ridge_weaker", "ridge_stronger"), 1):
        identifier = f"dddddddd-0000-4000-8000-{digit:012d}"
        effective = {**linear["effective_config"], "study_revision": revisions.identity(spec),
                     "configuration": {"id": configuration, "declared": {"kind": configuration}}}
        path = study / layout.attempt_manifest_path(identifier)
        path.parent.mkdir()
        path.write_bytes(canonical.dumps({
            **linear, "attempt_id": identifier, "request_id": f"synthetic-reserved-{digit}",
            "effective_config": effective, "effective_config_digest": canonical.digest(effective),
        }))
    read = ("journey", "--study", study, "--part", "pause", "--step", "current")
    code, picker, err = run_json(*read)
    assert code == 0 and not err and picker["pause"]["kind"] == "choice", picker
    offered, = picker["pause"]["options"]
    assert offered["id"] == 'variants:["ridge_nested_cv"]'
    code, selected, err = run_json(*read, "--value", offered["id"])
    assert code == 0 and not err, selected
    proposal = selected["pause"]
    before = write_journal.entries(study)
    arguments = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic fixture",
        "--question-id", "journey:model_variant", "--option-id", offered["id"], "--question", proposal["question"],
        "--option", proposal["options"][0]["label"], "--request-id", "synthetic-adopt-tuned", "--read-sequence", len(before),
    )
    citations = tuple(arg for cited in proposal["cited_ids"] for arg in ("--artifact", cited))
    for extra in [citations[:-2], (*citations, "--question", "Forged"), (*citations, "--option-id", 'variants:["ebm"]')]:
        code, refused, _ = run_json(*arguments, *extra)
        assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS", refused
    chat = (
        "journey", "answer", "--study", study, "--pause", "model_variant", "--option", "adopt", "--channel", "chat_choice",
        "--request-id", "synthetic-tuned-preflight", "--read-sequence", len(before),
    )
    with lock.writer_lock(study):
        for value, expected in [((), "OPTION_NOT_OFFERED"), (("--value", 'variants:["ebm"]'), "OPTION_NOT_OFFERED"),
                                (("--value", offered["id"]), "STUDY_LOCKED")]:
            code, refused, _ = run_json(*chat, *value)
            assert code != 0 and refused["error"]["code"] == expected
    assert write_journal.entries(study) == before
    code, receipt, err = run_json(*arguments, *citations)
    assert code == 0 and not err and not receipt["replayed"], receipt
    record = receipt["decision"]
    assert record["author"] == "proxy" and record["option_id"] == offered["id"]
    assert record["question"] == proposal["question"] and record["cited_ids"] == sorted(proposal["cited_ids"])
    with monkeypatch.context() as guard:
        def unexpected_offer(*args, **kwargs):
            pytest.fail("An exact replay opened the Variants proposal")
        guard.setattr(journey, "_current_model_offer", unexpected_offer)
        code, replay, err = run_json(*arguments, *citations)
        assert code == 0 and not err and replay["replayed"] and replay["decision"] == record
        code, conflict, _ = run_json(*arguments, *citations, "--option-id", 'variants:["ebm"]')
        assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    code, current, err = run_json(*read)
    assert code == 0 and not err and current["pause"] is None, current
    commands = current["steps"]["current"]["work"]["commands"]
    assert len(commands) == 1 and "--config=ridge_nested_cv" in commands[0]["arguments"]
    assert len(write_journal.entries(study)) == len(before) + 2


def test_completed_path_rejects_a_foreign_workload_before_reading(tmp_path, monkeypatch):
    spec = {"domain": "regression", "study_id": "synthetic-study"}
    workload = {"path": "declared-workload.json"}
    final = models_records.CompletedFinal("synthetic-opening", ("a", "b", "c"), 1, "synthetic-snapshot")
    monkeypatch.setattr(layout, "read_owned_spec", lambda study: spec)
    monkeypatch.setattr(layout, "tabular_workload_ref", lambda actual: workload)

    def unexpected_journal(*args):
        pytest.fail("The path read started before refusing the foreign Workload")

    monkeypatch.setattr(models_records, "owned_journal", unexpected_journal)
    with pytest.raises(IntegrityError):
        journey.read(tmp_path, spec, {"path": "synthetic-other.json"}, part="path", since=None, language="en",
                     completed_final=final)
