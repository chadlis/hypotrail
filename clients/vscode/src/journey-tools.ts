import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { answerJourney, checkoutRoot, newRequestId, readJourney, type Outcome } from "./bridge";
import { findStudies, workspaceFolders } from "./studies";

type AnswerInput = {
  study?: unknown;
  pause_id?: unknown;
  option_id?: unknown;
  value_id?: unknown;
  words?: unknown;
  read_sequence?: unknown;
};

type Refusal = { code: string; message: string };
type RecordValue = Record<string, unknown>;

const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));
const READ_AGAIN = "Read the Study again.";
const OPEN_FINAL_TEST = "Open the final test";

const object = (value: unknown): RecordValue | undefined =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? value as RecordValue : undefined;
const nonempty = (value: unknown): value is string => typeof value === "string" && value.length > 0;
const records = (value: unknown): RecordValue[] =>
  Array.isArray(value) ? value.map(object).filter((row): row is RecordValue => row !== undefined) : [];

function text(value: unknown): string {
  if (typeof value === "string") return value;
  return records(value).map((segment) => typeof segment.text === "string" ? segment.text : "").join("");
}

function reply(text: string): vscode.LanguageModelToolResult {
  return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(text)]);
}

function refusalText(refusal: Refusal): string {
  return `Refused (${refusal.code}): ${refusal.message}`;
}

function fromCli(outcome: Exclude<Outcome, { outcome: "success" }>, writing: boolean): Refusal {
  if (outcome.outcome !== "refusal") {
    return {
      code: "NO_ANSWER",
      message: writing ? `The CLI's outcome is unknown. ${READ_AGAIN}` : `The CLI gave no usable answer to the read. ${READ_AGAIN}`,
    };
  }
  const error = object(outcome.error);
  const code = nonempty(error?.code) ? error.code : "NO_ANSWER";
  const message = nonempty(error?.message) ? error.message : "The CLI refused the command.";
  if (!writing && code === "UNSUPPORTED_CAPABILITY") return { code: "NO_JOURNEY", message: "This Study's Track does not serve a journey." };
  const readAgain = writing && code === "STUDY_CHANGED" && !message.includes(READ_AGAIN);
  return { code, message: readAgain ? `${message} ${READ_AGAIN}` : message };
}

const badArgument = { code: "ARGUMENTS_NOT_VALID", message: "Give a valid pause, option, words and Write sequence." };
const stalePause = { code: "PAUSE_NOT_WAITING", message: "This pause is no longer waiting. Read the Study again." };
const unoffered = { code: "OPTION_NOT_OFFERED", message: "This pause does not offer that answer." };
const finalTestUnconfirmed = { code: "FINAL_TEST_NOT_CONFIRMED", message: "The final test was not confirmed." };
const finalTestChanged = { code: "STUDY_CHANGED", message: `The Study changed. ${READ_AGAIN}` };

function validWords(words: unknown): words is string[] | undefined {
  return words === undefined
    || (Array.isArray(words) && words.length > 0 && words.every(nonempty)
      && words.reduce((count, message) => count + [...message].length, 0) <= contract.words_limit_characters);
}

type Ready = {
  study: string;
  pause: RecordValue;
  steps: RecordValue[];
  final: boolean;
  label: string;
  optionDescription: unknown;
  pauseId: string;
  optionId: string;
  valueId?: string;
  words?: string[];
  readSequence: number;
};

function isFinalPause(pause: RecordValue): boolean {
  const position = object(pause.position);
  return pause.id === "final_test" || position?.step_id === "final_test" || position?.n === 13;
}

function finalProposal(ready: Ready): { configuration: string; snapshot: string } | undefined {
  const modelChoice = ready.steps.find((step) => step.step === "model_choice");
  const decision = object(modelChoice?.decision);
  if (!nonempty(decision?.option_id) || !nonempty(decision?.decision_id)) return undefined;
  const snapshot = JSON.stringify([
    ready.study, ready.readSequence, decision.decision_id, decision.option_id,
    ready.pauseId, ready.optionId, ready.valueId, ready.label, ready.optionDescription, ready.words,
    ready.pause.position, ready.pause.value, ready.pause.question, ready.pause.proposal, ready.pause.cited_ids,
  ]);
  return { configuration: decision.option_id, snapshot };
}

