"""The panel's cumulative terms retain the guide's current-screen glossary."""

from test_final_test_gate import command
from test_tabular_criterion_pause import _reach_criterion


def test_the_panel_lists_already_met_notions_in_step_order(tmp_path, monkeypatch):
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE", raising=False)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_SHA256", raising=False)
    study, _ = _reach_criterion(tmp_path, monkeypatch, "mae")
    current = command("journey", "--study", study, "--part", "all")
    panel = command("journey", "--study", study, "--part", "all", "--opening-history")
    assert "notions" not in current
    assert current["glossary"] == panel["glossary"]
    ids = [notion["id"] for notion in panel["notions"]]
    assert ids.index("development_rows") < ids.index("prediction_time") < ids.index("cross_validation") < ids.index("success_criterion")
    assert len(ids) == len(set(ids))
    assert "extrapolation" not in ids
    assert all(notion["term"] and notion["definition"] for notion in panel["notions"])
