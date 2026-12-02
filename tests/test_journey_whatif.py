"""What if replays only the registered out-of-fold Development predictions."""

import pytest
from test_final_test_gate import command, sequence
from test_tabular_diagnostics import assessed_study  # noqa: F401

from hypotrail.core import exposure
from hypotrail.core.errors import HypotrailError
from hypotrail.ml.tabular import assess, step_cards


def test_the_whatif_part_contains_only_aligned_saved_development_points(assessed_study, monkeypatch):
    study, _, rows, assessments = assessed_study
    prefix = sequence(study)
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    read = command("journey", "--study", study, "--part", "whatif")
    assert set(read) == {"ok", "schema_version", "language", "write_sequence", "whatif"}
    projection = read["whatif"]
    assert projection["partition"] == "dev"
    assert {model["configuration"] for model in projection["models"]} == {"linear", "mean_baseline"}
    assert sorted(projection["observed"]) == sorted(row["mpg"] for row in rows)
    assert all(len(model["predicted"]) == len(rows) for model in projection["models"])
    assert sequence(study) == prefix


def test_a_marked_assessment_is_refused_before_any_prediction_lookup(assessed_study, monkeypatch):
    from hypotrail.ml.tabular import whatif

    study, _, _, assessments = assessed_study
    linear = assessments["linear"]["assessment_id"]
    monkeypatch.setattr(exposure, "entries", lambda _: [{"assessment_ids": [linear]}])

    def no_point_access(*args, **kwargs):
        pytest.fail("A marked Assessment must be refused before Observation metadata is opened")

    monkeypatch.setattr(assess, "development_observation_record", no_point_access)
    with pytest.raises(HypotrailError) as refusal:
        whatif.read(study, {"linear": linear}, unit="mpg")
    assert refusal.value.code == "PUBLIC_CHECK_REFUSED"
