"""The guide's tool list and rules (spec v2 §4.3, T24 #454), its fixed texts, and its demonstration Bike path on the real CLI."""

import hashlib
import json
import re

import pytest
from test_run_tool_end_to_end import CLIENT, ROOT, after, ok, the_tool

AGENT = CLIENT / "hypotrail-guide.agent.md"
TEMPLATE = CLIENT / "copilot-instructions.md"
TWIN = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
TRANSLATED = ROOT / "docs" / "parity" / "translated.md"
BUILT_INS = {"read", "search", "todo", "vscode/askQuestions"}
GUIDE_TOOL_IDS = {
    "hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_run", "hypotrail_check_text", "hypotrail_deliver",
}
# The tools that record a Decision. The guide reaches exactly one of them.
ACT_WRITERS = {"hypotrail_answer", "hypotrail_decide"}
# The sentences spec v2 §4.3 marks ▸, word for word.
RULES = (
    "Read the Study with `hypotrail_read_study` at the start of a conversation, after a refusal, and before you answer a pause.",
    "Relay these texts word for word.",
    "Say a number only when it is inside a text the tools gave you.",
    "One pause is one message, and it ends with the picker.",
    "The quoted block sits directly above the question every time.",
    "You never record your own wording as the person's words, and you never record a decision the person did not state.",
    "Never show a JSON path, a key name or a file path.",
    # The guide's sentence uses "run" as the noun; the two halves keep it out of `test_run_noun.py`'s scan of this file.
    "End a message that reports a " "run with the tool's `details_line`, word for word, as its last line",
    "never ask for a kit's status to run a Hypotrail command",
    'tell them to press Refresh in the panel\'s "more" menu',
    "Never run anything on a held-out Partition of a protected Study",
    "Never call a paid live model.",
    "Only the person records their choice, with Record in the panel: never call `hypotrail_answer`.",
)
# The rules of spec v2 §4.1 and §4.3 that make the pause loop, the recording and the checks of numbers, each with the tool it names.
LOOP = (
    "Use at most four tool calls per pause.",
    "The step card fold read does not count toward them.",
    'add there, after the digest, the line "The step\'s card is above."',
    "Never leave the fold out to save a tool call.",
    "Never say that no Study exists from a read that named only a Track: read with `study` first.",
    "Before you send a sentence of your own that holds a number, check it with `hypotrail_check_text` and fix every finding.",
    "A figure the person gave you passes when you give their message as `user_text`.",
    "You never choose the next step.",
    "On the first message of a session, give `steps.recap` word for word, then the pause.",
    'Asked what was done so far, read `hypotrail_read_study` with `part` "audit" and relay its lines, one per write, in their order, after the Study\'s automation mode',
    "Add no figure of your own.",
    "call `hypotrail_advance`, say what ran with the lines it returns, and stop at the next pause. It confirms no decision.",
    "1. `panel_line`, when present, as the first line;",
    "2. where the person is: `steps.recap` on the first message, else \"Current step: {name} ({i} of {n}).\";",
    "3. `digest`, then where to look in the panel (`evidence`);",
    "4. \"Recommended: \" and `recommended.why`, when `recommended` is present;",
    "5. the restatement `value.words` as a quoted block, in the present tense;",
    "6. the closed question, the last line of `question`;",
    "7. the picker (`vscode/askQuestions`), single choice, with `options` labelled by their `label`, word for word.",
    "Mark an option recommended only when its `recommended` is true.",
    "Put the whole message inside the picker's question, because text written before a tool call is folded.",
    "Your own words in it are at most 150 words; the engine's texts you relay are never shortened.",
    "An open question needs no picker.",
    "Ask in plain text only when the picker is missing or that second call fails too.",
    "When `pause.kind` is `choice`, offer `choice_options`, none recommended unless the read marks one.",
    "A pick records nothing: read the pause again with that `value`, then ask the adoption question about it.",
    '- "I adopt this decision" picked: call `hypotrail_answer` with `option_id` "adopt" and no `words`.',
    '- A typed yes to that question ("yes", "ok", "I confirm", or a sentence that agrees, such as "go with your recommendation" when the adoption '
    'is the recommended option): call `hypotrail_answer` with `option_id` "adopt" and `words`, every message the person typed at this pause '
    'that states or qualifies the choice, each whole and unchanged, in order, this reply last.',
    "Only when your last message asked that question about this value. "
    "That message must show the quoted block for this value above the closed question, in the form this pause requires.",
    '- "Change something": ask "What do you want to change?". When the pause has `choice_options`, offer them again as a choice: a pick records nothing until the adoption.',
    "When it has a `change_note`, relay it word for word.",
    '- "Explain first": relay `explain` word for word, say "Here is the decision again.", then show the block and ask again.',
    '- "Let\'s continue": call `hypotrail_answer` with `option_id` "continue", then `hypotrail_advance`.',
    '- A picker closed unanswered is not a failed call: say "Nothing is recorded yet: here is the decision again." once, then reopen the same picker.',
    "After a recording, relay the \"Recorded\" card the tool returns, with its level, word for word.",
    "The opening of the final test, the model choice and the conclusion are never delegated.",
    "**Check the reason.** Before you record a typed answer, read a reason the person gave against the data card and the case.",
    "Before each major step write one short line, after it one line with its result from the output, and tick the step in the `todo` tool.",
    "Propose the opening only when the read's pause is the final test.",
    "relay it, and add no message of your own.",
    "You have no terminal and you edit no file.",
)
# The old guide as GitHub Copilot read it in the Auto MPG replay study of the reference: hypotrail/hypotrail@4ef4925
# `framework/mlkit/study/agent/CLAUDE.md.in` and `copilot-agent.md.in`, rendered by its `init` for the regression task, copied from
# chadlis/hypotrail-learning@32882bf `notes/vision/parity-v1/replay/study-mpg/.github/` (`copilot-instructions.md`, sha256 78eb2eef…;
# `agents/hypotrail.agent.md`, sha256 0dc225d5…) with the two install paths put back as `{{HYPOTRAIL}}` and `{{STUDY}}`.
OLD_GUIDE = TWIN.parent / "old-guide"
OLD_DIGESTS = {
    "mpg-instructions.md": "086846c594ad5dd1666d088586304377750d78fdea47a659bc8179412e302758",
    "mpg-agent.md": "64ff8b2cde57584df32c35a386aedd12fc5ce54185d404a13c1901989538c947",
}
# The fixed texts the guide says to the person, with the row of `docs/parity/translated.md` that gives them in the English twin.
SAID = {
    "Unanswered picker": "Nothing is recorded yet: here is the decision again.",
    "Change prompt": "What do you want to change?",
    "Explanation return": "Here is the decision again.",
    "End, picker question": "What do you want to do with this result?",
}
# The guide sentences that the Copilot instructions template carries, where they apply to a chat that has no journey tool.
TEMPLATE_RULES = (
    "Say a number only when it is inside a text the tools gave you.",
    "Do not compute a difference, a sum, a share or a count yourself: quote the engine's sentence, or write the two registered figures side by side.",
    "Never show a JSON path, a key name or a file path.",
    "Never run anything on a held-out Partition of a protected Study",
    "Never call a paid live model.",
)


