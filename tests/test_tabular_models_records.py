"""Verify the Models prefix with real Development writers on invented data."""

from copy import deepcopy
import os

import pytest

from _study_helpers import run_json
from test_parity_walk import _adopt_drafted_preparation
from test_tabular_run import execute
from test_tabular_split_pause import _advance

from hypotrail.core import artifacts, study as layout, write_journal
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.tabular import development, diagnostics, models_records


def test_models_progress_recovers_the_exact_recorded_development_prefix(tmp_path, monkeypatch):
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    code, explored, err = _advance(study, queued["write_sequence"], "synthetic-models-training")
    assert code == 0 and err == "", explored

    spec = layout.read_spec(study)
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
    pin = os.environ[development.PIN_ENV]
    scorer_id = "regression_mae_v1"
    requests = models_records.model_requests(spec, decision)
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
                development_sha256=source, scorer_id=scorer,
            )
        assert write_journal.entries(study) == before
        return result

    assert progress() == (None, None)
    results = []
    for index, configuration in enumerate(("mean_baseline", "linear")):
        code, ran, err = execute(study, configuration, sequence=len(anchor) + 4 * index, request_id=requests[index])
        assert code == 0 and err == "", ran
        attempt_id = ran["attempt"]["attempt_id"]
        observations = ran["observation_set_id"]
        entries = write_journal.entries(study)
        partial = (attempt_id, observations, None)
        assert progress() == tuple([*results, partial, *([None] if index == 0 else [])])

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
                    )
                assert caught.value.code == "PUBLIC_CHECK_REFUSED"

        code, scored, err = run_json(
            "assess", "--study", study, "--observations", observations, "--scorer", scorer_id,
            "--references", "tabular_dev", "--read-sequence", len(entries),
        )
        assert code == 0 and err == "", scored
        results.append((attempt_id, observations, scored["assessment"]["assessment_id"]))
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
    baseline, linear = progress()
    assert baseline is not None and linear is not None
    verified = diagnostics.read_development(
        study, baseline_assessment_id=baseline.assessment_id, linear_assessment_id=linear.assessment_id,
    )
    assert verified["unit"] == "mpg"
    assert write_journal.entries(study) == journal
