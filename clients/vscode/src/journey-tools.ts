import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { answerJourney, checkoutRoot, newRequestId, readJourney, type Outcome } from "./bridge";
import { decisionUnconfirmed, levelLine, PERSON_ONLY_STEPS, recordedInModal } from "./person-only";
import { findStudies, workspaceFolders } from "./studies";

type AnswerInput = {
  study?: unknown;
  pause_id?: unknown;
  option_id?: unknown;
  value_id?: unknown;
  words?: unknown;
  restatement?: unknown;
  moment_message?: unknown;
  read_sequence?: unknown;
  delegated?: unknown;
};

type Refusal = { code: string; message: string };
type RecordValue = Record<string, unknown>;

const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));
const READ_AGAIN = "Read the Study again.";
const OPEN_FINAL_TEST = "Open the final test";
const OPENING_REVIEWED = "The final test is already open: this review records your words and opens nothing. The opening cannot be undone.";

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
// Owner decision "A" (chadlis/hypotrail#75, comment 7282959254): the guide restates a value with no fixed text.
const restatementRequired = { code: "RESTATEMENT_REQUIRED", message: "This value has no fixed restatement: give the guide's, as shown to the person." };
const restatementNotAccepted = { code: "RESTATEMENT_NOT_ACCEPTED", message: "This answer records the engine's own restatement: give none." };
const GUIDE_PROVENANCE = "Restatement written by the guide in the chat, shown to you";
const RESTATEMENT_LIMIT = 2000;
// At the prediction moment the person's change message, whole, is proposed back: it is the restatement once the
// whitespace and quotes around it are dropped, as the CLI checks it again.
const momentNotTheirs = {
  code: "RESTATEMENT_NOT_ACCEPTED",
  message: "A restated moment is the person's whole message, as they typed it: give it, and the same moment as restatement.",
};
const adoptionRepeatsMoment = {
  code: "RESTATEMENT_NOT_ACCEPTED",
  message: "A typed adoption is the person's answer to the closed question, not their moment message again.",
};
// The quote pairs a restated moment may be wrapped in and the whitespace around it, as the CLI trims them
// (`_restated_moment` in `src/hypotrail/cli.py`).
const QUOTE_PAIRS = ["\"\"", "''", "\u201c\u201d", "\u2018\u2019", "\u00ab\u00bb"];
const SPACES = " \t\r\n\u00a0";

function stripSpaces(text: string): string {
  let start = 0;
  let end = text.length;
  while (start < end && SPACES.includes(text[start])) start += 1;
  while (end > start && SPACES.includes(text[end - 1])) end -= 1;
  return text.slice(start, end);
}

function restatedMoment(message: string): string {
  const moment = stripSpaces(message);
  const pair = QUOTE_PAIRS.find((quotes) => moment.length >= 2 && moment[0] === quotes[0] && moment[moment.length - 1] === quotes[1]);
  const inner = moment.slice(1, -1);
  return pair !== undefined && !inner.includes(pair[0]) && !inner.includes(pair[1]) ? stripSpaces(inner) : moment;
}

// The two axes the person changes by an act in their own words (`AXES` of `src/hypotrail/core/decisions.py`): `pause_id` names the
// axis and `option_id` its new value. No pause is read: the CLI checks the value in force under its writer lock.
const AXES: Record<string, { name: string; values: string[] }> = {
  decision_authority: { name: "Decision authority", values: ["accompanied", "automatic"] },
  guidance_depth: { name: "Guidance depth", values: ["junior", "senior"] },
};

const finalTestUnconfirmed = { code: "FINAL_TEST_NOT_CONFIRMED", message: "The final test was not confirmed." };

function validWords(words: unknown): words is string[] | undefined {
  return words === undefined
    || (Array.isArray(words) && words.length > 0 && words.every(nonempty)
      && words.reduce((count, message) => count + [...message].length, 0) <= contract.words_limit_characters);
}

// A value composed of several picked alternatives (the variant kinds): distinct, in the offered order, at most `choice_max`.
function composed(pause: RecordValue, valueId: string): boolean {
  const offered = records(pause.choice_options).map((choice) => choice.id);
  const limit = pause.choice_max;
  if (typeof limit !== "number" || !valueId.startsWith("variants:")) return false;
  let picked: unknown;
  try {
    picked = JSON.parse(valueId.slice("variants:".length));
  } catch {
    return false;
  }
  if (!Array.isArray(picked) || picked.length < 1 || picked.length > limit) return false;
  const positions = picked.map((kind) => offered.indexOf(kind));
  return positions.every((position, index) => position >= 0 && (index === 0 || position > positions[index - 1]));
}

type Ready = {
  study: string;
  pause: RecordValue;
  steps: RecordValue[];
  label: string;
  pauseId: string;
  optionId: string;
  valueId?: string;
  words?: string[];
  restatement?: string;
  momentMessage?: string;
  guided: boolean;
  delegated?: boolean;
  axis?: boolean;
  readSequence: number;
};

