import * as path from "node:path";
import * as vscode from "vscode";
import { checkNumbers, checkoutRoot } from "./bridge";
import { findStudies, workspaceFolders } from "./studies";

type CheckTextInput = { study?: unknown; text?: unknown; user_text?: unknown };

const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));
const reply = (message: string): vscode.LanguageModelToolResult =>
  new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(message)]);

export const checkTextTool: vscode.LanguageModelTool<CheckTextInput> = {
  async invoke({ input }) {
    const { study, text, user_text } = input;
    const folder = typeof study === "string" && path.isAbsolute(study) ? path.resolve(study) : undefined;
    if (!folder || !(await findStudies(workspaceFolders())).includes(folder)) {
      return reply("Refused (STUDY_NOT_FOUND): Give the absolute path of a Study in this workspace.");
    }
    if (typeof text !== "string" || (user_text !== undefined && typeof user_text !== "string")) {
      return reply("Refused (ARGUMENTS_NOT_VALID): Give text and, when provided, user_text as strings.");
    }
    const outcome = await checkNumbers(ROOT, folder, text, user_text);
    if (outcome.outcome === "success" && Array.isArray(outcome.object.findings)) {
      return reply(JSON.stringify({ findings: outcome.object.findings }));
    }
    if (outcome.outcome === "refusal") {
      const code = (outcome.error as { code?: unknown } | null)?.code;
      if (typeof code === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(code)) {
        return reply(`Refused (${code}): The CLI refused the number check.`);
      }
    }
    return reply("Refused (NO_ANSWER): The CLI gave no usable answer to the number check.");
  },
};