// The CLI checks the live pause again under its writer lock. These checks supply the confirmation and keep a refused choice
// from reaching the final-test modal.
async function check(input: AnswerInput): Promise<Ready | Refusal> {
  const study = typeof input.study === "string" && path.isAbsolute(input.study) ? path.resolve(input.study) : undefined;
  if (!study || !(await findStudies(workspaceFolders())).includes(study)) {
    return { code: "STUDY_NOT_FOUND", message: "Give the absolute path of a Study in this workspace." };
  }
  const current = await readJourney(ROOT, study, "pause", "current");
  if (current.outcome !== "success") return fromCli(current, false);
  const { pause_id, option_id, value_id, words, read_sequence } = input;
  if (!nonempty(pause_id) || !nonempty(option_id) || (value_id !== undefined && !nonempty(value_id))
      || !validWords(words) || typeof read_sequence !== "number" || !Number.isSafeInteger(read_sequence) || read_sequence < 0) {
    return badArgument;
  }
  let pause = object(current.object.pause);
  if (!pause || pause.id !== pause_id || !["action", "decision", "choice"].includes(String(pause.kind))) return stalePause;
  let final = isFinalPause(pause);
  let selectedSequenceChanged = false;
  if (option_id === "change") return { code: "OPTION_RECORDS_NOTHING", message: "What do you want to change?" };
  if (option_id === "explain") return { code: "OPTION_RECORDS_NOTHING", message: "Show the explanation, then offer the pause again." };

  if (value_id !== undefined && value_id !== object(pause.value)?.id) {
    if (!records(pause.choice_options).some((choice) => choice.id === value_id)) return unoffered;
    const selected = await readJourney(ROOT, study, "pause", pause_id, value_id);
    if (selected.outcome !== "success") return fromCli(selected, false);
    pause = object(selected.object.pause);
    if (!pause || pause.id !== pause_id || pause.kind !== "decision") return stalePause;
    final ||= isFinalPause(pause);
    selectedSequenceChanged = selected.object.write_sequence !== read_sequence;
  }

  const option = records(pause.options).find((candidate) => candidate.id === option_id);
  if (!nonempty(option?.label)
      || (pause.kind === "action" ? option_id !== "continue" || value_id !== undefined : pause.kind !== "decision" || option_id !== "adopt")
      || (value_id !== undefined && value_id !== object(pause.value)?.id)) {
    return unoffered;
  }
  if (final && (current.object.write_sequence !== read_sequence || selectedSequenceChanged)) return finalTestChanged;
  const steps = records(object(current.object.steps)?.list);
  return {
    study, pause, steps, final, label: option.label, optionDescription: option.description,
    pauseId: pause_id, optionId: option_id, valueId: value_id, words, readSequence: read_sequence,
  };
}

function confirmation(ready: Ready): string {
  const position = object(ready.pause.position);
  const name = ready.steps.find((step) => step.step === ready.pauseId)?.name;
  const where = position && nonempty(name) ? `Step ${position.n}/${position.total} · ${name}` : "Current step";
  const statement = text(object(ready.pause.value)?.words) || text(ready.pause.question);
  const mode = ready.words === undefined ? "picked" : "typed";
  return [where, statement, ...(ready.words ?? [ready.label]),
    `Recorded as: your decision, ${mode} in the chat and relayed by the guide · not authenticated`].join("\n");
}

export const answerTool: vscode.LanguageModelTool<AnswerInput> = {
  async prepareInvocation(options) {
    const ready = await check(options.input);
    if ("code" in ready) throw new Error(refusalText(ready));
    return { confirmationMessages: { title: "Record this Decision in the Hypotrail Study?", message: confirmation(ready) } };
  },

  async invoke(options, token) {
    const ready = await check(options.input);
    if ("code" in ready) return reply(refusalText(ready));
    if (ready.final) {
      const proposal = finalProposal(ready);
      if (!proposal || token.isCancellationRequested
          || await vscode.window.showWarningMessage(`Open the final test once, for ${proposal.configuration}?`, { modal: true }, OPEN_FINAL_TEST) !== OPEN_FINAL_TEST
          || token.isCancellationRequested) {
        return reply(refusalText(finalTestUnconfirmed));
      }
      const refreshed = await check(options.input);
      if (token.isCancellationRequested) return reply(refusalText(finalTestUnconfirmed));
      if ("code" in refreshed) return reply(refusalText(refreshed));
      if (!refreshed.final || finalProposal(refreshed)?.snapshot !== proposal.snapshot) {
        return reply(refusalText(finalTestChanged));
      }
    }
    const outcome = await answerJourney(ROOT, ready.study, {
      pauseId: ready.pauseId, optionId: ready.optionId, valueId: ready.valueId, words: ready.words,
      requestId: newRequestId(), readSequence: ready.readSequence,
    });
    if (outcome.outcome !== "success") return reply(refusalText(fromCli(outcome, true)));
    const { recorded, pause, then, panel_line, write_sequence } = outcome.object;
    return reply(JSON.stringify({ recorded, pause, then, panel_line, write_sequence }));
  },
};