// The CLI checks the live pause again under its writer lock. These checks supply the confirmation and keep a refused choice
// from reaching the final-test modal.
async function check(input: AnswerInput): Promise<Ready | Refusal> {
  const study = typeof input.study === "string" && path.isAbsolute(input.study) ? path.resolve(input.study) : undefined;
  if (!study || !(await findStudies(workspaceFolders())).includes(study)) {
    return { code: "STUDY_NOT_FOUND", message: "Give the absolute path of a Study in this workspace." };
  }
  const { delegated } = input;
  if (delegated !== undefined && typeof delegated !== "boolean") return badArgument;
  if (typeof input.pause_id === "string" && Object.hasOwn(AXES, input.pause_id)) return axisChange(study, input);
  const current = await readJourney(ROOT, study, "pause", "current", undefined, undefined, delegated === true);
  if (current.outcome !== "success") return fromCli(current, false);
  const { pause_id, option_id, value_id, words, restatement, moment_message, read_sequence } = input;
  if (!nonempty(pause_id) || !nonempty(option_id) || (value_id !== undefined && !nonempty(value_id))
      || (restatement !== undefined && (typeof restatement !== "string" || restatement.replace(/[\s\x1c-\x1f\x85]/g, "") === ""
        || [...restatement].length > RESTATEMENT_LIMIT))
      || (moment_message !== undefined && (typeof moment_message !== "string" || stripSpaces(moment_message) === ""))
      || !validWords(words) || typeof read_sequence !== "number" || !Number.isSafeInteger(read_sequence) || read_sequence < 0) {
    return badArgument;
  }
  let pause = object(current.object.pause);
  if (delegated) {
    if (pause?.id !== pause_id || pause.delegable !== true || option_id !== "adopt" || !words?.some((word) => stripSpaces(word) !== "")
        || value_id !== undefined || restatement !== undefined || moment_message !== undefined) {
      return { code: "DELEGATION_REFUSED", message: "Delegate an offered default in your own words. Model choice, final test and conclusion stay yours." };
    }
    return {
      study, pause, steps: records(object(current.object.steps)?.list), label: "Delegate the offered default",
      pauseId: pause_id, optionId: option_id, words, guided: false, delegated, readSequence: read_sequence,
    };
  }
  let revisedFrom: string | undefined;
  if (pause?.id !== pause_id && pause_id === "success_criterion" && option_id === "adopt" && value_id !== undefined) {
    const named = await readJourney(ROOT, study, "pause", pause_id);
    if (named.outcome !== "success") return fromCli(named, false);
    if (typeof named.object.revisable_criterion === "string") {
      revisedFrom = named.object.revisable_criterion;
      pause = object(named.object.pause);
    }
  }
  if (!pause || pause.id !== pause_id || !["action", "decision", "choice"].includes(String(pause.kind))) return stalePause;
  const automaticReview = pause.automatic_review === true;
  if (automaticReview && option_id === "adopt" && (!words?.some((word) => stripSpaces(word) !== "") || moment_message !== undefined)) {
    return unoffered;
  }
  if (option_id === "change") return { code: "OPTION_RECORDS_NOTHING", message: "What do you want to change?" };
  if (option_id === "explain") return { code: "OPTION_RECORDS_NOTHING", message: "Show the explanation, then offer the pause again." };

  // A picked choice is read again with its value: the core may name the selected decision value by its own id.
  let selected = false;
  if (value_id !== undefined && value_id !== object(pause.value)?.id) {
    if (!records(pause.choice_options).some((choice) => choice.id === value_id) && !composed(pause, value_id)) return unoffered;
    const reread = await readJourney(ROOT, study, "pause", automaticReview ? "current" : pause_id, value_id);
    if (reread.outcome !== "success") return fromCli(reread, false);
    pause = object(reread.object.pause);
    if (!pause || pause.id !== pause_id || pause.kind !== "decision"
        || (automaticReview && pause.automatic_review !== true)) return stalePause;
    if (revisedFrom !== undefined && object(pause.value)?.id === revisedFrom) return unoffered;
    selected = true;
  }

  const option = records(pause.options).find((candidate) => candidate.id === option_id);
  if (!nonempty(option?.label)
      || (pause.kind === "action" ? option_id !== "continue" || value_id !== undefined : pause.kind !== "decision" || option_id !== "adopt")
      || (value_id !== undefined && !selected && value_id !== object(pause.value)?.id)) {
    return unoffered;
  }
  const guided = pause.restatement_by === "guide";
  const moment = moment_message !== undefined;
  if (moment && (guided || pause.id !== "prediction_time" || restatement === undefined
      || restatedMoment(moment_message as string) !== restatement)) return momentNotTheirs;
  // The adoption answers the closed question asked after the moment was shown back: it is another message.
  if (moment && (words ?? []).some((message) => restatedMoment(message) === restatedMoment(moment_message as string))) {
    return adoptionRepeatsMoment;
  }
  if (guided && restatement === undefined) return restatementRequired;
  if (!guided && !moment && restatement !== undefined) return restatementNotAccepted;
  const steps = records(object(current.object.steps)?.list);
  return {
    study, pause, steps, label: option.label, pauseId: pause_id, optionId: option_id, valueId: value_id, words,
    restatement: restatement as string | undefined, momentMessage: moment ? moment_message as string : undefined,
    guided, readSequence: read_sequence,
  };
}

