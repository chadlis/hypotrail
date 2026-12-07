// The steps the person answers alone (`PERSON_ONLY_STEPS` of the core's journey, which a test compares with this list). A Decision
// recorded as theirs at one of them is confirmed in the extension's own modal, which VS Code's "Always Allow" for a tool does not
// skip; the final test keeps its own modal.
import * as vscode from "vscode";
import contract from "../contract.json";

export const PERSON_ONLY_STEPS: readonly string[] = contract.person_only_steps;
export const decisionUnconfirmed = { code: "DECISION_NOT_CONFIRMED", message: "The Decision was not confirmed." };
const RECORD = "Record";

// The level line of the answer's confirmation: how the answer came, and that it is not authenticated.
export function levelLine(typed: boolean, delegated = false): string {
  const recordedAs = delegated ? "your delegated decision" : "your decision";
  return `Recorded as: ${recordedAs}, ${typed ? "typed" : "picked"} in the chat and relayed by the guide · not authenticated`;
}

// The level line of a Decision recorded with no words: it carries no channel, and the core gives it the level "undeclared".
export const UNDECLARED_LEVEL = 'Recorded as: your decision, with no words of yours, at the level "undeclared" · not authenticated';

// The level of a human Decision by the core's rule (`level` in `src/hypotrail/core/decisions.py`, which a test compares on shared
// cases): a source citing a pull request at a commit first, then words, which carry a channel, else "undeclared".
const PULL_REQUEST_CITATION = /^https:\/\/github\.com\/[A-Za-z0-9-]+\/[A-Za-z0-9._-]+\/pull\/[1-9][0-9]*@[0-9a-f]{40}$/;

export function decisionLevel(source: string | undefined, words: boolean): "pr" | "relayed" | "undeclared" {
  if (source !== undefined && PULL_REQUEST_CITATION.test(source)) return "pr";
  return words ? "relayed" : "undeclared";
}

export const PR_LEVEL = 'Recorded as: your decision, at the level "pr": its source cites a pull request at a commit · not authenticated';

// Whether the person recorded it in the modal: the step where it is recorded, then the lines of what is recorded.
export async function recordedInModal(where: string, lines: string[], token?: vscode.CancellationToken): Promise<boolean> {
  if (token?.isCancellationRequested) return false;
  const choice = await vscode.window.showWarningMessage(`Record your Decision at ${where}?`, { modal: true, detail: lines.join("\n") }, RECORD);
  return choice === RECORD && !token?.isCancellationRequested;
}

// Under the automatic decision authority the automatic advance takes every remaining Decision and opens the final test, once and for
// good: while the Study's read says the final test is sealed, the person confirms that here, in the same kind of modal.
export const automaticUnconfirmed = { code: "AUTOMATIC_NOT_CONFIRMED", message: "The automatic advance was not confirmed; nothing was run." };
const CONTINUE_AUTOMATICALLY = "Continue automatically";
const AUTOMATIC_DETAIL = "The engine's defaults take every remaining Decision, recorded as the agent's, and the automatic advance will "
  + "open the final test once, which cannot be undone. Reviewing a default later changes what applies after it; the opening stays.";

export async function automaticInModal(token?: vscode.CancellationToken): Promise<boolean> {
  if (token?.isCancellationRequested) return false;
  const choice = await vscode.window.showWarningMessage(
    "Let the automatic decision authority take every remaining Decision?", { modal: true, detail: AUTOMATIC_DETAIL }, CONTINUE_AUTOMATICALLY,
  );
  return choice === CONTINUE_AUTOMATICALLY && !token?.isCancellationRequested;
}
