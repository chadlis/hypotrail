// The guide's plain-text pause, played by a script for the turns where the picker tool is missing or its call fails.
//
// The guide prescribes it in section 4: the message the picker's question would hold, in the same order, ending with the options, one
// bullet each, the label word for word, and a mark after each option whose `recommended` is true. The mark is read from the guide file,
// so that the script says what the guide says. No model is called: this shows what a guide that follows its file sends, not what a model
// writes. The person's replies to those pauses are typed (`typedReplies`).
import * as fs from "node:fs";
import * as path from "node:path";
import type { Item, Reply } from "./parity-chat";

const GUIDE = fs.readFileSync(path.resolve(__dirname, "..", "..", "hypotrail-guide.agent.md"), "utf8");
const RULE = /When you ask in plain text, send the message the picker's question would hold, in the same order, and end it with the options, one bullet each: its `label` word for word, followed by "([^"]+)" only when its `recommended` is true\./;

function mark(): string {
  const found = RULE.exec(GUIDE);
  if (found === null) throw new Error(`The guide no longer says ${RULE}`);
  return found[1];
}

export const MARK = mark();

const TYPED = "- After a pause asked in plain text, every answer is typed, even one that copies a label exactly: call `hypotrail_answer` with `words`, the person's message whole and unchanged, so that it is recorded as relayed.";

// The person's replies when every pause is asked in plain text: a label they would have picked is typed, word for word.
export function typedReplies(replies: Reply[]): Reply[] {
  if (!GUIDE.includes(TYPED)) throw new Error(`The guide no longer says ${TYPED}`);
  return replies.map((reply) => ({ typed: reply.typed ?? reply.picked }));
}

export type Picker = Extract<Item, { kind: "picker" }>;

// The plain-text message that takes the place of one picker call.
export function plainTextPause(picker: Picker): string {
  const options = picker.options.map((option) => `- ${option.label}${option.recommended ? MARK : ""}`);
  return `${picker.message ?? picker.question}\n\n${options.join("\n")}`;
}
