"""The live pause accepts an explicit read of the value it already offers."""

import pytest

from _study_helpers import run_json
from test_parity_walk import _queue_structural_work
from test_tabular_error_metric_pause import _reach_error_metric
from test_tabular_feature_availability import _read
from test_tabular_split_pause import _advance

from hypotrail.core import write_journal


@pytest.mark.parametrize(("step", "value"), (("error_metric", "mae"), ("preprocessing", "draft")))
def test_current_and_named_reads_accept_the_already_proposed_value(tmp_path, monkeypatch, step, value):
    if step == "error_metric":
        study, _ = _reach_error_metric(tmp_path, monkeypatch)
    else:
        study = _queue_structural_work(tmp_path, monkeypatch)
        code, result, err = _advance(study, _read(study)["write_sequence"], "prepare-proposed-value")
        assert code == 0 and err == "", result

    before = write_journal.entries(study)
    current = _read(study)
    assert current["pause"]["id"] == step
    assert current["pause"]["value"]["id"] == value
    assert _read(study, "pause", "--step", "current", "--value", value) == current
    code, refusal, _ = run_json(
        "journey", "--study", study, "--part", "pause", "--step", "current", "--value", value,
        "--since", str(current["write_sequence"] + 1),
    )
    assert code != 0 and refusal["error"]["code"] == "WRITE_SEQUENCE_AHEAD"
    named = _read(study, "pause", "--step", step, "--value", value)
    assert named["pause"]["value"] == current["pause"]["value"]
    assert write_journal.entries(study) == before
