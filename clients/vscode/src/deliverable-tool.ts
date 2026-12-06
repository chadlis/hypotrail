// The chat writes a deliverable of the Study at any step (chadlis/hypotrail#590), the opened final test included: the lesson
// page, the Study notebook or the workbench, the last two as Marimo files. The tool chooses the file, beside the Study and never
// inside it, and starts the CLI's `report` with the run tool's guard, after the run tool's own checks of the Study (`runChecked`)
// but its scan of public_check Attempts: marked as the deliver tool's, the CLI admits them for these three files once the Study
// records the final test's opening.
//
// "the step 1 sample rows go in the notebook, not in the chat" (D-981 on chadlis/hypotrail#75): when no surface has shown the data
// card's sample yet, the first notebook of step 1 records it, under this chat's own request, and the look at the target is counted then.
import * as fs from "node:fs/promises";
import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { checkoutRoot, readJourney, runCommand, type Outcome } from "./bridge";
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
// The chat's own request id, one per Write sequence: a second call at the same sequence replays the first one's record.
const sampleRequest = (sequence: number): string => `chat-data-card-${sequence}`;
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

const SAMPLE = {
  recorded: "The data card's sample is recorded for the notebook by this chat: development rows drawn at random, target included, and the look at the target is counted once. Its rows are in the notebook, not in this chat.",
  reused: "The data card's sample was recorded meanwhile by another surface and is reused: no second look at the target is counted. Its rows are in the notebook, not in this chat.",
  unknown: "The data card's sample is recorded, by this chat or by another surface (the CLI gave this chat no usable answer), and the look at the target is counted once. Its rows are in the notebook, not in this chat.",
  confirm: "At this step it first records the data card's sample of development rows, target included, for the notebook: recording it counts the look at the target once, just before the notebook is written, and the look stays counted if that write then fails. If another surface has recorded the sample by then, that sample is reused and this chat counts no look. The rows go in the notebook, never in the chat.",
};

// What a failed read of the Study after the recording was: the read writes nothing.
function readFailure(outcome: Outcome): string {
  if (outcome.outcome === "refusal") return `the CLI refused the read, with exit code ${outcome.exit_code}: ${JSON.stringify(outcome.error)}`;
  if (outcome.outcome === "no_answer") return `the CLI gave no usable answer to the read: ${outcome.cause}`;
  return "the read was not sent to the CLI";
}

// The answer when this chat's recording of the sample did not succeed and no sample is known to be recorded: no notebook is written.
function sampleNotRecorded(kind: Kind, outcome: Outcome, read?: Outcome): string {
  const label = DELIVERABLES[kind].label;
  const reread = read === undefined ? "" : ` The Study could not be read again (${readFailure(read)}), so whether another surface recorded the sample is not known.`;
  if (outcome.outcome === "no_answer") {
    return `Whether the data card's sample is recorded is not known: the CLI gave no usable answer to its recording (${outcome.cause}).${reread} `
      + `The ${label} is not written. Read the Study again before trying again.`;
  }
  const why = outcome.outcome === "refusal" ? `The CLI refused it, with exit code ${outcome.exit_code}. Its error, as printed:\n${JSON.stringify(outcome.error)}` : "Nothing was sent to the CLI.";
  return `The data card's sample could not be recorded, so the ${label} is not written. This chat counted no look at the target.${reread} This tool does not start it again. Read the Study again before any other write. ${why}`;
}

function opening(kind: Kind, out: string): string {
  if (kind === "lesson") return `Open it in a browser: ${vscode.Uri.file(out).toString()} Reload an open page after a step to see the page written again.`;
  return `Open it with Marimo, which Hypotrail does not install: marimo edit --watch ${JSON.stringify(out)} (or uvx marimo edit --sandbox --watch ${JSON.stringify(out)}, which installs pandas and Altair for it). With --watch, the open notebook follows the file written again after each step; keep notes in a copy of it.`;
}

