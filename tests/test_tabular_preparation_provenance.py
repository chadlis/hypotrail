"""Exercise the development pin guard through native fit and Diagnostics."""

from pathlib import Path

import pytest

from hypotrail.core import write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.tabular import development
from hypotrail.ml.tabular.diagnostics import read_development
from test_tabular_comparison import assess
from test_tabular_journey_choices import _record_synthetic_choice, _structural_exploration
from test_tabular_run import authorize_export, development_study, execute


@pytest.mark.parametrize("operation", ("fit", "diagnostics"))
def test_current_preparation_checks_development_pin_before_opening_cited_bodies(development_study, monkeypatch, operation):
    study, export = development_study
    quality = _structural_exploration(study, "quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    if operation == "diagnostics":
        _, baseline = assess(study, "mean_baseline")
        _, linear = assess(study, "linear")
    with export.open("ab") as destination:
        destination.write(b"\n")
    authorize_export(monkeypatch, export)
    sequence = write_journal.write_sequence(study)
    cited_paths = {study / "explorations" / f"{identifier}.json" for identifier in (quality, distribution)}
    read_bytes = Path.read_bytes

    def forbid_cited_body(path):
        if path in cited_paths:
            pytest.fail("An exploration with a stale development pin reached a full body read.")
        return read_bytes(path)

    def forbid_export(*args, **kwargs):
        pytest.fail("A stale preparation reached the development export.")

    monkeypatch.setattr(Path, "read_bytes", forbid_cited_body)
    monkeypatch.setattr(development, "read", forbid_export)
    if operation == "fit":
        code, refused, _ = execute(study, sequence=sequence)
        assert code != 0 and refused["error"]["code"] == "ARTIFACT_INTEGRITY"
    else:
        with pytest.raises(IntegrityError, match="current verified development evidence"):
            read_development(study, linear_assessment_id=linear["assessment_id"], baseline_assessment_id=baseline["assessment_id"])
    assert write_journal.write_sequence(study) == sequence


@pytest.mark.parametrize("storage_order", ("chronological", "reversed"))
def test_fit_does_not_open_older_citations_when_the_current_adoption_is_applicable(
    development_study, monkeypatch, storage_order,
):
    from hypotrail.core import decisions

    study, export = development_study
    old_quality = _structural_exploration(study, "quality")
    old_distribution = _structural_exploration(study, "distribution", column="horsepower")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(old_quality, old_distribution))
    with export.open("ab") as destination:
        destination.write(b"\n")
    authorize_export(monkeypatch, export)
    quality = _structural_exploration(study, "quality", request_id="new-quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower", request_id="new-distribution")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    old_paths = {study / "explorations" / f"{identifier}.json" for identifier in (old_quality, old_distribution)}
    read_bytes = Path.read_bytes

    def forbid_old_bodies(path):
        if path in old_paths:
            pytest.fail("An older adoption was read despite an applicable current Decision.")
        return read_bytes(path)

    with monkeypatch.context() as guard:
        guard.setattr(Path, "read_bytes", forbid_old_bodies)
        if storage_order == "reversed":
            original_records = decisions.records
            guard.setattr(decisions, "records", lambda folder: list(reversed(original_records(folder))))
        code, fitted, err = execute(study, sequence=write_journal.write_sequence(study))
    assert code == 0, (fitted, err)
    preparation = fitted["attempt"]["effective_config"]["configuration"]["declared"]["preparation"]["fold_preparation"]
    assert preparation["cited_explorations"] == sorted((quality, distribution))
    historical = [row for row in decisions.history(study) if row["question_id"] == "journey:preprocessing"]
    assert len(historical) == 2 and all(row["applies"] for row in historical)


def test_stale_latest_adoption_does_not_fall_back_to_an_older_matching_pin(development_study, monkeypatch):
    study, export = development_study
    current = export.read_bytes()
    old_quality = _structural_exploration(study, "quality")
    old_distribution = _structural_exploration(study, "distribution", column="horsepower")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(old_quality, old_distribution))

    export.write_bytes(current + b"\n")
    authorize_export(monkeypatch, export)
    quality = _structural_exploration(study, "quality", request_id="new-quality")
    distribution = _structural_exploration(study, "distribution", column="horsepower", request_id="new-distribution")
    _record_synthetic_choice(study, "preprocessing", "draft", evidence=(quality, distribution))
    export.write_bytes(current)
    authorize_export(monkeypatch, export)

    sequence = write_journal.write_sequence(study)
    read_bytes = Path.read_bytes

    def forbid_exploration_body(path):
        if path.parent == study / "explorations":
            pytest.fail("A stale adoption must not read its evidence or fall back to older evidence.")
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", forbid_exploration_body)
    code, refused, _ = execute(study, sequence=sequence)
    assert code != 0 and refused["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert write_journal.write_sequence(study) == sequence
