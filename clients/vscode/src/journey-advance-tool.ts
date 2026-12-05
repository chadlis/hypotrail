// Copilot relays the planned work. The CLI owns the writers, their order and their refusals.
import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { advanceJourney, checkoutRoot, newRequestId, readJourney, type AdvanceProgress, type Outcome } from "./bridge";
import { showAdvanceProgress } from "./panel";
import { studyOf } from "./tools";

type AdvanceInput = { study?: unknown; read_sequence?: unknown };

const ADVANCE = "hypotrail_advance";
const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));

function refusal(code: string, message: string): string {
  return JSON.stringify({ ok: false, error: { code, message } });
}

async function checked(input: AdvanceInput): Promise<{ study: string; readSequence: number } | { refusal: string }> {
  if (typeof input.study !== "string" || input.study === "") {
    return { refusal: refusal("STUDY_NOT_FOUND", "Give the absolute folder of the Study found in this workspace.") };
  }
  const resolved = await studyOf(input.study, ADVANCE);
  if ("refusal" in resolved) return { refusal: refusal("STUDY_NOT_FOUND", resolved.refusal) };
  const sequence = input.read_sequence;
  if (typeof sequence !== "number" || !Number.isSafeInteger(sequence) || sequence < 0
      || Object.keys(input).some((key) => key !== "study" && key !== "read_sequence")) {
    return { refusal: refusal("ARGUMENTS_NOT_VALID", "Give only the Study folder and its last read Write sequence.") };
  }
  return { ...resolved, readSequence: sequence };
}

function record(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : undefined;
}

function planText(read: Record<string, unknown>): string {
  const pause = record(read.pause);
  const current = record(record(read.steps)?.current);
  const work = record(pause === undefined ? current?.work : pause.then);
  if (pause?.kind === "decision" || pause?.kind === "choice" || !Array.isArray(work?.commands) || work.commands.length === 0) {
    return "";
  }
  const text = work.text;
  if (typeof text === "string") return text;
  if (!Array.isArray(text)) return "";
  const lines = text.map((segment: unknown) => record(segment)?.text);
  return lines.every((line) => typeof line === "string") ? lines.join("") : "";
}

// The step and its planned commands, as the read gives them: "Step 9/14 · Exploration: 14 planned commands".
function stepLabel(read: Record<string, unknown>): string {
  const steps = record(read.steps);
  const current = record(steps?.current);
  const row = (Array.isArray(steps?.list) ? steps.list : []).map(record).find((each) => each?.step === current?.step);
  const name = typeof row?.name === "string" ? row.name : typeof current?.step === "string" ? current.step : "";
  const n = typeof current?.n === "number" ? current.n : row?.n;
  const total = steps?.total;
  return typeof n === "number" && typeof total === "number" ? `Step ${n}/${total} · ${name}` : name;
}

function plannedCount(read: Record<string, unknown>): number {
  const pause = record(read.pause);
  const work = record(pause === undefined ? record(record(read.steps)?.current)?.work : pause.then);
  return Array.isArray(work?.commands) ? work.commands.length : 0;
}

/** "Step 9/14 · Exploration · command 3 of 14: explore --analysis=mean_by --column=cylinders" (#589). */
export function progressLine(progress: AdvanceProgress): string {
  const step = progress.stepN !== null && progress.stepsTotal !== null ? `Step ${progress.stepN}/${progress.stepsTotal}` : "";
  const head = [step, progress.stepName ?? ""].filter((part) => part !== "").join(" · ");
  return `${head ? `${head} · ` : ""}command ${progress.index} of ${progress.total}: ${progress.command}`;
}

function relay(object: Record<string, unknown>): string {
  const progress = (Array.isArray(object.ran) ? object.ran : [])
    .map((item: unknown) => record(item)?.line)
    .filter((line): line is string => typeof line === "string");
  return [...progress, JSON.stringify(object)].join("\n");
}

function response(outcome: Outcome): string {
  if (outcome.outcome === "success") return relay(outcome.object);
  if (outcome.outcome === "refusal") return relay(outcome.object ?? { ok: false, error: outcome.error });
  if (outcome.outcome === "client_refusal") return refusal("ARGUMENTS_NOT_VALID", "The advance was not started.");
  return `The CLI gave no usable answer (${outcome.cause}): ${contract.write_no_answer_words}. Read the Study again.`;
}

export const advanceTool: vscode.LanguageModelTool<AdvanceInput> = {
  async prepareInvocation(options) {
    const input = await checked(options.input);
    if ("refusal" in input) throw new Error(input.refusal);
    const read = await readJourney(ROOT, input.study, "pause", "current");
    if (read.outcome !== "success") throw new Error(response(read));
    if (read.object.write_sequence !== input.readSequence) {
      throw new Error(refusal("STUDY_CHANGED", "Read the Study again before advancing."));
    }
    const plan = planText(read.object);
    if (plan === "") throw new Error(refusal("NOTHING_TO_ADVANCE", "No command can run before the next pause is answered."));
    const count = plannedCount(read.object);
    const label = stepLabel(read.object);
    return {
      // Shown in the chat while the work runs (#589).
      invocationMessage: `${label ? `${label}: ` : ""}running ${count} planned command${count === 1 ? "" : "s"}…`,
      confirmationMessages: { title: "Advance the Hypotrail Study?", message: plan },
    };
  },
  async invoke(options) {
    const input = await checked(options.input);
    if ("refusal" in input) return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(input.refusal)]);
    const study = input.study;
    // Command n of N, beside the chat while it runs and in the open panel of the Study (#589).
    const outcome = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Hypotrail" }, async (shown) => {
      let done = 0;
      try {
        return await advanceJourney(ROOT, study, input.readSequence, newRequestId(), (progress) => {
          const increment = Math.max(0, ((progress.index - 1 - done) / progress.total) * 100);
          done = progress.index - 1;
          shown.report({ message: progressLine(progress), increment });
          showAdvanceProgress(study, progress);
        });
      } finally {
        showAdvanceProgress(study, null);
      }
    });
    return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(response(outcome))]);
  },
};