function response(kind: Kind, out: string, outcome: Outcome, sample?: keyof typeof SAMPLE): string {
  const label = DELIVERABLES[kind].label;
  switch (outcome.outcome) {
    case "success": {
      const report = (outcome.object.report ?? {}) as Record<string, unknown>;
      const kept = typeof report.kept_edits === "string" ? ` The copy the person had edited is kept at ${report.kept_edits}.` : "";
      return `The ${label} is written at ${out}.${kept}${sample ? ` ${SAMPLE[sample]}` : ""} ${opening(kind, out)}\nThe CLI printed:\n${JSON.stringify(outcome.object)}`;
    }
    case "refusal": {
      // The CLI's refusals come before anything is replaced. A technical error (exit 4) may come after the rename: its details
      // name the written file and the kept copy when the CLI knows them.
      const details = (outcome.error as { details?: Record<string, unknown> } | undefined)?.details ?? {};
      const again = "This tool does not start it again. Read the Study again before any other write.";
      const printed = `The CLI's error, as printed:\n${JSON.stringify(outcome.error)}`;
      if (typeof details.written === "string") {
        const kept = typeof details.kept_edits === "string" ? ` The file it replaced is kept at ${details.kept_edits}.` : "";
        return `The ${label} is written at ${details.written}, but the Write did not finish: it is not recorded as completed, so the Study does not list this file as delivered.${kept} ${again} ${printed}`;
      }
      if (outcome.exit_code === 4) {
        const copy = kind === "lesson" ? "" : ` A file it replaced, if any, is kept beside it as ${path.basename(out, ".py")}.user-edits-N.py.`;
        return `The Write of the ${label} did not finish: whether the file at ${out} was replaced is not known.${copy} Read the Study again before any other write. ${printed}`;
      }
      return `The CLI refused to write the ${label}, with exit code ${outcome.exit_code}. ${again} Its error, as printed:\n${JSON.stringify(outcome.error)}`;
    }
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
    // would record the sample asks even for an existing file, when VS Code shows confirmations.
    if (!input.sample && await fs.stat(input.out).then(() => true, () => false)) {
      return { invocationMessage: `Writing the ${DELIVERABLES[input.kind].label} again from the Study as last read` };
    }
    return { confirmationMessages: {
      title: `Write the ${DELIVERABLES[input.kind].label}?`,
      message: [
        `Study folder: ${JSON.stringify(input.study)}`,
        `File: ${JSON.stringify(input.out)}`,
        ...(input.sample ? [SAMPLE.confirm] : []),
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
    let sample: keyof typeof SAMPLE | undefined;
    if (input.sample) {
      const sequence = options.input.read_sequence as number;
      const recorded = await runCommand(ROOT, [
        "explore", `--study=${input.study}`, "--analysis=data_card", `--request-id=${sampleRequest(sequence)}`,
        `--read-sequence=${sequence}`, "--json",
      ]);
      // The notebook is written from the Study as it stands after the sample, at the Write sequence that recording made.
      const label = DELIVERABLES[input.kind].label;
      const after = await readJourney(ROOT, input.study, "data");
      if (after.outcome !== "success") {
        if (recorded.outcome !== "success") return text(sampleNotRecorded(input.kind, recorded, after));
        return text(`${SAMPLE.recorded} The Study could not be read again after that recording (${readFailure(after)}), so the ${label} is not written. Read the Study again before any other write.`);
      }
      // A refused write whose Study now holds a sample lost a race with another surface: that sample is reused, never drawn again.
      if (recorded.outcome !== "success" && after.object.sample === null) return text(sampleNotRecorded(input.kind, recorded));
      sample = recorded.outcome === "success" ? "recorded" : recorded.outcome === "refusal" ? "reused" : "unknown";
      const again = await runChecked({ study: input.study, command: "report", arguments: [`--${input.kind}`, `--out=${input.out}`], read_sequence: after.object.write_sequence }, true);
      if ("refusal" in again) return text(`${SAMPLE[sample]} The ${label} is not written: Refused (${again.refusal.code}): ${again.refusal.reason}`);
      // Only `recover` takes the run tool's recovery path: a report never reaches this line.
      if (!("args" in again)) return text(`${SAMPLE[sample]} The ${label} is not written: Refused (ARGUMENTS_NOT_VALID).`);
      args = again.args;
    }
    // The CLI writes into a folder that exists, so the folder is made first; a write that does not succeed leaves no folder of
    // its own behind. `rmdir` removes an empty folder only, so a file put there meanwhile keeps it.
    const created = await fs.mkdir(path.dirname(input.out), { recursive: true });
    const written = await runCommand(ROOT, args, true);
    if (created !== undefined && written.outcome !== "success") await fs.rmdir(created).catch(() => undefined);
    // A notebook that failed after the sample was recorded still says that the look is counted.
    const recordedFirst = sample !== undefined && written.outcome !== "success" ? `${SAMPLE[sample]}\n` : "";
    return text(recordedFirst + response(input.kind, input.out, written, sample));
  },
};

export { DELIVER };