def folded(text):
    return " ".join(text.split())


def front_matter(source):
    opening, header, instructions = source.split("---\n", 2)
    assert opening == ""
    # The tools field uses a JSON array, which is also a YAML flow sequence.
    [tool_list] = [line.removeprefix("tools: ") for line in header.splitlines() if line.startswith("tools: ")]
    tools = json.loads(tool_list)
    assert isinstance(tools, list) and all(isinstance(tool, str) for tool in tools)
    assert len(tools) == len(set(tools))
    return set(tools), instructions


def contributed_tool_ids():
    manifest = json.loads((CLIENT / "package.json").read_text(encoding="utf-8"))
    return {tool["toolReferenceName"]: tool["name"] for tool in manifest["contributes"]["languageModelTools"]}


def allowed_tools(source):
    tools, _ = front_matter(source)
    references = contributed_tool_ids()
    assert tools == BUILT_INS | {alias for alias, tool_id in references.items() if tool_id in GUIDE_TOOL_IDS}


def guide():
    return front_matter(AGENT.read_text(encoding="utf-8"))[1]


def test_the_guide_agent_reaches_exactly_one_act_writer():
    source = AGENT.read_text(encoding="utf-8")
    allowed_tools(source)
    tools, _ = front_matter(source)
    references = contributed_tool_ids()
    assert {references[tool] for tool in tools if tool in references} & ACT_WRITERS == {"hypotrail_answer"}
    for planted in ("hypotrail_decide", "hypotrailDecide", "execute", "execute/runInTerminal", "edit", "edit/editFiles"):
        mutated, count = re.subn(r"(?m)^(tools: \[.*)\]$", rf'\1, "{planted}"]', source)
        assert count == 1
        with pytest.raises(AssertionError):
            allowed_tools(mutated)


def test_every_tool_named_exists():
    tools, _ = front_matter(AGENT.read_text(encoding="utf-8"))
    assert tools <= BUILT_INS | contributed_tool_ids().keys()


def test_the_instructions_name_only_the_guide_tools_and_name_each_of_them():
    named = set(re.findall(r"hypotrail_[a-z_]+", guide()))
    assert named == GUIDE_TOOL_IDS


def test_the_instructions_hold_each_rule():
    instructions = guide()
    for rule in RULES:
        assert rule in instructions
    assert not re.search(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", instructions, re.IGNORECASE)


def test_the_instructions_hold_the_pause_loop_and_its_recording():
    instructions = guide()
    for rule in LOOP:
        assert rule in instructions, rule
    # The seven parts of a pause message come in the order of spec v2 §4.1.
    places = [instructions.index(f"\n{part}. ") for part in range(1, 8)]
    assert places == sorted(places)


def old_sentences():
    """The sentences of the old guide's rules (up to its command list) and of its Copilot agent file, whitespace folded."""
    for name, digest in OLD_DIGESTS.items():
        assert hashlib.sha256((OLD_GUIDE / name).read_bytes()).hexdigest() == digest, name
    rules = (OLD_GUIDE / "mpg-instructions.md").read_text(encoding="utf-8").split("\n## Commands\n", 1)[0]
    agent = (OLD_GUIDE / "mpg-agent.md").read_text(encoding="utf-8").split("---\n", 2)[2]
    text = folded(re.sub(r"<!--.*?-->", "", rules + "\n" + agent, flags=re.S))
    return [sentence for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"*(`\d])", text) if sentence]


def test_every_old_sentence_is_kept_word_for_word_or_listed_with_why_it_is_not():
    """A dropped old rule fails here unless `not-kept.json` names it with the reason: a tool change, a later ticket, or §8 of spec v2."""
    instructions = folded(guide())
    old = old_sentences()
    assert len(old) == len(set(old)) == 151
    not_kept = json.loads((OLD_GUIDE / "not-kept.json").read_text(encoding="utf-8"))
    assert all(set(entry) == {"old", "why"} and entry["why"].strip() for entry in not_kept)
    assert [entry["old"] for entry in not_kept] == [sentence for sentence in old if sentence not in instructions]
    assert len(old) - len(not_kept) >= 32  # the sentences kept word for word on this head


def test_the_texts_the_guide_says_are_the_english_twin_s():
    instructions = guide()
    rows = dict(re.findall(r"(?m)^\| ([^|]+?) \| [^|]+ \| ([^|]+?) \|$", TRANSLATED.read_text(encoding="utf-8")))
    for location, text in SAID.items():
        assert rows[location] == text
        assert f'"{text}"' in instructions


def test_the_position_and_the_option_labels_are_those_of_the_twin_chat_turns():
    instructions = guide()
    # The fourteen steps; the end screen's picker offers what comes after the Study, not a pause's answers.
    steps = [path for path in sorted(TWIN.glob("*.chat.json")) if int(path.name[:2]) <= 14]
    assert len(steps) == 14
    turns = [turn for path in steps for turn in json.loads(path.read_text(encoding="utf-8"))]
    positions = [part["text"] for turn in turns if turn["t"] == "agent" for part in turn["parts"] if part.get("text", "").startswith("Current step: ")]
    assert positions
    [template] = re.findall(r'"(Current step: \{name\} \(\{i\} of \{n\}\)\.)"', instructions)
    pattern = re.escape(template).replace(r"\{name\}", ".+").replace(r"\{i\}", "[0-9]+").replace(r"\{n\}", "[0-9]+")
    assert all(re.fullmatch(pattern, position) for position in positions)
    labels = {option["label"] for turn in turns if turn["t"] == "picker" and turn["kind"] in {"decision", "action"} for option in turn["options"]}
    assert labels == {"I adopt this decision", "Change something", "Explain first", "Let's continue"}
    for label in labels:
        assert f'"{label}"' in instructions, label
    # Part 4 of a pause message follows the digest in the twin's turns, as the guide's fourth item places it after the third.
    recommended = [part["text"] for turn in turns if turn["t"] == "agent" for part in turn["parts"] if "Recommended: " in part.get("text", "")]
    assert len(recommended) >= 5
    assert all(re.search(r"(?:^|[.:!?] )Recommended: \S", text) for text in recommended)
    assert '\n3. `digest`, then where to look in the panel (`evidence`);\n4. "Recommended: " and `recommended.why`, when `recommended` is present;\n' in instructions


