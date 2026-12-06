"""The scripted chat walk on the real CLI (T25 of Parity v1, spec v2 §4.1, §4.2 and §6.4).

A script plays the guide's part with the registered chat tools only (read, answer, advance) through the fourteen steps and the end of a
synthetic Auto MPG Study, the person's picks and typed replies given as data. Each assembled message, picker, explanation and "Recorded"
card equals the English twin's chat turn, figures masked because the Study is synthetic, except the declared differences and the named
gaps of `clients/vscode/test/parity-chat.ts`. The recorded Decisions carry the person's words verbatim with their channel.

Limit, recorded by the owner (D-235): no model is called, so what a model writes in its own words is not verified here.
"""

import json
import re

import pytest

from _parity_chat_walk import KEPT, MASKED_TEXTS, chat_walk, kept_calls
from test_journey_read import REFERENCE
from test_parity_walk import _same

from hypotrail.core import decisions
from hypotrail.ml.tabular import card_fold

STEPS = (
    "discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion", "preprocessing",
    "train_eda", "model_variant", "model_choice", "final_test", "conclusion",
)


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        yield chat_walk(tmp_path_factory.mktemp("chat-walk"), patch)


def _twin_words():
    """The person's words and channel at each recorded pause, in order, from the twin's chat (G-4 for the two continues)."""
    rows = []
    for path in sorted(REFERENCE.parent.glob("*.chat.json")):
        for turn in json.loads(path.read_bytes()):
            if turn["t"] != "picker" or turn["kind"] == "choice" or path.name.startswith("15-"):
                continue
            record = turn.get("record")
            if record is None:
                rows.append(("Let's continue", "chat_choice"))
            else:
                rows.append((record["capturedWords"], "chat_choice" if record["capturedChannel"] == "choice" else "chat_relayed"))
    return rows


def test_the_walk_reaches_the_end_with_the_guide_tools_only(walked):
    _, result = walked
    assert result.get("error") is None, result.get("error")
    assert set(result["walk"]["tools"]) == {"hypotrail_read_study", "hypotrail_answer", "hypotrail_advance"}
    commands = {call["args"][0] if call["args"][0] != "journey" else " ".join(call["args"][:2]) for call in result["calls"]}
    assert not any(command.startswith(("decide", "run", "assess", "compare")) for command in commands), commands
    # Every CLI call succeeded: no refusal was relayed to the person.
    assert [call for call in result["calls"] if call["exit"] != 0] == []


def test_each_assembled_turn_equals_the_twins_chat_turn(walked):
    _, result = walked
    comparison = result["comparison"]
    assert comparison["differences"] == []
    # Only texts that hold the synthetic Study's own figures match with their figures masked (the replay test lists them).
    assert comparison["exact"] > 150 and len(comparison["masked"]) == MASKED_TEXTS and comparison["repeated"] == 0
    assert not any(text.startswith(("Current step:", "The plan, in order:")) for text in comparison["masked"])
    # The named gaps: texts of the twin no chat tool serves on this head (the pull request's Debt), each still absent.
    assert result["gaps_served"] == []
    assert sorted({gap["name"] for gap in result["gaps"]}) == sorted([
        "\"No pause at this step\" at steps 7 and 10", "the end's \"What comes next\" text",
        "the conclusion's explanation at its adoption picker (step 14)", "the handoff pack's fold at the end",
        "the panel lines between the analyses of step 9 (the advance gives only the last)",
    ])


def test_the_chat_shows_the_step_card_before_each_results_picker(walked):
    """#589 item 1: the Exploration read, Variants, Model choice, Conclusion and the end each show the step's card in chat,
    right before their picker; no other pause does."""
    _, result = walked
    stream = result["walk"]["stream"]
    cards = [index for index, item in enumerate(stream) if item["kind"] == "card"]
    assert len(cards) == 5, cards
    for index in cards:
        assert stream[index]["text"] == f"fold: {card_fold.TITLE}"
        following = next(item for item in stream[index + 1:] if item["kind"] in ("picker", "card"))
        assert following["kind"] == "picker", following


def test_each_advance_report_ends_with_its_details_line(walked):
    _, result = walked
    details = result["walk"]["details"]
    # The models, the two variants, and the opening of the final test (B4 of §4.5).
    assert len(details) == 3
    assert all(re.search(r"Configuration \w+ · request \S+ · Observation set [0-9a-f-]{36}", line) for line in details)


def test_the_final_test_opens_only_through_the_extensions_modal(walked):
    _, result = walked
    assert result["modals"] == [["Open the final test once, for linear?", {"modal": True}, "Open the final test"]]


def test_the_recorded_decisions_carry_the_persons_words_and_channel(walked):
    study, _ = walked
    recorded = []
    for step in STEPS:
        rows = [row for row in decisions.history(study, question_id=f"journey:{step}") if row["applies"]]
        assert len(rows) == 1, step
        row = rows[0]
        assert row["author"] == "human" and row["words"]["authenticated"] is False, step
        recorded.append((row["words"]["texts"], row["words"]["channel"]))
    assert recorded == [([words], channel) for words, channel in _twin_words()]
    assert len(decisions.records(study)) == len(STEPS)


def test_after_the_opening_the_chat_writes_the_three_deliverables_and_the_notebook_reaches_the_conclusion(walked):
    """The person asks for each deliverable once the final test is opened (D-981 item D3): each is written, the notebook holds
    the Final test and Conclusion chapters, and no sealed row reaches a file or a chat answer."""
    study, result = walked
    folder = study.parent / f"{study.name} deliverables"
    files = {"lesson": "lesson.html", "notebook": "notebook.py", "workbench": "workbench.py"}
    assert [each["deliverable"] for each in result["deliveries"]] == list(files)
    assert [call for call in result["delivery_calls"] if call["exit"] != 0] == []
    for each in result["deliveries"]:
        assert f" is written at {folder / files[each['deliverable']]}." in each["answer"], each["answer"]
    notebook = (folder / "notebook.py").read_text(encoding="utf-8")
    assert "## Step 13: Final test" in notebook and "## Step 14: Conclusion" in notebook and "Not reached yet" not in notebook
    # The sealed rows are named synthetic-sealed-N: none is in a delivered file, a tool answer or a printed CLI output.
    shown = [*(path.read_text(encoding="utf-8") for path in folder.iterdir()), *(each["answer"] for each in result["deliveries"]),
             *(call["stdout"] for call in result["delivery_calls"])]
    assert [text[:80] for text in shown if "synthetic-sealed" in text] == []


def test_the_kept_calls_are_the_walks_own(walked):
    """`clients/vscode/test/cli/parity-chat/walk.json` is regenerated by `python tests/_parity_chat_walk.py`."""
    study, result = walked
    made = kept_calls(result, study)
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    assert [call["args"] for call in kept] == [call["args"] for call in made]
    assert [call["exit"] for call in kept] == [call["exit"] for call in made]
    for at, (old, new) in enumerate(zip(kept, made)):
        assert _same(json.loads(old["stdout"]), json.loads(new["stdout"])), (at, old["args"])
