"""Path names come from registered Writes without opening exploration values."""

from types import SimpleNamespace

from hypotrail.core import explorations, write_journal
from hypotrail.ml.tabular import step_cards
from test_final_test_gate import _development_study, command, sequence


def test_the_path_uses_the_completed_exploration_request(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    executed = command("explore", "--study", study, "--analysis", "data_card",
                       "--read-sequence", str(sequence(study)), "--request-id", "inspect-data")
    exploration_id = executed["exploration"]["exploration_id"]

    def forbidden(*args):
        raise AssertionError("the Path opened an exploration artifact")

    monkeypatch.setattr(explorations, "read_header", forbidden)
    evidence = SimpleNamespace(study=study, journal=write_journal.entries(study),
                               rows={"discover_data": {"results": [exploration_id]}})
    assert step_cards.path_records(evidence) == {
        "discover_data": {"decision": None, "results": [{"id": exploration_id, "request": "inspect-data"}]},
    }
