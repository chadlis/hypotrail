// The scripted chat walk of Parity v1 (T25, spec v2 §4.1, §4.2 and §6.4), replayed through the registered chat tools.
//
// The CLI calls the tools make are answered with the outputs the real CLI printed on the synthetic Auto MPG Study of
// `tests/_parity_late_walk.py`, kept under `test/cli/parity-chat/walk.json` by `tests/test_parity_chat_walk.py`, which runs the same walk
// on the real CLI. The script plays the guide's part with the read, answer and advance tools only; the person's picks and typed replies
// are the twin's own. No model is called (limit D-235: a model's own wording is not verified here).
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { KEPT } from "./kept";
import { modalAnswers } from "./modal-answers";
import { exit, recorder } from "./recorder";
import { FIRST, invoke, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";
import {
  AGAIN, collapsed, END_HANDOFF, END_PRESENT, END_QUESTION, GAPS, GUIDE_TOOLS, compare, gapsServed, masked, personReplies, twinChats, twinStream,
  sentences, unserialized, walkChat, type Item,
} from "./parity-chat";

type Kept = { args: string[]; exit: number; stdout: string };
// The twin's texts that hold one of the Study's own figures (rows, target mean, model errors, final error), matched with the figures masked.
const MASKED = [
  "Step 0, discover the data. The development set i", "k-fold cross-validation: the development set (31", "**Target distribution**: How the values of the t",
  "**Mean absolute error (MAE)**: The average size ", "Holdout (final test): rows sealed since the star", "Proposal on the conclusion: \"You adopt the linea",
  ...Array(2).fill("You adopt the linear model: on the final test it"), "Recorded · Conclusion · You adopt the linear mod",
];
const CALLS: Kept[] = JSON.parse(fs.readFileSync(path.join(KEPT, "parity-chat", "walk.json"), "utf8"));
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g;

async function replayed(t: TestContext) {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, ...CALLS.map((call) => exit(call.exit, call.stdout)));
  // The person opens the final test and records Model choice and Conclusion in the extension's modals.
  stub.state.warningChoice = modalAnswers("Open the final test");
  const walk = await walkChat(invoke, study);
  const args = calls.map((call) => call.args.slice(FIRST.length).map((argument) => argument.replace(study, "SCRATCH").replace(UUID, "UUID")));
  return { walk, args };
}

test("the scripted guide's chat equals the English twin's through the fourteen steps and the end", async (t) => {
  const { walk, args } = await replayed(t);
  // The tools started exactly the CLI calls the real walk made, in order.
  assert.deepEqual(args, CALLS.map((call) => call.args));
  assert.deepEqual([...new Set(walk.tools)].sort(), [...GUIDE_TOOLS].sort());
  const twin = twinStream();
  const comparison = compare(walk.stream, twin.stream);
  assert.deepEqual(comparison.differences, []);
  // The guide says "Recommended: …" as §4 part 4 asks, once: at step 6 the digest already holds that sentence, as the twin's does.
  assert.equal(comparison.repeated, 0);
  assert.ok(comparison.items > 100 && comparison.exact > 150, JSON.stringify(comparison));
  // Only the Study's own figures differ: never a position, a share of the criterion or a step count.
  assert.deepEqual(comparison.masked.map((text) => text.slice(0, 48)), MASKED);
  assert.deepEqual(gapsServed(walk, twin.gaps), []);
  assert.deepEqual([...new Set(twin.gaps.map((gap) => gap.name))].sort(), GAPS.map((gap) => gap.name).sort());
  // Each gap drops a bounded number of the twin's items: two "No pause" lines, four step 9 panel lines, and one item for each other gap.
  assert.equal(twin.gaps.length, GAPS.length + 1 + 3);
  // Every pause ends with its picker; the end offers the guide's two options, none recommended.
  const { message: end, ownWords: _, ...last } = walk.stream.at(-1) as Extract<Item, { kind: "picker" }>;
  assert.deepEqual(last, {
    kind: "picker", question: END_QUESTION,
    options: [{ label: END_PRESENT, recommended: false }, { label: END_HANDOFF, recommended: false }],
  });
  assert.ok(end?.endsWith(`\n\n${END_QUESTION}`), end);
  assert.equal(walk.stream.filter((item) => item.kind === "explain").length, 8);
  // The final test opens only through the extension's own modal (spec v2 §4.2). Model choice and Conclusion, the person's alone,
  // are recorded through it too, naming the step and the engine's words for the value.
  assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args: argv }) => argv), [
    ["Record your Decision at Step 12/14 · Model choice?", { modal: true, detail: [
      "You choose the linear model: it is the simplest configuration within one standard error of the best one, and it meets the success criterion on the development rows.",
      "Yes, I adopt the linear model, because it is the simplest within one standard error of the best.",
      "Recorded as: your decision, typed in the chat and relayed by the guide · not authenticated",
    ].join("\n") }, "Record"],
    ["Open the final test once, for linear?", { modal: true }, "Open the final test"],
    ["Record your Decision at Step 14/14 · Conclusion?", { modal: true, detail: [
      "You adopt the linear model: on the final test it is off by 5.80 mpg on average and the criterion fixed in advance is met, with its limits.",
      "On the 40 rows of the final test, set aside before any look, the linear model is off by 5.80 mpg on average. The criterion fixed in advance is met. The study says nothing about cars more recent than these data, nor about why: weight is associated with fuel efficiency, nothing more.",
      "Yes, I adopt the linear model, because the criterion fixed in advance is met on the final test, with its limits.",
      "Recorded as: your decision, typed in the chat and relayed by the guide · not authenticated",
    ].join("\n") }, "Record"],
  ]);
  // Each run report ends with its details line (B4 of §4.5): the models, the variants and the final test.
  assert.equal(walk.details.length, 3);
  assert.ok(walk.details.every((details) => details.split("\n").every((line) => (
    /^Configuration \w+ · request \S+ · Observation set UUID$/.test(line)
  ))), walk.details.join("\n"));
});

