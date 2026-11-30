"""Bound Models fits use only the authenticated Development preparation and prefix."""

import os
import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from _study_helpers import run_json
from test_parity_walk import _adopt_drafted_preparation
from test_tabular_split_pause import _advance

from hypotrail import cli
from hypotrail.core import artifacts, attempts, canonical, exposure, lock, study as layout, write_journal
from hypotrail.core.errors import HypotrailError, IntegrityError
from hypotrail.ml.tabular import development, models_records, run
from hypotrail.ml.tabular.configuration import Preparation


@pytest.fixture(scope="module")
def continued_study(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("bound-fit")
    with pytest.MonkeyPatch.context() as monkeypatch:
        study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
        code, explored, err = _advance(study, queued["write_sequence"], "synthetic-fit-training")
        assert code == 0 and err == "", explored
        pause = explored["pause"]
        code, continued, err = run_json(
            "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
            "--question-id", "journey:train_eda", "--option-id", "continue", "--question", pause["question"],
            "--option", pause["options"][0]["label"], "--request-id", "synthetic-fit-continue",
            "--read-sequence", explored["write_sequence"], "--artifact", layout.read_spec(study)["revision"],
        )
        assert code == 0 and err == "", continued
        yield study, continued["decision"]


@pytest.fixture
def captured(tmp_path, continued_study, monkeypatch):
    source, decision = continued_study
    study = tmp_path / "study"
    shutil.copytree(source, study)
    captures = []
    binder = models_records.models_evidence

    def capture(*args, **kwargs):
        captures.append(binder(*args, **kwargs))
        return captures[-1]

    with monkeypatch.context() as patch:
        patch.setattr(models_records, "models_evidence", capture)
        code, view, err = run_json("journey", "--study", study, "--part", "pause")
        assert code == 0 and err == "", view
    evidence, = captures
    return study, evidence, models_records.model_requests(evidence.spec, decision)


def test_only_exact_next_fit_can_use_the_bound_development_inputs(tmp_path, monkeypatch, captured):
    study, evidence, requests = captured
    pin = os.environ[development.PIN_ENV]
    observed = []
    read = development.read

    def bounded(folder, spec, declaration, *, expected_digest, **kwargs):
        assert lock.is_held(folder) and expected_digest == pin
        observed.append(expected_digest)
        return read(folder, spec, declaration, expected_digest=expected_digest, **kwargs)

    def forbidden(*_args, **_kwargs):
        pytest.fail("A bound fit rediscovered Preparation or followed an unverified replay")

    monkeypatch.setattr(development, "read", bounded)
    monkeypatch.setattr(Preparation, "from_study", forbidden)
    monkeypatch.setattr(attempts, "verify_recorded", forbidden)
    before = write_journal.entries(study)

    def fit(config, request, *, sequence=len(before)):
        return run.fit_model(study, evidence, config, request, read_sequence=sequence)

    for configuration, request in (("linear", requests[1]), ("mean_baseline", "other"), ("ridge_nested_cv", requests[0])):
        with pytest.raises(IntegrityError):
            fit(configuration, request)
    assert observed == [] and write_journal.entries(study) == before

    with monkeypatch.context() as patch:
        patch.setenv(development.PIN_ENV, "0" * 64)
        with pytest.raises(IntegrityError) as error:
            fit("mean_baseline", requests[0])
        assert error.value.code == "DATA_INTEGRITY"
    assert write_journal.entries(study) == before

    baseline, replayed = fit("mean_baseline", requests[0])
    assert not replayed and baseline["effective_config"]["configuration"]["declared"] == {"kind": "mean_baseline"}
    # A matching Attempt outside the captured prefix is not eligible for replay.
    orphan = tmp_path / "orphan-study"
    shutil.copytree(study, orphan)
    for position in (len(before) + 1, len(before) + 2):
        (orphan / write_journal.JOURNAL_DIR / f"{position:06d}.json").unlink()
    with pytest.raises(IntegrityError):
        run.fit_model(orphan, evidence._replace(study=orphan), "mean_baseline", requests[0], read_sequence=len(before))
    assert write_journal.entries(orphan) == before
    for config, request in zip(("mean_baseline", "linear"), requests, strict=True):
        with pytest.raises(IntegrityError):
            fit(config, request, sequence=len(before) + 2)
    assert write_journal.write_sequence(study) == len(before) + 2
    identifier = write_journal.entries(study)[-1]["written"][1]["id"]
    models_records.assess_model(study, evidence, identifier, evidence.scorer_id, "tabular_dev", read_sequence=len(before) + 2)
    linear, replayed = fit("linear", requests[1], sequence=len(before) + 4)
    assert not replayed
    assert linear["effective_config"]["configuration"]["declared"]["preparation"] == evidence.preparation.manifest()
    assert observed == [pin] * 4
    assert write_journal.write_sequence(study) == len(before) + 6


def test_pending_fit_refuses_orphan_request_and_linked_namespace_metadata(monkeypatch, captured):
    study, evidence, requests = captured
    before = write_journal.entries(study)
    decision = next((study / "decisions").glob("*.json"))
    original = decision.read_bytes()
    record = {**canonical.loads(original), "request_id": requests[0]}
    decision.write_bytes(canonical.dumps(record))

    def forbidden(*_args, **_kwargs):
        pytest.fail("A refused pending fit opened the export")

    monkeypatch.setattr(development, "read", forbidden)

    def fit():
        return run.fit_model(study, evidence, "mean_baseline", requests[0], read_sequence=len(before))

    with pytest.raises(HypotrailError) as conflict:
        fit()
    assert conflict.value.code == "REQUEST_CONFLICT" and conflict.value.details["decision_id"] == record["decision_id"]
    decision.unlink()
    other = study / "unrelated"
    other.write_bytes(original)
    decision.symlink_to(other)
    with pytest.raises(IntegrityError):
        fit()
    assert write_journal.entries(study) == before


def test_models_child_reports_the_observation_id_from_its_write_receipt(captured, monkeypatch, capsys):
    study, evidence, requests = captured

    def forbidden(*_args, **_kwargs):
        pytest.fail("The Models child reopened the produced Observation set to report its ID")

    def forbidden_refresh(*_args, **_kwargs):
        pytest.fail("The Models child refreshed the panel outside its writer")

    monkeypatch.setattr(attempts, "observation_set_id", forbidden)
    monkeypatch.setattr(cli, "_advance_view", forbidden_refresh)
    monkeypatch.setenv("HYPOTRAIL_RUN_TOOL", "1")
    monkeypatch.setenv("HYPOTRAIL_RUN_TOOL_RECEIPT", "1")
    code = cli.main([
        "run", "ml", f"--study={study}", "--config=mean_baseline", "--partition=dev", f"--request-id={requests[0]}",
        f"--read-sequence={evidence.sequence}", "--json",
    ], _models_child=True)
    result = capsys.readouterr()
    assert code == 0 and result.err == ""
    payload = canonical.loads(result.out)
    written = write_journal.entries(study)[-1]["written"]
    assert payload["observation_set_id"] == written[1]["id"]
    assert payload["attempt"]["attempt_id"] == written[0]["id"]
    assert "panel_line" not in payload

    code = cli.main([
        "assess", f"--study={study}", f'--observations={payload["observation_set_id"]}',
        f"--scorer={evidence.scorer_id}", "--references=tabular_dev", f"--read-sequence={evidence.sequence + 2}", "--json",
    ], _models_child=True)
    result = capsys.readouterr()
    assert code == 0 and result.err == ""
    payload = canonical.loads(result.out)
    assert payload["assessment"]["observation_set_id"] == written[1]["id"]
    assert "panel_line" not in payload


def test_both_models_writers_read_exposure_and_freeze_through_owned_files(captured, monkeypatch):
    study, evidence, requests = captured
    digest = exposure.configuration_digest({"kind": "mean_baseline"})
    frozen = exposure._write_freeze(study, evidence.spec, {
        "protocol_digest": evidence.spec["protocol_digest"], "dataset_source": "study_copy",
        "configuration_digests": {"mean_baseline": digest},
    })
    identifier = str(uuid4())
    entry = {
        "kind": "exposure", "schema_version": "exposure/1", "entry_id": identifier, "freeze_id": frozen["freeze_id"],
        "recorded_at": frozen["recorded_at"], "attempt_ids": [], "assessment_ids": [], "comparison_ids": [],
    }
    relative = f"{exposure.JOURNAL_DIR}/000001-{identifier}.json"
    artifacts.publish_record(study, relative, entry, role="exposure")
    sequence = evidence.sequence

    def fit():
        return run.fit_model(study, evidence, "mean_baseline", requests[0], read_sequence=sequence)

    def score():
        return models_records.assess_model(study, evidence, observation, evidence.scorer_id, "tabular_dev", read_sequence=sequence)

    for writer in (fit, score):
        for path in (study / relative, study / exposure.freeze_path(1)):
            original = path.read_bytes()
            elsewhere = study / "unrelated"
            elsewhere.write_bytes(original)
            path.unlink()
            path.symlink_to(elsewhere)
            try:
                with monkeypatch.context() as guard:
                    read_bytes = Path.read_bytes

                    def owned_only(candidate):
                        if candidate in (path, elsewhere):
                            pytest.fail("A Models writer followed an Exposure or freeze metadata link")
                        return read_bytes(candidate)

                    guard.setattr(Path, "read_bytes", owned_only)
                    with pytest.raises(IntegrityError):
                        writer()
            finally:
                path.unlink()
                path.write_bytes(original)
            assert write_journal.write_sequence(study) == sequence
        result = writer()
        if writer is fit:
            manifest, replayed = result
            assert not replayed and "check_informed" not in manifest
            observation = write_journal.entries(study)[-1]["written"][1]["id"]
        else:
            assert "check_informed" not in result
        sequence += 2

    linear, replayed = run.fit_model(study, evidence, "linear", requests[1], read_sequence=sequence)
    assert not replayed and linear["check_informed"] is True
