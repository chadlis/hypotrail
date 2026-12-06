// The guide's plain-text pause, played by a script for the turns where the picker tool is missing or its call fails.
//
// The guide prescribes it in section 4: the message the picker's question would hold, in the same order, ending with the options, one
// bullet each, the label word for word, and a mark after each option whose `recommended` is true. The mark is read from the guide file,
// so that the script says what the guide says. No model is called: this shows what a guide that follows its file sends, not what a model
// writes.
import * as fs from "node:fs";
import * as path from "node:path";
import type { Item } from "./parity-chat";

const GUIDE = fs.readFileSync(path.resolve(__dirname, "..", "..", "hypotrail-guide.agent.md"), "utf8");
const RULE = /When you ask in plain text, send the message the picker's question would hold, in the same order, and end it with the options, one bullet each: its `label` word for word, followed by "([^"]+)" only when its `recommended` is true\./;

function mark(): string {
  const found = RULE.exec(GUIDE);
  if (found === null) throw new Error(`The guide no longer says ${RULE}`);
  return found[1];
}

export const MARK = mark();

export type Picker = Extract<Item, { kind: "picker" }>;

// The plain-text message that takes the place of one picker call.
export function plainTextPause(picker: Picker): string {
  const options = picker.options.map((option) => `- ${option.label}${option.recommended ? MARK : ""}`);
  return `${picker.message ?? picker.question}\n\n${options.join("\n")}`;
}
