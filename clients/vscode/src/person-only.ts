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

// Whether the person recorded it in the modal: the step where it is recorded, then the lines of what is recorded.
export async function recordedInModal(where: string, lines: string[], token?: vscode.CancellationToken): Promise<boolean> {
  if (token?.isCancellationRequested) return false;
  const choice = await vscode.window.showWarningMessage(`Record your Decision at ${where}?`, { modal: true, detail: lines.join("\n") }, RECORD);
  return choice === RECORD && !token?.isCancellationRequested;
}