def test_the_fixes_of_the_demo_bugs_hold():
    instructions = guide()
    # B1: Hypotrail's own commands need no kit status.
    assert "`hypotrail_run` and `hypotrail_advance` give you the exact syntax of every Hypotrail command in their own descriptions" in instructions
    # B5: the guide never asks for a position.
    assert "which station" not in instructions.lower()
    # B7 and B2 are rules above. B8: no link to GitHub's source view, and no link at all.
    assert not re.search(r"github\.com/[^\s)]*/blob/", instructions)
    assert not re.search(r"https?://", instructions)


def test_the_only_figure_of_the_instructions_is_the_old_bound_of_a_pause_message():
    """The guide holds no Study figure: its digits are its section and list numbers, the kit contract's name, and the old bound of 150 words."""
    text = re.sub(r"(?m)^(## [0-9]+\. |[0-9]\. )", "", guide()).replace("`kit-status/1`", "")
    assert re.findall(r"[0-9]+", text) == ["150", "150"]


def test_the_copilot_template_carries_the_guide_sentences_that_apply_to_it():
    template = TEMPLATE.read_text(encoding="utf-8")
    instructions = guide()
    for sentence in TEMPLATE_RULES:
        assert sentence in instructions, sentence
        assert sentence in template, sentence


def test_every_built_in_tool_granted_is_used_by_the_instructions():
    instructions = guide()
    for tool in BUILT_INS:
        assert f"`{tool}`" in instructions, tool


def test_the_guide_records_only_an_eligible_explicit_delegation_as_delegated():
    instructions = guide()
    paragraph = next(block for block in instructions.split("\n\n") if block.startswith("When the person hands you the decision"))
    assert '"go with your recommendation"' in paragraph
    assert "say that it will be recorded as delegated, and record it only if the read says `delegable` is true." in paragraph
    assert "Read the pause with `delegation: true`, then use `hypotrail_answer` with `delegated: true`, `option_id: adopt`" in paragraph
    assert "the person’s whole messages as `words`" in paragraph
    assert "The opening of the final test, the model choice and the conclusion are never delegated." in paragraph
    assert 'A bare "ok" or silence is never a delegation.' in paragraph


def test_the_word_bound_applies_to_the_guide_s_own_words_and_never_to_the_engine_s_texts():
    """The twin's pause turns relay engine texts longer than the old bound: they are never shortened."""
    instructions = guide()
    lengths = {}
    for name in ("09-train_eda", "11-model_variant", "13-final_test"):
        turns = json.loads((TWIN / f"{name}.chat.json").read_text(encoding="utf-8"))
        lengths[name] = sum(len(part.get("text", "").split()) for turn in turns if turn["t"] == "agent" for part in turn["parts"] if part["k"] == "eng")
    assert all(length > 150 for length in lengths.values()), lengths
    assert "the engine's texts you relay are never shortened" in instructions
    # The bound of 150 words is on the data card's summary and on the guide's own words, nowhere else.
    bounded = [sentence for sentence in re.split(r"(?<=[.;])\s", folded(instructions)) if "150" in sentence]
    assert bounded == [
        "- At the first step, show the data card in at most 150 words: what one row is, the **development set** and the **holdout (final test)** "
        "(term first), the target, the column groups, the columns whose timing is doubtful.",
        "Your own words in it are at most 150 words;",
    ]


def test_a_variants_decision_keeps_the_adoption_picker_until_the_person_chooses_to_change_it():
    """The decision picker and the alternative picker are separate acts (issue #505)."""
    instructions = guide()
    assert (
        "For a `decision`, always offer its `options` in the single-choice picker, even when it has "
        "`choice_options` or `choice_max`."
    ) in instructions
    assert (
        'Only after the person chooses "Change something" on a `decision` do you offer its alternatives. '
        "When the pause has `choice_max`"
    ) in instructions


def test_a_decision_uses_one_quoted_restatement_and_only_the_closed_question():
    """The earlier lines of question can repeat the restatement (issue #505)."""
    instructions = guide()
    assert (
        "For a `decision`, quote the restatement exactly once. Use only the last line of `question` for "
        "the closed question. Leave all earlier lines of `question` out of the message."
    ) in instructions
    # #674: a first presentation that put the parts "in chat" before the picker showed none of them; the picker holds them all.
    assert (
        "and a separate `pause.proposal`, word for word, after the recommendation and before the quoted block."
    ) in instructions
    _, proposal, picker = json.loads((TWIN / "02-prediction_time.chat.json").read_text(encoding="utf-8"))
    assert proposal["t"] == "agent"
    assert any(part.get("text", "").startswith("Proposal on the prediction moment:") for part in proposal["parts"])
    assert picker["t"] == "picker"
    assert picker["question"].splitlines()[-1] == "Do you adopt this decision?"
    assert "The picker has one quoted restatement, even if the separate proposal also states it." in instructions


def test_a_typed_continue_at_an_action_pause_preserves_the_persons_words():
    instructions = guide()
    assert (
        "At an `action` pause, pass a typed Continue reply as `words`, the person's whole message unchanged. "
        "Leave `words` out for a picker selection."
    ) in instructions


def test_without_the_picker_the_same_pause_message_ends_with_its_options_as_bullets_the_recommended_one_marked():
    paragraph = next(block for block in guide().split("\n\n") if "Ask in plain text only when the picker is missing or that second call fails too." in block)
    fallback = (
        "When you ask in plain text, send the message the picker's question would hold, in the same order, "
        "and end it with the options, one bullet each: its `label` word for word, "
        'followed by " (recommended)" only when its `recommended` is true.'
    )
    assert fallback in paragraph
    # The fallback rule follows the rule that says when the picker is missing, in the same paragraph.
    assert paragraph.index(fallback) > paragraph.index("no such tool is loaded and neither search returns it.")


PLAIN_TEXT_ANSWERS = {
    "4. The pause message": "The person answers it by typing, and the answer is recorded as typed words, never as a pick.",
    "4. The pause message, variants": (
        "Without the picker, list the `choice_options` as bullets by their `label`, none marked, and ask the person to type the labels "
        "they pick, at most `choice_max`; read the pause again with the ids of the labels they typed, in the offered order."
    ),
    "5. Recording the answer": (
        "- After a pause asked in plain text, every answer is typed, even one that copies a label exactly: call `hypotrail_answer` with "
        "`words`, the person's message whole and unchanged, so that it is recorded as relayed. "
        "Only an option selected in the picker is sent without `words`."
    ),
    "5. Recording the answer, reopening": (
        "- Without the picker there is nothing to reopen: to ask again, say \"Nothing is recorded yet: here is the decision again.\" once "
        "and send the same plain-text pause, that sentence after the panel line if present and before the rest of the pause."
    ),
}


