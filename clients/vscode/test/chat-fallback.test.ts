// The chat walk to the end of the journey, played as the guide prescribes when it asks in plain text instead of calling the picker.
//
// The walk is the scripted chat of `parity-walk.test.ts`, replayed through the registered chat tools on the CLI outputs kept under
// `test/cli/parity-chat/walk.json`. At each turn that would call the picker, the script writes the guide's plain-text pause instead, and
// the person types each reply (`chat-fallback.ts`). This shows what a guide that follows its file sends and what the tools record; it does
// not show what VS Code does when its picker tool is missing. No model is called.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { KEPT } from "./kept";
import { exit, recorder } from "./recorder";
import { invoke, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";
import { modalAnswers } from "./modal-answers";
import { levelLine } from "../src/person-only";
import { END_HANDOFF, END_PRESENT, END_QUESTION, personReplies, walkChat } from "./parity-chat";
import { MARK, plainTextPause, typedReplies, type Picker } from "./chat-fallback";

type Kept = { args: string[]; exit: number; stdout: string };
const CALLS: Kept[] = JSON.parse(fs.readFileSync(path.join(KEPT, "parity-chat", "walk.json"), "utf8"));
const GUIDE = fs.readFileSync(path.resolve(__dirname, "..", "..", "hypotrail-guide.agent.md"), "utf8");
const ADOPT = "I adopt this decision";
const CONTINUE = "Let's continue";
const CRITERION = "10% less error: if the mean baseline errs by E mpg on average, the model must err by at most 0.90 E mpg.";

async function pauses(t: TestContext): Promise<Picker[]> {
  const { studies: [study] } = workspace(t, ["study"]);
  recorder(t, ...CALLS.map((call) => exit(call.exit, call.stdout)));
  // The person opens the final test and records Model choice and Conclusion in the extension's modals; any other modal fails.
  stub.state.warningChoice = modalAnswers("Open the final test");
  const walk = await walkChat(invoke, study);
  return walk.stream.filter((item): item is Picker => item.kind === "picker");
}

// The bullet lines a plain-text pause ends with, and the text above them.
function split(text: string): { above: string; bullets: string[] } {
  const lines = text.split("\n");
  let first = lines.length;
  while (first > 0 && lines[first - 1].startsWith("- ")) first -= 1;
  return { above: lines.slice(0, first).join("\n").trimEnd(), bullets: lines.slice(first) };
}

test("without the picker, every pause to the end ends with its options, the core's recommendation marked as the guide writes it", async (t) => {
  const pickers = await pauses(t);
  assert.equal(pickers.length, 24);
  assert.equal(MARK, " (recommended)");
  const sent = pickers.map((picker) => split(plainTextPause(picker)));
  // Every label of an action or decision pause is one the guide names; a choice pause offers the engine's own values.
  const named = new Set(sent.flatMap(({ bullets }) => bullets).map((bullet) => bullet.slice(2).replace(MARK, "")).filter((label) => GUIDE.includes(`"${label}"`)));
  assert.deepEqual([...named].sort(), [ADOPT, "Change something", "Explain first", CONTINUE, END_HANDOFF, END_PRESENT].sort());
  // Through the fourteen steps the core marks "Let's continue" at each action pause, "I adopt this decision" at each decision, and the
  // success criterion's own option at its choice; two choice pauses and the end mark none. "Change something" and "Explain first" never.
  const marked = sent.map(({ bullets }) => bullets.filter((bullet) => bullet.endsWith(MARK)).map((bullet) => bullet.slice(2, -MARK.length)));
  assert.deepEqual(marked, [
    [CONTINUE], [CONTINUE], ...Array(7).fill([ADOPT]), [CRITERION], ...Array(4).fill([ADOPT]), [CONTINUE], [CONTINUE], [ADOPT], [],
    ...Array(3).fill([ADOPT]), [], [ADOPT], [],
  ]);
  assert.deepEqual(sent.at(-1)!.bullets, [`- ${END_PRESENT}`, `- ${END_HANDOFF}`]);
  assert.ok(sent.at(-1)!.above.endsWith(`\n\n${END_QUESTION}`));
});

test("after plain-text pauses, every reply is typed and recorded as relayed with the person's words whole, never as a picker pick", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, ...CALLS.map((call) => exit(call.exit, call.stdout)));
  // The person opens the final test and records Model choice and Conclusion in the extension's modals; any other modal fails.
  stub.state.warningChoice = modalAnswers("Open the final test");
  const replies = typedReplies(personReplies());
  await walkChat(invoke, study, replies.map((reply) => ({ ...reply })));
  const answers = calls.map((call) => call.args).filter((args) => args.includes("journey") && args.includes("answer"));
  assert.equal(answers.length, 12);
  assert.deepEqual(answers.map((args) => args.filter((arg) => arg.startsWith("--channel="))), Array(12).fill(["--channel=chat_relayed"]));
  assert.deepEqual(answers.map((args) => args.filter((arg) => arg.startsWith("--words="))), replies.map((reply) => [`--words=${reply.typed}`]));
  // The labels the person would have picked are among the typed words, copied exactly.
  assert.equal(replies.filter((reply) => reply.typed === ADOPT || reply.typed === CONTINUE).length, 9);
  // The modal at Model choice and at Conclusion names what it records: one of the typed replies, as typed and relayed.
  const recorded = stub.callsOf("showWarningMessage").map(({ args }) => args).filter(([message]) => String(message).startsWith("Record your Decision"));
  assert.deepEqual(recorded.map(([message]) => message), ["Record your Decision at Step 12/14 · Model choice?", "Record your Decision at Step 14/14 · Conclusion?"]);
  for (const [, options] of recorded) {
    const lines = (options as { detail: string }).detail.split("\n");
    assert.equal(lines.at(-1), levelLine(true));
    assert.equal(lines.filter((line) => replies.some((reply) => reply.typed === line)).length, 1, lines.join("\n"));
  }
});
