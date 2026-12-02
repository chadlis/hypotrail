// "Ask the agent about this" and the copy buttons of the journey panel, ported from the companion's lib/bridge.js at 4ef4925.
// The panel prepares a question for the person's chat and puts it on the clipboard. It never sends anything: no language-model
// call, no chat submission, no CLI process. The text is one fixed English template that cites the object by kind and identifier
// and a label of identifiers and statuses only, never the person's words or a Study value. "Insert into the chat" is not
// offered (`chatInsert` is false, spec 8). G-2: the template names the Write sequence, not the companion's revision.

const DEFAULT_QUESTION = "Can you explain this and what it means for my study?";
const CLOSING = "This is a question, not a confirmation of anything.";
export const COPIED = "Copied. Paste it into the chat with your assistant.";
export const FAILED = "The question could not be copied. Nothing was sent.";
const MAX_QUESTION = 2000;
const RESULT_ID = /^[0-9a-f]{8,64}$/;
const EXECUTION_LABELS = new Map([
  ["interrupted", "interrupted"], ["suspected", "outcome unknown"], ["late", "late"], ["active", "running"],
]);

export type About = { kind: string; id: string };

const isPlain = (value: unknown): value is Record<string, any> => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const oneLine = (text: unknown): string => String(text).replace(/\s+/g, " ").trim();

// The label of a cited object: identifiers and statuses only, never a value. On the journey a step is named by its title and
// its state in the read.
export function labelOf(about: About, read: unknown): string {
  const steps = isPlain(read) && isPlain(read.steps) && Array.isArray(read.steps.list) ? read.steps.list : [];
  if (about.kind === "step" || about.kind === "decision") {
    const step = steps.find((each: any) => isPlain(each) && each.step === about.id);
    return step ? `${oneLine(step.title)}, ${String(step.state).replace(/_/g, " ")}` : "";
  }
  if (about.kind === "execution" && isPlain(read) && Array.isArray(read.todo)) {
    const runs = read.todo.filter((item) => item?.kind === "execution" && Array.isArray(item.runs)).flatMap((item) => item.runs);
    const run = runs.find((item) => item?.execution_id === about.id);
    return EXECUTION_LABELS.get(run?.state) ?? "";
  }
  return "";
}

// The identifier as the template shows it: the first 8 characters of a result id.
function shownId(about: About): string {
  return about.kind === "result" && RESULT_ID.test(about.id) ? about.id.slice(0, 8) : about.id;
}

// The prepared text, one fixed template:
//   Question about my Hypotrail study (<study folder name>), write <N> (Write sequence).
//   About: <kind> <id> (<label>).
//   My question: <typed question, or the default question>
//   This is a question, not a confirmation of anything.
export function template({ folder, sequence, about, label = "", question = "" }: { folder: string; sequence: unknown; about: About; label?: string; question?: string }): string {
  const typed = question.slice(0, MAX_QUESTION).trim();
  const tag = oneLine(label);
  return [
    `Question about my Hypotrail study (${oneLine(folder || "study")}), write ${Number.isSafeInteger(sequence) ? sequence : "?"} (Write sequence).`,
    `About: ${about.kind} ${oneLine(shownId(about))}${tag ? ` (${tag})` : ""}.`,
    `My question: ${typed || DEFAULT_QUESTION}`,
    CLOSING,
  ].join("\n");
}

// Put the text on the clipboard; the notice the page shows says whether it was copied.
export async function deliver(text: string, writeClipboard: ((text: string) => Thenable<void> | Promise<void>) | undefined): Promise<string> {
  try {
    if (typeof writeClipboard !== "function") throw new Error("no clipboard");
    await writeClipboard(text);
    return COPIED;
  } catch {
    return FAILED;
  }
}