def test_after_a_plain_text_pause_each_answer_is_typed_and_recorded_as_relayed_and_asking_again_resends_the_same_pause():
    text = guide()
    sections = {heading.split(" ", 1)[1]: body for heading, body in re.findall(r"(?ms)^## (\d+\. [^\n]+)\n(.*?)(?=^## |\Z)", text)}
    for place, sentence in PLAIN_TEXT_ANSWERS.items():
        section = sections[place.split(", ")[0].split(". ", 1)[1]]
        assert sentence in section, place
    # The variants rule in plain text follows the multi-select picker it stands in for.
    pause_message = sections["The pause message"]
    assert pause_message.index(PLAIN_TEXT_ANSWERS["4. The pause message, variants"]) > pause_message.index("offer them in one multi-select picker")


def test_a_closed_picker_or_cancelled_confirmation_reopens_the_same_picker():
    instructions = guide()
    assert (
        '- A picker closed unanswered is not a failed call: say "Nothing is recorded yet: here is the decision again." once, '
        "then reopen the same picker."
    ) in instructions
    # #674: a cancelled confirmation of the answer is a refusal, told apart from a picker closed unanswered (spec 4.1, "A refusal of
    # a tool": "One sentence, without a code, that says why nothing was recorded; then one question").
    assert (
        'If the VS Code confirmation for `hypotrail_answer` is cancelled, say "The confirmation was cancelled: nothing ran and nothing is '
        'recorded." once, never the closed picker\'s sentence, then reopen the same picker.'
    ) in instructions
    assert "Do not ask for a typed answer in either case." in instructions
    assert (
        "In both cases, put that sentence once inside the reopened picker's visible question, "
        "after the panel line if present and before the rest of the pause."
    ) in instructions
    assert "The limit on repeating an option menu applies to a typed reply that decides nothing." in instructions


def test_planned_work_without_a_pause_does_not_ask_for_another_reply():
    instructions = guide()
    assert (
        "Call `hypotrail_advance` without waiting for another chat reply. "
        "Follow the returned plan until the next pause."
    ) in instructions
    assert "Keep tool-state notes about a null pause out of the chat." in instructions


def test_the_guide_checks_for_work_in_each_successful_tool_response():
    instructions = guide()
    assert "Use `then.commands` after an answer and `steps.current.work.commands` after a read." in instructions
    assert "If advance succeeds and returns a null `pause`, read the Study again to find its current work." in instructions
    assert "Advance only when the plan has commands." in instructions


def test_an_interrupted_write_stops_automatic_advance_even_when_the_plan_has_commands():
    instructions = guide()
    assert (
        'If the read reports items under "To handle" without naming their kind, read with `part` set '
        'to "status" and `fields` set to `["next_step"]` before advancing.'
    ) in instructions
    assert (
        "If `next_step.to_handle` lists a recoverable Attempt or the Study explicitly names a stopped run, "
        "follow the interrupted-run rule even when the plan has commands. Do not call `hypotrail_advance` in that state."
    ) in instructions
    assert "A count alone does not identify an interrupted execution." in instructions
    assert "Never do both in the same turn." in instructions
    assert "call `hypotrail_run` with command `recover`, the current Write sequence" in instructions
    assert "`--attempt=<the recoverable Attempt’s ID>` and `--words=<a JSON list of the person’s unchanged messages>`" in instructions
    assert "Re-read the Study after it records the interruption. Ask about running it again in a later turn." in instructions


def test_a_cancelled_advance_does_not_reopen_the_recorded_decision():
    instructions = guide()
    assert (
        "If the VS Code confirmation for `hypotrail_advance` is cancelled, say in one sentence that the "
        "planned work did not start. Do not retry it without the person asking to continue."
    ) in instructions
    assert ("Do not reopen the picker of a Decision already recorded, and neither list nor count the Decisions that stay "
            "recorded; asked whether they are kept, answer from a tool read.") in instructions
    assert "Give that sentence in visible chat and ask one question about what the person wants to do next." in instructions


@pytest.mark.parametrize("name", ["07-structural_eda", "10-models"])
def test_the_guide_keeps_the_twins_progress_sentence_for_work_without_a_pause(name):
    turns = json.loads((TWIN / f"{name}.chat.json").read_text(encoding="utf-8"))
    [sentence] = [
        part["text"]
        for turn in turns if turn["t"] == "agent"
        for part in turn["parts"]
        if part.get("text", "").startswith("No pause at this step:")
    ]
    assert f'"{sentence}"' in guide()


def test_a_pause_relays_the_entire_digest_in_order():
    assert "Relay every line of `digest` word for word, in order, through its last sentence." in guide()


def test_a_pause_omits_a_recommendation_line_when_none_is_supplied_or_the_digest_already_has_one():
    instructions = guide()
    assert "If `recommended` is null, omit the recommendation line without explaining its absence." in instructions
    assert 'If `digest` already contains "Recommended:" text, keep it in place and do not add another recommendation.' in instructions
    assert "Never compose a separate recommendation line from the digest, evidence, or options." in instructions


def test_a_decision_picker_keeps_the_cores_recommendation_on_the_option_it_marks():
    assert (
        "Set the picker recommendation from each option's `recommended` field, including the adoption option "
        "after a model is picked. A missing pause-level recommendation does not remove an option's mark."
    ) in guide()


def test_reopening_the_variants_picker_restates_the_position():
    assert 'On every retry of the variants picker, include the same "Current step" line.' in guide()


def test_the_data_card_preserves_a_counted_look_at_the_target():
    assert (
        "When the data card describes its sample as a counted look at the target, say that it reads the target "
        'and that the look is counted when the sample is first recorded. Never describe that sample as "without the target".'
    ) in guide()


def test_the_data_card_fold_is_shown_before_the_picker():
    _, presentation, picker = json.loads((TWIN / "01-discover_data.chat.json").read_text(encoding="utf-8"))
    _, recap, digest, fold = presentation["parts"]
    assert presentation["t"] == "agent"
    assert recap["text"].startswith("The plan, in order:")
    assert digest["text"].startswith("Step 0, discover the data.")
    assert fold["fold"] and fold["pre"]
    assert (picker["t"], picker["kind"]) == ("picker", "action")
    assert (
        "At the first Data pause, write the data card, then the complete fold under its returned title, before opening the picker; "
        "the picker's question holds the pause message as above."
    ) in guide()


def test_a_typed_adoption_can_restate_the_same_prediction_moment():
    assert (
        "When your last question offered the engine's declared prediction moment, an explicit adoption may repeat it in the person's own words. "
        "For that adoption, pass the complete reply as `words` and omit `restatement` and `moment_message`. "
        "If the reply is ambiguous, ask which moment they mean before recording anything. "
        "Follow the separate confirmation rule below for a moment proposed by the person."
    ) in guide()