function axisChange(study: string, input: AnswerInput): Ready | Refusal {
  const axis = AXES[input.pause_id as string];
  const { option_id, words, read_sequence } = input;
  if (input.value_id !== undefined || input.restatement !== undefined || input.moment_message !== undefined || input.delegated !== undefined
      || words === undefined || !validWords(words) || !words.some((word) => stripSpaces(word) !== "") || !nonempty(option_id)
      || typeof read_sequence !== "number" || !Number.isSafeInteger(read_sequence) || read_sequence < 0) {
    return { code: "ARGUMENTS_NOT_VALID", message: "Give the new value and the person's words, whole and unchanged." };
  }
  if (!axis.values.includes(option_id)) return { code: "OPTION_NOT_OFFERED", message: `The ${axis.name.toLowerCase()} is one of ${axis.values.join(", ")}.` };
  return {
    study, pause: {}, steps: [], label: `${axis.name}: ${option_id}`, pauseId: input.pause_id as string, optionId: option_id, words,
    guided: false, axis: true, readSequence: read_sequence,
  };
}

function where(ready: Ready): string {
  if (ready.axis) return "How the journey is taken";
  const position = object(ready.pause.position);
  const name = ready.steps.find((step) => step.step === ready.pauseId)?.name;
  return position && nonempty(name) ? `Step ${position.n}/${position.total} · ${name}` : "Current step";
}

// What is recorded, below the step: the value's words, marked when the guide wrote them, the person's answer and its level.
function recordedLines(ready: Ready): string[] {
  if (ready.axis) return [ready.label, ...(ready.words ?? []), levelLine(true)];
  const statement = ready.restatement ?? (text(object(ready.pause.value)?.words) || text(ready.pause.question));
  return [statement, ...(ready.guided ? [GUIDE_PROVENANCE] : []), ...(ready.words ?? [ready.label]),
    levelLine(ready.words !== undefined, ready.delegated)];
}

function confirmation(ready: Ready): string {
  return [where(ready), ...recordedLines(ready)].join("\n");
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
    const position = object(ready.pause.position);
    if (ready.pauseId === "final_test" && ready.pause.automatic_review === true) {
      // The review of the automation's opening records the person's words and opens nothing: the opening cannot be undone.
      const [statement, ...rest] = recordedLines(ready);
      if (!(await recordedInModal(where(ready), [statement, OPENING_REVIEWED, ...rest], token))) return reply(refusalText(decisionUnconfirmed));
    } else if (ready.pauseId === "final_test" || position?.step_id === "final_test" || position?.n === 13) {
      // The pause read lists only its own step: the chosen Configuration is read from the path when it is not there.
      let choice = ready.steps.find((step) => step.step === "model_choice");
      if (choice === undefined) {
        const path = await readJourney(ROOT, ready.study, "path");
        choice = path.outcome === "success" ? records(object(path.object.steps)?.list).find((step) => step.step === "model_choice") : undefined;
      }
      const configuration = object(choice?.decision)?.option_id;
      if (!nonempty(configuration) || token.isCancellationRequested
          || await vscode.window.showWarningMessage(`Open the final test once, for ${configuration}?`, { modal: true }, OPEN_FINAL_TEST) !== OPEN_FINAL_TEST
          || token.isCancellationRequested) {
        return reply(refusalText(finalTestUnconfirmed));
      }
    } else if (PERSON_ONLY_STEPS.includes(ready.pauseId)) {
      // At Conclusion the Decision records the engine's conclusion text as its option: the person sees it whole before recording.
      const [statement, ...rest] = recordedLines(ready);
      const option = nonempty(ready.pause.conclusion_text) ? [ready.pause.conclusion_text] : [];
      if (!(await recordedInModal(where(ready), [statement, ...option, ...rest], token))) return reply(refusalText(decisionUnconfirmed));
    }
    const outcome = await answerJourney(ROOT, ready.study, {
      pauseId: ready.pauseId, optionId: ready.optionId, valueId: ready.valueId, words: ready.words, restatement: ready.restatement,
      momentMessage: ready.momentMessage, delegated: ready.delegated,
      requestId: newRequestId(), readSequence: ready.readSequence,
    });
    if (outcome.outcome === "no_answer") {
      // The writer may have recorded the Decision before it stopped: never report this as a refusal.
      return reply(`The CLI gave no usable answer (${outcome.cause}): ${contract.write_no_answer_words}. The Decision may have been recorded. ${READ_AGAIN}`);
    }
    if (outcome.outcome !== "success") return reply(refusalText(fromCli(outcome, true)));
    const { recorded, pause, then, panel_line, write_sequence, no_longer_apply } = outcome.object;
    // After a change of a default: the steps that no longer apply and the offer to redo them, which the guide relays.
    return reply(JSON.stringify({ recorded, pause, then, panel_line, write_sequence, ...(no_longer_apply ? { no_longer_apply } : {}) }));
  },
};
