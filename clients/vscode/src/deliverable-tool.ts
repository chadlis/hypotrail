// The chat writes a deliverable of the Study at any step (chadlis/hypotrail#590), the opened final test included: the lesson
// page, the Study notebook or the workbench, the last two as Marimo files. The tool chooses the file, beside the Study and never
// inside it, and starts the CLI's `report` with the run tool's guard, after the run tool's own checks of the Study (`runChecked`)
// but its scan of public_check Attempts: marked as the deliver tool's, the CLI admits them for these three files once the Study
// records the final test's opening.
//
// "the step 1 sample rows go in the notebook, not in the chat" (D-981 on chadlis/hypotrail#75): before the first notebook of step 1,
// the tool records the sample as the panel does, a look at the target counted in the exposure ledger.
import * as fs from "node:fs/promises";
import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { checkoutRoot, readJourney, runCommand, type Outcome } from "./bridge";
import { writeSample } from "./journey/handlers/writes";
import { runChecked, studyOf } from "./tools";

type DeliverInput = { study?: unknown; deliverable?: unknown; read_sequence?: unknown };

const DELIVER = "hypotrail_deliver";
const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));
export const DELIVERABLES = {
  lesson: { file: "lesson.html", label: "lesson page" },
  notebook: { file: "notebook.py", label: "Study notebook (Marimo)" },
  workbench: { file: "workbench.py", label: "workbench (Marimo playground)" },
} as const;
type Kind = keyof typeof DELIVERABLES;

const isKind = (value: unknown): value is Kind => typeof value === "string" && Object.hasOwn(DELIVERABLES, value);

// The folder that receives a Study's deliverables: beside the Study folder, named after it.
export function deliveryFolder(study: string): string {
  return path.join(path.dirname(study), `${path.basename(study)} deliverables`);
}

function text(value: string): vscode.LanguageModelToolResult {
  return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(value)]);
}

type Checked = { study: string; kind: Kind; args: string[]; out: string; sample: boolean };

// Whether this write must first record step 1's sample: the notebook, at step 1, at the Write sequence the chat read, with no
// sample recorded yet. One recorded by the panel or by an earlier write is reused, so the look is counted once.
async function sampleToRecord(study: string, kind: Kind, sequence: unknown): Promise<boolean> {
  if (kind !== "notebook" || typeof sequence !== "number") return false;
  const [pause, data] = await Promise.all([readJourney(ROOT, study, "pause"), readJourney(ROOT, study, "data")]);
  if (pause.outcome !== "success" || data.outcome !== "success") return false;
  const current = (pause.object.steps as { current?: { step?: unknown } } | undefined)?.current?.step;
  return current === "discover_data" && data.object.sample === null
    && pause.object.write_sequence === sequence && data.object.write_sequence === sequence;
}

async function checked(input: DeliverInput): Promise<Checked | { refusal: string }> {
  if (!isKind(input.deliverable)) {
    return { refusal: `Refused (ARGUMENTS_NOT_VALID): deliverable must be one of ${JSON.stringify(Object.keys(DELIVERABLES))}. Nothing was started.` };
  }
  if (typeof input.study !== "string" || input.study === "") {
    return { refusal: "Refused (STUDY_NOT_FOUND): give study, the absolute folder of the Study found in this workspace. Nothing was started." };
  }
  const resolved = await studyOf(input.study, DELIVER);
  if ("refusal" in resolved) return { refusal: `Refused (STUDY_NOT_FOUND): ${resolved.refusal}` };
  const out = path.join(deliveryFolder(resolved.study), DELIVERABLES[input.deliverable].file);
  const result = await runChecked({ study: resolved.study, command: "report", arguments: [`--${input.deliverable}`, `--out=${out}`], read_sequence: input.read_sequence }, true);
  if ("refusal" in result) return { refusal: `Refused (${result.refusal.code}): ${result.refusal.reason} Nothing was started.` };
  if (!("args" in result)) return { refusal: "Refused (ARGUMENTS_NOT_VALID): Nothing was started." };
  return { study: result.study, kind: input.deliverable, args: result.args, out,
    sample: await sampleToRecord(result.study, input.deliverable, input.read_sequence) };
}

const SAMPLE_RECORDED = "The data card's sample is recorded for the notebook: development rows drawn at random, target included, a look at the target counted once in the exposure ledger. Its rows are in the notebook, not in this chat.";