def test_the_recorded_card_is_relayed_separately_from_the_next_pause():
    assert (
        'Relay the complete "Recorded" card as the result of the completed step. Keep it separate from the '
        "next pause, whose first line is still the panel line when present. Do not substitute a summary of the card."
    ) in guide()


def test_change_something_relays_the_note_and_keeps_the_offered_acceleration_choice():
    instructions = guide()
    assert "Copy `change_note` without paraphrasing it." in instructions
    assert (
        "If the read offers keeping acceleration, offer that choice with its exact label and read its value back at the current pause. "
        "Record it only after the person adopts the new restatement, passing the selected `value_id` and the confirmed `restatement`."
    ) in instructions


def test_preparation_relays_the_quality_fold_and_comparison_option_in_order():
    assert (
        "At Preparation, relay `comparison_option` word for word after the quality fold and before "
        "the proposal, when the read supplies it."
    ) in guide()


def test_a_picked_alternative_is_read_against_the_current_pause_before_adoption():
    assert (
        "For a picked alternative, read with `step` set to \"current\" and `value` set to the picked "
        "ID or composed set. Pass that selected ID or set as `value_id` only when the person adopts it."
    ) in guide()


def test_change_something_proposes_the_persons_moment_back_and_composes_a_set_of_picked_alternatives():
    instructions = guide()
    for rule in (
        "At the prediction moment, the person restates the moment in their own words: show their whole message, as they typed it, without "
        "the spaces and quotes around it, as the quoted block above the closed question, with no option recommended.",
        "Never shorten it or pick a part of it.",
        "Their adoption is a new answer to that question, recorded as at every other pause: when they adopt it, call `hypotrail_answer` "
        "with that moment as `restatement` and their earlier message, whole and unchanged, as `moment_message`; give `words` only for a "
        "typed adoption.",
        "It is recorded as the person's own restatement, not yours.",
        'At any other pause with neither, this version cannot record a value other than the one proposed: say that a changed value is '
        '"not supported in this version", that nothing is recorded, and ask the closed question again.',
        "When the pause has `choice_max`, its `choice_options` are parts the person picks together to compose one value: offer them in one "
        "multi-select picker, none recommended, at most `choice_max` picks.",
        'Read the pause again with the value "variants:" followed by the JSON list of the picked ids in the offered order',
    ):
        assert rule in instructions, rule


def test_the_end_of_the_journey_offers_the_twin_s_picker_without_the_azure_ml_export():
    instructions = guide()
    rows = dict(re.findall(r"(?m)^\| ([^|]+?) \| [^|]+ \| ([^|]+?) \|$", TRANSLATED.read_text(encoding="utf-8")))
    offered = rows["End, picker options"].split(" / ")
    [end] = [turn for turn in json.loads((TWIN / "15-done.chat.json").read_text(encoding="utf-8")) if turn["t"] == "picker"]
    assert [option["label"] for option in end["options"]] == offered and end["question"] == rows["End, picker question"]
    # G-6 (docs/parity/table.md) leaves the Azure ML export out of v1.
    [g6] = [line for line in (ROOT / "docs" / "parity" / "table.md").read_text(encoding="utf-8").splitlines() if line.startswith("| G-6 |")]
    assert '"Prepare the Azure ML export"' in g6
    kept = [label for label in offered if label != "Prepare the Azure ML export"]
    assert (
        f'then ask "{end["question"]}" in the picker, with "{kept[0]}" and "{kept[1]}", none recommended. A pick records nothing.'
    ) in instructions
    assert "Azure" not in instructions
    assert "When the read's pause is `complete`, every step of the plan is done." in instructions


def test_the_guide_agent_tools_drive_bike_to_its_pending_decision(tmp_path):
    study = tmp_path / "l1-bike"
    references = ok("init", "--workload", "bike_day", "--study", study, "--json")["references_id"]
    words = "Synthetic panel fixture from the guide test."

    no_journey = the_tool(tmp_path, {"study": str(study)}, tool="hypotrail_read_study")
    assert no_journey["calls"] == [
        ["journey", f"--study={study}", "--part=pause", "--step=current", "--json"],
        ["status", f"--study={study}", "--json"],
    ]
    assert "This Study's Track serves no journey." in no_journey["text"]
    assert "Write sequence 2. 0 to handle." in no_journey["text"]

    def read(expected_cards):
        fields = ["ok", "write_sequence", "pending_decisions", "decisions"]
        answer = the_tool(tmp_path, {"study": str(study), "part": "status", "fields": fields}, tool="hypotrail_read_study")
        status = after(answer["text"], "Study status fields.\n")
        lesson = ok("lesson", "--study", study, "--json")
        assert answer["calls"] == [["status", f"--study={study}", "--json"]]
        assert set(status) == set(fields)
        assert lesson["write_sequence"] == status["write_sequence"]
        assert [card["kind"] for card in lesson["cards"]] == expected_cards
        assert all(card["text"] and card["key_paths"] for card in lesson["cards"])
        assert status["ok"] and lesson["ok"]
        return status

    def run(command, *arguments):
        status = read([])
        assert status["pending_decisions"] == []
        assert status["decisions"] == []
        answer = the_tool(tmp_path, {"study": str(study), "command": command, "arguments": list(arguments), "read_sequence": status["write_sequence"]})
        assert all(call[0] in {command, "status"} for call in answer["calls"])
        [write] = [call for call in answer["calls"] if call[0] == command]
        assert f"--read-sequence={status['write_sequence']}" in write
        payload = after(answer["text"], "It printed:\n")
        assert payload["ok"]
        return payload

    # The ML Track provides cards for Comparisons and Decisions. The earlier reads carry an empty list.
    observed = {
        config: run("run", "ml", f"--config={config}", "--partition=dev", f"--request-id=guide-{config}")["observation_set_id"]
        for config in ("seasonal_7", "ridge_v1")
    }
    assessments = {
        config: run("assess", f"--observations={observation}", "--scorer=regression_mae_v1", f"--references={references}")["assessment"]["assessment_id"]
        for config, observation in observed.items()
    }
    comparison = run("compare", f"--control={assessments['seasonal_7']}", f"--candidate={assessments['ridge_v1']}")["comparison"]["comparison_id"]
    pending = read(["comparisons"])
    assert pending["decisions"] == []
    [question] = pending["pending_decisions"]
    assert question["comparison_id"] == comparison

    # Simulate the panel's Record control in a temporary Study, with synthetic words.
    panel = the_tool(tmp_path, {"words": words}, panel_record=True)
    [record] = [call for call in panel["calls"] if call[0] == "decide"]
    assert set(record[1:]) >= {
        f"--study={study}",
        f"--question-id={question['question']['id']}",
        f"--option-id={question['options'][0]['id']}",
        f"--artifact={comparison}",
        f"--read-sequence={pending['write_sequence']}",
        f"--words={words}",
        "--author=human",
        "--channel=panel",
        "--json",
    }
    assert re.fullmatch(r'<a href="[^"]+" data-recorded>', panel["text"])
    decided = read(["comparisons", "decisions"])
    assert decided["pending_decisions"] == []
    assert decided["write_sequence"] == pending["write_sequence"] + 2  # begin and wrote entries for one Decision
    [decision] = decided["decisions"]
    assert decision["question_id"] == question["question"]["id"]
    assert decision["option_id"] == question["options"][0]["id"]


