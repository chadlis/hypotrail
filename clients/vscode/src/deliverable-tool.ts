// The chat writes a deliverable of the Study at any step (chadlis/hypotrail#590), the opened final test included: the lesson
// page, the Study notebook or the workbench, the last two as Marimo files. The tool chooses the file, beside the Study and never
// inside it, and starts the CLI's `report` with the run tool's guard, after the run tool's own checks of the Study (`runChecked`)
// but its scan of public_check Attempts: marked as the deliver tool's, the CLI admits them for these three files once the Study
// records the final test's opening.
import * as fs from "node:fs/promises";
import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { checkoutRoot, runCommand, type Outcome } from "./bridge";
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

async function checked(input: DeliverInput): Promise<{ study: string; kind: Kind; args: string[]; out: string } | { refusal: string }> {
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
  return { study: result.study, kind: input.deliverable, args: result.args, out };
}

function opening(kind: Kind, out: string): string {
  if (kind === "lesson") return `Open it in a browser: ${vscode.Uri.file(out).toString()} Reload an open page after a step to see the page written again.`;
  return `Open it with Marimo, which Hypotrail does not install: marimo edit --watch ${JSON.stringify(out)} (or uvx marimo edit --sandbox --watch ${JSON.stringify(out)}, which installs pandas and Altair for it). With --watch, the open notebook follows the file written again after each step; keep notes in a copy of it.`;
}

function response(kind: Kind, out: string, outcome: Outcome): string {
  const label = DELIVERABLES[kind].label;
  switch (outcome.outcome) {
    case "success": {
      const report = (outcome.object.report ?? {}) as Record<string, unknown>;
      const kept = typeof report.kept_edits === "string" ? ` The copy the person had edited is kept at ${report.kept_edits}.` : "";
      return `The ${label} is written at ${out}.${kept} ${opening(kind, out)}\nThe CLI printed:\n${JSON.stringify(outcome.object)}`;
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
    // Writing the same file again after a step only follows the Study: the person agreed to the file the first time.
    if (await fs.stat(input.out).then(() => true, () => false)) {
      return { invocationMessage: `Writing the ${DELIVERABLES[input.kind].label} again from the Study as last read` };
    }
    return { confirmationMessages: {
      title: `Write the ${DELIVERABLES[input.kind].label}?`,
      message: [
        `Study folder: ${JSON.stringify(input.study)}`,
        `File: ${JSON.stringify(input.out)}`,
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
    // The CLI writes into a folder that exists, so the folder is made first; a write that does not succeed leaves no folder of
    // its own behind. `rmdir` removes an empty folder only, so a file put there meanwhile keeps it.
    const created = await fs.mkdir(path.dirname(input.out), { recursive: true });
    const outcome = await runCommand(ROOT, input.args, true);
    if (created !== undefined && outcome.outcome !== "success") await fs.rmdir(created).catch(() => undefined);
    return text(response(input.kind, input.out, outcome));
  },
};

export { DELIVER };
