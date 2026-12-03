import * as path from "node:path";
import * as vscode from "vscode";
import contract from "../contract.json";
import { checkoutRoot, readJourney, recordInterruption, type Outcome } from "./bridge";
import { interruptedRuns, studyOf } from "./tools";

type RecoverInput = { study?: unknown; attempt?: unknown; words?: unknown; read_sequence?: unknown };
const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));

function refusal(code: string, message: string): string {
  return JSON.stringify({ ok: false, error: { code, message } });
}

function response(outcome: Outcome): string {
  if (outcome.outcome === "refusal") return JSON.stringify({ ok: false, error: outcome.error });
  if (outcome.outcome === "no_answer") {
    return refusal("OUTCOME_UNKNOWN", "The CLI gave no usable answer. Read the Study again before recovering.");
  }
  return refusal("CLIENT_REFUSAL", "The extension did not start recovery. Read the Study again before recovering.");
}

type Ready = { study: string; attempt: string; words: string[]; sequence: number; text: string };

async function check(input: RecoverInput): Promise<Ready | { refusal: string }> {
  const { study, attempt, words, read_sequence: sequence } = input;
  if (typeof study !== "string" || typeof attempt !== "string" || !attempt
      || typeof sequence !== "number" || !Number.isSafeInteger(sequence) || sequence < 0
      || !Array.isArray(words) || !words.length || !words.every((word) => typeof word === "string" && word.trim())
      || words.reduce((count, word) => count + [...word].length, 0) > contract.words_limit_characters) {
    return { refusal: refusal("ARGUMENTS_NOT_VALID", "Give the Study, its Write sequence, the interrupted Attempt and the person's exact words.") };
  }
  const resolved = await studyOf(study, "hypotrail_recover");
  if ("refusal" in resolved) return { refusal: refusal("STUDY_NOT_FOUND", resolved.refusal) };
  const read = await readJourney(ROOT, resolved.study, "pause", "current");
  if (read.outcome !== "success") return { refusal: response(read) };
  if (read.object.write_sequence !== sequence) return { refusal: refusal("STUDY_CHANGED", "Read the Study again before recovering.") };
  const found = interruptedRuns(read.object.todo).find((run) => run.execution_id === attempt && run.recoverable);
  if (!found) return { refusal: refusal("ATTEMPT_NOT_RECOVERABLE", "The current Study does not list this Attempt for recovery.") };
  return { study: resolved.study, attempt, words: words as string[], sequence, text: found.text };
}

export const recoverTool: vscode.LanguageModelTool<RecoverInput> = {
  async prepareInvocation(options) {
    const checked = await check(options.input);
    if ("refusal" in checked) throw new Error(checked.refusal);
    return {
      confirmationMessages: {
        title: "Record this Attempt as interrupted?",
        message: [checked.text, ...checked.words].join("\n"),
      },
    };
  },
  async invoke(options, token) {
    const checked = await check(options.input);
    let text: string;
    if ("refusal" in checked) text = checked.refusal;
    else if (token.isCancellationRequested) text = refusal("CANCELLED", "The recovery was cancelled.");
    else {
      const { study, attempt: id, sequence, words } = checked;
      const outcome = await recordInterruption(ROOT, study, id, sequence, words);
      if (outcome.outcome === "success") {
        const attempt = outcome.object.attempt as Record<string, unknown> | undefined;
        text = JSON.stringify({ ok: true, attempt: { attempt_id: attempt?.attempt_id, technical_status: attempt?.technical_status } });
      } else text = response(outcome);
    }
    return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(text)]);
  },
};