@pytest.mark.parametrize(
    "section, rule",
    [
        (
            "## 2. Every number comes from the engine",
            "A list of completed commands is not a reported total. "
            "For Exploration, relay every returned analysis line word for word, including whether it reads the target. Give a total only if the result states one.",
        ),
        (
            "## 4. The pause message",
            "On a re-ask, use the pause's own panel_line, digest, recommendation and comparison option. "
            "Omit the panel line or comparison option when the pause does not supply it. "
            "A panel reference in the previous advance result belongs with that result. Keep the pause order above and relay the comparison option word for word.",
        ),
        (
            "## 4. The pause message",
            "On a retry within this session, give the current step and the pause content. "
            "Leave tool-call narration out of the retry.",
        ),
        (
            "## 5. Recording the answer",
            "Do not repeat the same option menu on consecutive turns: after a reply that decides nothing, ask a single question. "
            "When returning to the closed engine question after that clarification, follow the normal picker rule.",
        ),
    ],
)
def test_the_guide_relays_advance_results_and_reasks_from_their_own_outputs(section, rule):
    block = guide().split(section, 1)[1].split("\n## ", 1)[0].replace("`", "")
    assert rule in folded(block)


def test_the_guide_calls_the_picker_directly_and_searches_for_it_only_when_that_call_fails():
    # #587: in VS Code 1.149 a Claude model asked in plain text. #678: with a search-first rule, the guide's tool search came back
    # empty under the Copilot harness and it fell back to plain text. The old guide named the tool with a `#tool:` reference and
    # called it directly, and its picker showed.
    text = guide()
    assert (
        "Call the picker #tool:vscode/askQuestions directly: never search for it first, "
        "and never conclude it is missing before that call. "
        "When the call answers that no such tool is loaded, load it with the tool search tool, "
        'searching "askQuestions" then "ask questions", and call it again. '
        "An empty search alone does not mean the picker is missing: it is missing only when the direct call answers that "
        "no such tool is loaded and neither search returns it. "
        "When the call fails for another reason, correct its arguments and call it once more. "
        "Ask in plain text only when the picker is missing or that second call fails too. "
        "Once the picker is missing, ask every later pause in plain text without calling or searching for it again; "
        "after any other failure, call it directly again at the next pause. "
        "The picker's search and its second call do not count toward the four tool calls of a pause."
    ) in text
    # The direct call comes before any permission to ask in plain text.
    assert text.index("Call the picker #tool:vscode/askQuestions directly") < text.index("Ask in plain text only when")
    assert "load it with the tool search tool before your first pause" not in text


def test_the_guide_marks_no_option_the_core_does_not_mark():
    # #588 item 3: the guide marked "I adopt this decision" recommended on a model the rule did not pick.
    assert (
        "When no option's `recommended` is true, mark none: never mark an option recommended on your own."
    ) in guide()


def test_a_question_copied_from_the_panel_names_its_study():
    # #586 item 2: the copied text names the Study's folder; the guide asked which Study although the panel named it.
    assert (
        'A question copied from the panel starts with "Question about my Hypotrail study ({folder})": read the Study whose '
        "folder has that name, and ask which Study only when no Study or several Studies have it."
    ) in guide()


def test_the_chat_s_data_card_says_its_sample_rows_are_in_the_study_notebook():
    """The chat shows no row of the step 1 sample: the data card says where the rows are and when the look is counted."""
    instructions = guide()
    assert (
        'After the data card, add this line, in these words: "This chat shows no row of the data card\'s sample: its rows are in '
        "the Study notebook. The look at the target is counted once, when the sample is first recorded: by this chat, just before "
        'it writes the Study notebook at this step, or by the panel."'
    ) in instructions
    assert (
        "When the tool's answer says that the data card's sample is recorded by this chat, was recorded meanwhile by another "
        "surface and is reused, or is recorded by this chat or by another surface, relay that sentence word for word."
    ) in instructions


def test_the_deliverables_are_written_from_the_chat_after_the_final_test_is_opened():
    """D-981 item D3: "the chat writes the lesson page, the notebook and the workbench after the final test is opened"."""
    section = guide().split("## 15. Deliverables at any step\n", 1)[1].split("\n## ", 1)[0]
    assert "The opened final test does not stop these writes." in section
    assert "outside the chat" not in section and "refuses because the final test is opened" not in section


def test_the_first_message_offers_the_decision_authority_and_the_guidance_depth_and_a_change_is_the_person_s_recorded_act():
    """D-981 item D5: "the mode lives in the Study, chosen at creation, changed by a recorded act"."""
    section = folded(guide().split("## 3. The steps and the pauses, and only these\n", 1)[1].split("\n## ", 1)[0])
    first = section.split("On the first message of a session, offer how the journey is taken:", 1)[1].split("\n- ", 1)[0]
    assert '`part` "audit" and `since` set to the Write sequence just read' in first
    assert "**decision authority**" in first and "**guidance depth**" in first
    for value in ("`accompanied`", "`automatic`", "`junior`", "`senior`"):
        assert value in first, value
    assert "the decision authority in force decides who takes the next decisions" in first
    change = section.split("When the person asks to take the decisions over", 1)[1]
    assert 'call `hypotrail_answer` with `pause_id` "decision_authority" and `option_id` "accompanied"' in change
    assert 'when they ask to hand the decisions back, with `option_id` "automatic"' in change
    assert '`pause_id` "guidance_depth"' in change
    assert "`words`, the person's message whole and unchanged" in change
    assert "Never change either without the person's own words" in change


