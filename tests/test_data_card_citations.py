"""The data-card fold and evidence use the same derived column-count binding."""

from test_final_test_gate import _development_study, command, sequence

from hypotrail.ml.tabular import step_cards


def test_the_data_card_fold_uses_the_registered_derived_count(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    bound = []
    derive = step_cards._derived

    def observe(*args, **kwargs):
        citation = derive(*args, **kwargs)
        if args[2] == "columns":
            bound.append(citation)
        return citation

    monkeypatch.setattr(step_cards, "_derived", observe)
    fold = command("journey", "--study", study, "--part", "data-card", "--at-sequence", str(sequence(study)))
    assert bound
    segment = next(item for item in fold["segments"] if item.get("path") == "derived.columns")
    values = command("journey", "--study", study, "--part", "evidence")["values"]["byId"]
    assert values[segment["record_id"]]["derived"]["columns"] == segment["value"]