test("each picker's question is the whole pause message of spec v2 §4.1, its quoted block directly above the closed question", async (t) => {
  const { walk } = await replayed(t);
  const pickers = walk.stream.filter((item): item is Extract<Item, { kind: "picker" }> => item.kind === "picker");
  assert.equal(pickers.length, 24);
  for (const picker of pickers) {
    const message = picker.message ?? "";
    const closed = picker.question.split("\n").at(-1)!;
    assert.ok(message.endsWith(closed), message);
    const restatement = picker.question.split("\n\n");
    if (restatement.length > 1 && closed === "Do you adopt this decision?") {
      // A decision: "> " and the restatement, then the closed question, and the plan's position or the guide's return above them.
      assert.ok(message.endsWith(`\n\n> ${restatement.slice(0, -1).join("\n\n")}\n\n${closed}`), message);
      assert.match(message, /^(?:.+\n\n)?(?:Current step: .+ \(\d+ of 14\)\.|Here is the decision again\.)\n\n/s);
    }
  }
  // The guide's own words are at most 150 in each message; the engine's texts it relays are never shortened (guide §4). No sentence
  // is said twice in one message.
  assert.deepEqual(pickers.filter((picker) => picker.ownWords! > 150 || picker.ownWords! < 0).map((picker) => picker.message), []);
  assert.deepEqual(pickers.map((picker) => sentences(picker.message!)).filter((said) => new Set(said).size !== said.length), []);
  // The first message gives the plan recap and the step-0 digest above the data card's question.
  assert.match(pickers[0].message!, /^The plan, in order: .+\n\nStep 0, discover the data\. .+\n\nThe data card is shown\. Shall we move on/s);
});

test("the recorded Decisions carry the person's words verbatim with the picked or typed channel", async (t) => {
  await replayed(t);
  const written = CALLS.filter((call) => call.args[0] === "journey" && call.args[1] === "answer")
    .map((call) => JSON.parse(call.stdout).decision);
  const replies = personReplies();
  assert.equal(written.length, 12);
  assert.deepEqual(written.map((decision) => [decision.words.texts, decision.words.channel]), replies.map((reply) => (
    reply.typed === undefined ? [[reply.picked], "chat_choice"] : [[reply.typed], "chat_relayed"]
  )));
  assert.ok(written.every((decision) => decision.author === "human" && decision.words.authenticated === false));
  assert.deepEqual(written.map((decision) => decision.question_id), [
    "discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion", "preprocessing",
    "train_eda", "model_variant", "model_choice", "final_test", "conclusion",
  ].map((step) => `journey:${step}`));
  // The conclusion's text is recorded as the option, as the twin's end records it (figures masked: the Study is synthetic).
  const done = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en", "18-done.json"), "utf8"));
  assert.equal(masked(written.at(-1).option), masked(done.summary.decisions.conclusion.value.text));
  assert.equal(written.at(-1).option_id, "adopt_model");
});

test("the person's part is the twin's: the labels picked and the three replies typed at steps 12 to 14", () => {
  assert.deepEqual(personReplies(), [
    { picked: "Let's continue" }, ...Array(5).fill({ picked: "I adopt this decision" }), { picked: "I adopt this decision" },
    { picked: "Let's continue" }, { picked: "I adopt this decision" },
    { typed: "Yes, I adopt the linear model, because it is the simplest within one standard error of the best." },
    { typed: "Yes, I open the final test now, because my choices are fixed." },
    { typed: "Yes, I adopt the linear model, because the criterion fixed in advance is met on the final test, with its limits." },
  ]);
  assert.equal(AGAIN, "Here is the decision again.");
  assert.equal(twinChats().length, 15);
});

test("the comparison catches a changed word, a changed label, a lost recommendation and a missing turn, and masks only figures", () => {
  const twin = collapsed(twinStream().stream);
  const changed = (index: number, change: (item: Item) => Item): Item[] => twin.map((item, at) => (at === index ? change(item) : item));
  const text = twin.findIndex((item) => item.kind === "text" && item.text.startsWith("Proposal on the split"));
  const picker = twin.findIndex((item) => item.kind === "picker" && item.options.some((option) => option.recommended));
  assert.deepEqual(compare(twin, twin).differences, []);
  for (const stream of [
    changed(text, (item) => ({ ...item, text: (item as { text: string }).text.replace("five-fold", "ten-fold") })),
    changed(picker, (item) => ({ ...item, options: (item as { options: { label: string; recommended: boolean }[] }).options.map((option) => ({ ...option, recommended: false })) })),
    changed(picker, (item) => ({ ...item, options: (item as { options: { label: string; recommended: boolean }[] }).options.map((option) => ({ ...option, label: `${option.label}.` })) })),
    twin.filter((_, at) => at !== text),
  ]) {
    assert.equal(compare(stream, twin).differences.length, 1);
  }
  assert.deepEqual(compare(changed(text, (item) => ({ ...item, text: (item as { text: string }).text.replace(/\.$/, " 400.") })), changed(text, (item) => ({ ...item, text: (item as { text: string }).text.replace(/\.$/, " 318.") }))).differences, []);
  assert.equal(unserialized("A. [{'text': \"It's \"}, {'text': '3.69', 'path': 'x'}, {'text': ' mpg.'}]"), "A. It's 3.69 mpg.");
});

