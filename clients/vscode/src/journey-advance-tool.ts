// Copilot relays the planned work. The CLI owns the writers, their order and their refusals.
import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { advanceJourney, checkoutRoot, newRequestId, readJourney, type Outcome } from "./bridge";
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
  const text = work.confirmation_text ?? work.text;
  if (typeof text === "string") return text;
  if (!Array.isArray(text)) return "";
  const lines = text.map((segment: unknown) => record(segment)?.text);
  return lines.every((line) => typeof line === "string") ? lines.join("") : "";
}

function relay(object: Record<string, unknown>): string {
  const progress = (Array.isArray(object.ran) ? object.ran : [])
    .map((item: unknown) => record(item)?.line)
    .filter((line): line is string => typeof line === "string");
  const after = object.panel_line_after;
  if (typeof after === "number" && Number.isInteger(after) && after > 0 && after <= progress.length &&
      Array.isArray(object.panel_line)) {
    const panel = object.panel_line.map((segment: unknown) => record(segment)?.text);
    if (panel.length && panel.every((part) => typeof part === "string")) {
      progress.splice(after, 0, panel.join(""));
    }
  }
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
    return { confirmationMessages: { title: "Advance the Hypotrail Study?", message: plan } };
  },
  async invoke(options) {
    const input = await checked(options.input);
    const text = "refusal" in input ? input.refusal : response(await advanceJourney(ROOT, input.study, input.readSequence, newRequestId()));
    return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(text)]);
  },
};
