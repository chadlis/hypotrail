import * as vscode from "vscode";
import { answerTool } from "./journey-tools";
import { advanceTool } from "./journey-advance-tool";
import { deliverTool } from "./deliverable-tool";
import { handleLink } from "./links";
import { openStudyRoute, openStationsPanel, refreshLearningLayer, registerDeliveryPreviews, useLearnMemento, useThemeStore, type Target } from "./panel";
import { checkTextTool } from "./number-tool";
import { openNotebook } from "./notebook-command";
import { chooseStudy } from "./studies";
import { decideTool, packReadTool as readTool, runTool } from "./tools";

type OpenStudy = (target: Target) => void | Promise<void>;

export function activate(context: vscode.ExtensionContext, openStudy: OpenStudy = openStudyRoute): void {
  useThemeStore(context.globalState);
  useLearnMemento(context.globalState ?? null);
  context.subscriptions.push(
    registerDeliveryPreviews(),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("hypotrail.learningLayer")) refreshLearningLayer();
    }),
    vscode.commands.registerCommand("hypotrail.openPanel", () => openStudyPanel(openStudy)),
    vscode.commands.registerCommand("hypotrail.openReviewer", () => openStudyPanel(openStudy, true)),
    vscode.commands.registerCommand("hypotrail.showStations", openStationsPanel),
    vscode.commands.registerCommand("hypotrail.openNotebook", () => openNotebook(openStationsPanel)),
    vscode.window.registerUriHandler({ handleUri: (uri) => handleLink(uri) }),
    vscode.lm.registerTool("hypotrail_read_study", readTool),
    vscode.lm.registerTool("hypotrail_decide", decideTool),
    vscode.lm.registerTool("hypotrail_run", runTool),
    vscode.lm.registerTool("hypotrail_advance", advanceTool),
    vscode.lm.registerTool("hypotrail_check_text", checkTextTool),
    vscode.lm.registerTool("hypotrail_answer", answerTool),
    vscode.lm.registerTool("hypotrail_deliver", deliverTool),
  );
}

async function openStudyPanel(openStudy: OpenStudy, reviewer = false): Promise<void> {
  const study = await chooseStudy(openStationsPanel);
  if (study !== undefined) await openStudy(reviewer ? { study, reviewer } : { study });
}

export function deactivate(): void {}