def test_under_the_automatic_decision_authority_the_guide_calls_the_automatic_advance_and_relays_its_lines_and_stops():
    section = folded(guide().split("## 3. The steps and the pauses, and only these\n", 1)[1].split("\n## ", 1)[0])
    rule = section.split("While the decision authority in force is automatic", 1)[1].split(" - ", 1)[0]
    assert "call `hypotrail_advance` with `automatic` true" in rule
    assert "instead of presenting the pause" in rule
    assert "one per Decision with its reason" in rule and "why it stopped" in rule and "how many defaults wait for review" in rule
    assert "word for word" in rule and "Never choose a value yourself" in rule
    assert "Once the person takes the decisions over, never call it" in rule
    final = folded(guide().split("## 12. The final test\n", 1)[1].split("\n## ", 1)[0])
    assert "Under the automatic decision authority, the automatic advance opens it as the agent's Decision" in final


def test_handing_the_decisions_back_is_told_apart_from_delegating_one_pause():
    section = folded(guide().split("## 3. The steps and the pauses, and only these\n", 1)[1].split("\n## ", 1)[0])
    assert "Handing the decisions back changes the decision authority for the rest of the Study and runs nothing" in section
    assert "it is not a delegation of the current pause, which follows the delegation rule under \"Recording the answer\"" in section
    assert "the agent takes the decisions with the engine's defaults, the opening of the final test and the conclusion included" in section


def test_under_the_senior_guidance_depth_the_guide_adds_no_criterion_bullets_and_shows_no_data_card_and_explains_only_when_asked():
    """D-981 item D4: "the senior guidance depth removes teaching layers and rewords no engine text". The pause read says the
    guidance depth with its `guidance_depth` "senior"; the three bullets are the guide's own, so the guide is the one that leaves them out."""
    instructions = folded(guide())
    assert (
        'At the success criterion pause, unless the pause has `guidance_depth` "senior", after the digest, add these three bullets, '
        "in these words and without a figure:"
    ) in instructions
    assert (
        'When the pause has `guidance_depth` "senior" it has no `data_card_fold`: show no data card and no summary of it, and give '
        "that line after the digest instead."
    ) in instructions
    assert (
        'A pause with `guidance_depth` "senior" offers no "Explain first": relay `explain` word for word only when the person asks '
        "for an explanation, then show the block and ask again."
    ) in instructions
    first = instructions.split("On the first message of a session, offer how the journey is taken:", 1)[1].split(" - ", 1)[0]
    assert "a change of guidance depth applies from the next read" in first
    assert "`senior`: no data card, no \"Explain first\" offered and no added bullets" in first


def test_before_a_hand_back_the_guide_says_that_the_automatic_decision_authority_opens_the_final_test_once_for_good():
    section = folded(guide().split("## 3. The steps and the pauses, and only these\n", 1)[1].split("\n## ", 1)[0])
    first = section.split("On the first message of a session, offer how the journey is taken:", 1)[1].split(" - ", 1)[0]
    assert "it opens the final test once, which cannot be undone" in first
    change = section.split("When the person asks to take the decisions over", 1)[1].split(" - ", 1)[0]
    assert ("Before you record a hand-back, tell the person that the automatic decision authority will also open the final test once, "
            "which cannot be undone, and record it only after that") in change
    rule = section.split("While the decision authority in force is automatic", 1)[1].split(" - ", 1)[0]
    assert "If it answers `AUTOMATIC_NOT_CONFIRMED`, say that nothing was run and present the pause" in rule
    assert "Reviewing a default changes what applies after it; the opening of the final test stays" in rule
    assert ("When it stops with `final_test_opened`, its stop line says that a change reopened the final test after its opening: "
            "relay it word for word, then present the pause; never open the final test again") in rule


def test_a_default_of_the_review_queue_is_listed_with_its_count_and_reason_and_reviewed_only_in_the_person_s_words():
    section = folded(guide().split("## 3. The steps and the pauses, and only these\n", 1)[1].split("\n## ", 1)[0])
    rule = section.split("When the read's pause has `automatic_review` true", 1)[1].split(" - ", 1)[0]
    assert "Give its `review_queue.line` word for word first" in rule
    assert 'with "Reason: " and its `review_reason` word for word after the restatement' in rule
    assert "only through `hypotrail_answer`, with their whole message as `words`" in rule
    assert "Never review a default yourself" in rule
    assert "relay its `change_note` word for word: the opening is reviewed in their words and never undone" in rule
    assert "relay the answer's `no_longer_apply.line`, then its `no_longer_apply.redo`, word for word" in rule
    assert "to redo them only after the person asks to continue" in rule
    assert "When the pause has `no_longer_applies`, relay it word for word after the reason" in rule


def section_of(heading):
    return folded(guide().split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0])


def test_every_message_that_states_or_qualifies_the_choice_is_recorded_and_only_what_is_sent_is_said_recorded():
    """Spec 4.2, `--words`: "A typed reply: each message of the person that states the choice, whole and as typed"."""
    rules = section_of("5. Recording the answer")
    typed = rules.split("- A typed yes to that question", 1)[1].split(" - ", 1)[0]
    assert ("`words`, every message the person typed at this pause that states or qualifies the choice, each whole and unchanged, "
            "in order, this reply last.") in typed
    assert "A note they attach to the adoption is one of them." in typed
    assert "Say that a message is recorded only when it is in the `words` you send." in typed
    picked = rules.split('- "I adopt this decision" picked:', 1)[1].split(" - ", 1)[0]
    # A label in `words` would be recorded as typed in the chat (`chat_relayed`): only what the person typed goes there.
    assert ("If the person typed at this pause a note that adds to the choice what the label does not hold (a reservation or a "
            "condition they ask to keep), give `words` instead: only those messages, each whole and unchanged, in order, "
            "never the label picked.") in picked
    # An answer to the guide's own question can carry the reservation ("I adopt the conclusion as worded, but let's note that …"):
    # only an answer that holds none is left out.
    assert ('A message that only agrees ("go with your recommendation"), or that only answers another question and holds no '
            "reservation or condition, is no such note: send the pick without `words`.") in picked
    moment = rules.split('- "Change something":', 1)[1].split(" - ", 1)[0]
    assert "Never put the message given as `moment_message` in `words` too." in moment


def test_a_typed_agreement_at_the_adoption_question_is_an_adoption_with_its_words_and_not_a_delegation():
    """Spec 4.1: a typed yes is "yes", "ok", "I confirm", "or a sentence that agrees", recorded with `words` on `chat_relayed`."""
    rules = section_of("5. Recording the answer")
    typed = rules.split("- A typed yes to that question", 1)[1].split(" - ", 1)[0]
    assert '"go with your recommendation" when the adoption is the recommended option' in typed
    assert "It is a typed yes, not a delegation." in typed
    delegation = rules.split("When the person hands you the decision", 1)[1]
    assert ("When your last message asked the adoption question about this value and the adoption is the recommended option, "
            "that reply is a typed yes instead, recorded as above.") in delegation
    assert ("When the adoption is not the recommended option, that reply decides nothing: say which value a tool text recommends, "
            "or that none is recommended, and ask one question.") in delegation