function opening(kind: Kind, out: string): string {
  if (kind === "lesson") return `Open it in a browser: ${vscode.Uri.file(out).toString()} Reload an open page after a step to see the page written again.`;
  return `Open it with Marimo, which Hypotrail does not install: marimo edit --watch ${JSON.stringify(out)} (or uvx marimo edit --sandbox --watch ${JSON.stringify(out)}, which installs pandas and Altair for it). With --watch, the open notebook follows the file written again after each step; keep notes in a copy of it.`;
}

function response(kind: Kind, out: string, outcome: Outcome, sample = false): string {
  const label = DELIVERABLES[kind].label;
  switch (outcome.outcome) {
    case "success": {
      const report = (outcome.object.report ?? {}) as Record<string, unknown>;
      const kept = typeof report.kept_edits === "string" ? ` The copy the person had edited is kept at ${report.kept_edits}.` : "";
      return `The ${label} is written at ${out}.${kept}${sample ? ` ${SAMPLE_RECORDED}` : ""} ${opening(kind, out)}\nThe CLI printed:\n${JSON.stringify(outcome.object)}`;
    }
    case "refusal":
      return `The CLI refused to write the ${label}, with exit code ${outcome.exit_code}. This tool does not start it again. Read the Study again before any other write. Its error, as printed:\n${JSON.stringify(outcome.error)}`;
    case "no_answer":
      return `The CLI gave no usable answer (${outcome.cause}): ${contract.write_no_answer_words}. Read the Study again before any other write.`;
    case "client_refusal":
      return "Nothing was sent to the CLI.";
  }
}

export const deliverTool: vscode.LanguageModelTool<DeliverInput> = {
  async prepareInvocation(options) {
    const input = await checked(options.input);
    if ("refusal" in input) throw new Error(input.refusal);
    // Writing the same file again after a step only follows the Study: the person agreed to the file the first time. A write that
    // records the sample always asks.
    if (!input.sample && await fs.stat(input.out).then(() => true, () => false)) {
      return { invocationMessage: `Writing the ${DELIVERABLES[input.kind].label} again from the Study as last read` };
    }
    return { confirmationMessages: {
      title: `Write the ${DELIVERABLES[input.kind].label}?`,
      message: [
        `Study folder: ${JSON.stringify(input.study)}`,
        `File: ${JSON.stringify(input.out)}`,
        ...(input.sample ? ["At this step it first records the data card's sample of development rows, target included: a look at the target, counted once in the exposure ledger. The rows go in the notebook, never in the chat."] : []),
        "Continue: the CLI writes the file from the Study as last read and records its receipt in the Study."
          + (input.kind === "lesson" ? " An existing lesson page there is replaced." : " A copy of this file that you edited is kept beside it first."),
        "Cancel: nothing is written.",
      ].join("\n"),
    } };
  },
  async invoke(options, token) {
    const input = await checked(options.input);
    if ("refusal" in input) return text(input.refusal);
    if (token?.isCancellationRequested) return text("Refused (CANCELLED): nothing was written.");
    let args = input.args;
    if (input.sample) {
      const sequence = options.input.read_sequence as number;
      const recorded = await writeSample(ROOT, input.study, sequence);
      if (recorded.outcome !== "success") return text(response(input.kind, input.out, recorded));
      // The notebook is written from the Study as it stands after the sample, at the Write sequence that recording made.
      const after = await readJourney(ROOT, input.study, "data");
      if (after.outcome !== "success") return text(response(input.kind, input.out, after));
      const again = await runChecked({ study: input.study, command: "report", arguments: [`--${input.kind}`, `--out=${input.out}`], read_sequence: after.object.write_sequence }, true);
      if ("refusal" in again) return text(`Refused (${again.refusal.code}): ${again.refusal.reason} The data card's sample is recorded; the notebook is not written.`);
      if (!("args" in again)) return text("Refused (ARGUMENTS_NOT_VALID): The data card's sample is recorded; the notebook is not written.");
      args = again.args;
    }
    await fs.mkdir(path.dirname(input.out), { recursive: true });
    return text(response(input.kind, input.out, await runCommand(ROOT, args, true), input.sample));
  },
};

export { DELIVER };
