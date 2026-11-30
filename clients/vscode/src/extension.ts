import * as vscode from "vscode";
import { handleLink } from "./links";
import { openStudyRoute, openStationsPanel } from "./panel";
import type { JourneyRead } from "./journey/controller";
import { checkTextTool } from "./number-tool";
import { chooseStudy } from "./studies";
import { decideTool, packReadTool as readTool, runTool } from "./tools";

export function activate(context: vscode.ExtensionContext, probe?: JourneyRead): void {
  context.subscriptions.push(
    vscode.commands.registerCommand("hypotrail.openPanel", () => openStudyPanel(probe)),
    vscode.commands.registerCommand("hypotrail.showStations", openStationsPanel),
    vscode.window.registerUriHandler({ handleUri: (uri) => handleLink(uri) }),
    vscode.lm.registerTool("hypotrail_read_study", readTool),
    vscode.lm.registerTool("hypotrail_decide", decideTool),
    vscode.lm.registerTool("hypotrail_run", runTool),
    vscode.lm.registerTool("hypotrail_check_text", checkTextTool),
  );
}

async function openStudyPanel(probe?: JourneyRead): Promise<void> {
  const study = await chooseStudy(openStationsPanel);
  if (study !== undefined) await openStudyRoute({ study }, probe);
}

export function deactivate(): void {}
