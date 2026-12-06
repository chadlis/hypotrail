// The chat walk to the end of the journey with the picker tool missing: each pause ends with the guide's plain-text options.
//
// The walk is the scripted chat of `parity-walk.test.ts`, replayed through the registered chat tools on the CLI outputs kept under
// `test/cli/parity-chat/walk.json`. At each turn that would call the picker, the script sends the guide's plain-text pause instead
// (`chat-fallback.ts`). No model is called.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { KEPT } from "./kept";
import { exit, recorder } from "./recorder";
import { invoke, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";
import { END_HANDOFF, END_PRESENT, END_QUESTION, walkChat } from "./parity-chat";
import { MARK, plainTextPause, type Picker } from "./chat-fallback";

type Kept = { args: string[]; exit: number; stdout: string };
const CALLS: Kept[] = JSON.parse(fs.readFileSync(path.join(KEPT, "parity-chat", "walk.json"), "utf8"));
const ADOPT = "I adopt this decision";
const CONTINUE = "Let's continue";
const CRITERION = "10% less error: if the mean baseline errs by E mpg on average, the model must err by at most 0.90 E mpg.";

async function pauses(t: TestContext): Promise<Picker[]> {
  const { studies: [study] } = workspace(t, ["study"]);
  recorder(t, ...CALLS.map((call) => exit(call.exit, call.stdout)));
  stub.state.warningChoice = "Open the final test";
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

test("without the picker, every pause to the end sends the picker's message and ends with its options, the recommended one marked", async (t) => {
  const pickers = await pauses(t);
  assert.equal(pickers.length, 24);
  assert.equal(MARK, " (recommended)");
  const sent = pickers.map((picker) => split(plainTextPause(picker)));
  // The same message the picker's question would hold, in the same order, then nothing but the options.
  sent.forEach(({ above }, at) => assert.equal(above, pickers[at].message, above));
  // Each option is one bullet, its label word for word, in the order offered; the mark follows exactly the options the core recommends.
  sent.forEach(({ bullets }, at) => assert.deepEqual(
    bullets, pickers[at].options.map((option) => `- ${option.label}${option.recommended ? " (recommended)" : ""}`),
  ));
  // Through the fourteen steps the core marks "Let's continue" at each action pause, "I adopt this decision" at each decision, and the
  // success criterion's own option at its choice; two choice pauses and the end mark none. "Change something" and "Explain first" never.
  const marked = sent.map(({ bullets }) => bullets.filter((bullet) => bullet.endsWith(MARK)).map((bullet) => bullet.slice(2, -MARK.length)));
  assert.deepEqual(marked, [
    [CONTINUE], [CONTINUE], ...Array(7).fill([ADOPT]), [CRITERION], ...Array(4).fill([ADOPT]), [CONTINUE], [CONTINUE], [ADOPT], [],
    ...Array(3).fill([ADOPT]), [], [ADOPT], [],
  ]);
  assert.deepEqual(sent.at(-1), {
    above: pickers.at(-1)!.message, bullets: [`- ${END_PRESENT}`, `- ${END_HANDOFF}`],
  });
  assert.ok(sent.at(-1)!.above.endsWith(`\n\n${END_QUESTION}`));
});
