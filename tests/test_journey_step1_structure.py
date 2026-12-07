"""Step 1's structure question, through the CLI: the data card's look records the development rows' repeated groups and
duplicates without the target, and the card answers the question from that record (chadlis/hypotrail#564)."""

from test_final_test_gate import _development_study, command, sequence


def _structure(study) -> dict:
    card = next(card for card in command("journey", "--study", study, "--part", "cards")["cards"]["steps"]
                if card["step"] == "discover_data")
    return next(question for question in card["questions"] if question["id"] == "data.structure")


def _text(part) -> str:
    return part if isinstance(part, str) else "".join(segment["text"] for segment in part)


def test_the_structure_question_is_answered_from_the_data_cards_look(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert _structure(study)["status"] == "pending"
    recorded = command("explore", "--study", study, "--analysis", "data_card",
                       "--read-sequence", str(sequence(study)), "--request-id", "step-1-sample")
    question = _structure(study)

    assert question["status"] == "answered"
    # The six development rows share one car name and differ in their cylinders.
    assert question["chart_data"] == {
        "development_rows": 6, "duplicates": {"rows": 0, "identical_feature_rows": 0},
        "groups": [{"column": "car_name", "groups": 1, "rows_in_repeated_groups": 6}],
    }
    assert _text(question["reading"]["see"]) == (
        "Distinct values of car name: 1; rows sharing their value with another row: 6; exact duplicates: 0."
    )
    assert question["reading"]["conclude"].startswith("The same entity comes back from one row to another")
    identifier = recorded["exploration"]["exploration_id"]
    assert {cite["name"]: (cite["result_id"], cite["value"]) for cite in question["cites"]} == {
        "n_groups": (identifier, 1), "repeated": (identifier, 6), "duplicates": (identifier, 0),
    }
    # The look is the sample's: no single recorded result stands behind the reading, as in the old card.
    assert question["result_id"] is None
    served = command("journey", "--study", study, "--part", "evidence")
    assert "items" not in str(served.get("values", {}).get(identifier, {}))