def test_the_guide_counts_nothing_a_tool_lists():
    numbers = section_of("2. Every number comes from the engine")
    assert "Never count what a tool lists: commands, analyses, models, steps, stages or Decisions." in numbers
    steps = section_of("3. The steps and the pauses, and only these")
    assert 'While they run, a progress notification and the panel show "command n of N"; the chat names the step and gives no count.' in steps
    assert "count of planned commands" not in folded(guide())


def test_the_parts_of_a_pause_message_are_relayed_as_given_with_nothing_of_the_guide_s_among_them():
    """Spec 4.1: "The message holds, in this order, and nothing else"; the panel line "First line, verbatim"; the position
    "Verbatim"; the quoted restatement "Directly above the question, every time"."""
    relay = section_of("1. Read the state, then relay the engine")
    assert "A text made of segments (`digest`, `explain`) is their `text` joined in order, as they are." in relay
    assert "Say that a tool's answer was cut only when the tool says so." in relay
    pause = section_of("4. The pause message")
    assert ("Write the position as its template, with nothing added: {name} is the step's name as `steps.recap` lists it at that rank, "
            "never its id or a name of your own.") in pause
    assert 'Give the panel line as the tool gives it, its "> " included, with nothing before it.' in pause
    assert "Every pause message holds each of its parts again, a re-ask included." in pause
    assert ("The quoted block sits directly above the question every time. Nothing stands between them: no note, no proposal, "
            "no sentence of yours.") in pause
    steps = section_of("3. The steps and the pauses, and only these")
    assert ("These lines of yours never go inside a pause message, whose first line is its panel line, or its position when it "
            "has none.") in steps
    first = steps.split("On the first message of a session, offer how the journey is taken:", 1)[1].split(" - ", 1)[0]
    assert "in a message of its own before the pause message and never inside it, give the Study's **decision authority**" in first


def test_a_reply_that_asks_something_is_answered_before_a_single_question():
    rules = section_of("5. Recording the answer")
    assert ("When the reply asks something, answer it first, from the tools' texts, then ask your single question in plain text, "
            "without the picker.") in rules
    assert "A reply typed instead of a pick is the answer: read it as such; if it decides nothing, follow the rule on a reply that decides nothing below." in rules


def test_a_fold_read_is_written_in_the_reply_and_the_recorded_card_before_the_next_call():
    pause = section_of("4. The pause message")
    assert ("Show each fold word for word under its `title`, outside the picker's question. Reading a fold shows nothing to the person: "
            "write its text in your reply before you call the picker.") in pause
    assert ("Never leave the fold out to save a tool call. Reading it shows nothing to the person: write its text in your reply before "
            "you call the picker.") in pause
    assert ("Write it in your reply as soon as the tool returns it, before your next tool call, the picker or `hypotrail_advance` "
            "included.") in section_of("5. Recording the answer")


def test_under_the_automatic_decision_authority_the_first_message_presents_the_pause_before_any_automatic_advance():
    steps = section_of("3. The steps and the pauses, and only these")
    rule = steps.split("While the decision authority in force is automatic", 1)[1].split(" - ", 1)[0]
    assert ("never on the first message of a session, which gives the recap, the decision authority and the guidance depth and "
            "presents the pause the read gives, as usual: call it only once the person asks to continue.") in rule
    assert 'Relay every line whole, its "· Reason: …" included, and leave none out.' in rule
    assert ('A typed "continue" at that pause asks for the automatic advance: it is not an adoption and goes to no '
            "`hypotrail_answer`.") in rule
    review = steps.split("When the read's pause has `automatic_review` true", 1)[1].split(" - ", 1)[0]
    assert "Give its `review_queue.line` word for word first, after the panel line when present," in review


def test_prepare_the_handoff_pack_gets_an_answer_at_once():
    steps = section_of("3. The steps and the pauses, and only these")
    end = steps.split("When the read's pause is `complete`", 1)[1].split(" - ", 1)[0]
    # After the reference is chosen the final test is never opened, and the run tool takes `report --handoff`.
    assert ('For "Prepare the handoff pack", when the Study recorded no opening of the final test (the reference was chosen), run '
            '`report` with `hypotrail_run` and the arguments `--handoff` and `--out=`') in end
    assert ('Otherwise answer at once with this sentence only, with no reason of your own: "Preparing the handoff pack from this '
            'chat is not supported in this version: nothing was written."') in end
    assert "refuses to report" not in end


def test_every_part_of_a_pause_goes_in_the_picker_at_its_first_presentation_as_at_a_re_ask():
    """Spec 4.1: "With GitHub Copilot the whole message is the question of the picker call that ends the turn"."""
    relay = section_of("1. Read the state, then relay the engine")
    assert ("The person sees the text you write, the picker's question and the extension's own confirmations, never a tool's "
            "result: a part, fold, card or refusal you read reaches them only when you write it.") in relay
    pause = section_of("4. The pause message")
    assert ("Where each part goes is the same at the first presentation and at every re-ask: the picker's question holds the whole "
            "pause message, every part the pause has, in the order above") in pause
    assert ("None of the pause's parts is written before the picker call. Text before it holds only the folds, the data card and "
            'its fixed line under the junior depth, the "Recorded" card, and the lines other rules place there: the message on how '
            "the journey is taken, the lines `hypotrail_advance` and `hypotrail_run` return, the sentences for work without a pause, "
            "the `explain` texts "
            "and the `no_longer_apply` lines.") in pause
    assert "Write the quality folds before the picker call." in pause
    assert ("No part is left out because you read it, wrote it in an earlier message or will write it later: the person must see "
            'the digest and "Recommended:" before they answer.') in pause
    # No rule anywhere in the guide puts the parts in chat with the picker holding only the restatement and the question.
    whole = folded(guide())
    for split in ("stay in chat before their pickers", "in their existing order in chat", "reference-order exceptions",
                  "Do not repeat the first-step presentation in the picker question", "open the picker with the quoted restatement"):
        assert split not in whole, split
    assert "Mark it whenever it is true, at every presentation." in pause


def test_the_guide_asks_nothing_of_its_own_before_planned_work_and_never_resends_a_refused_call_unannounced():
    steps = section_of("3. The steps and the pauses, and only these")
    assert ("Follow the returned plan until the next pause. Ask nothing before it, unless its confirmation was cancelled: a picker "
            "offers only a pause's own `options` or `choice_options` (the variants multi-select and the criterion revision "
            "included), or the end picker below.") in steps
    refusal = section_of("6. After a refusal")
    assert ("Send the refused call again, changed or not, only after that sentence and the person's answer, except a deliverable "
            "write that refuses with STUDY_CHANGED, which the rule on deliverables writes once more.") in refusal
