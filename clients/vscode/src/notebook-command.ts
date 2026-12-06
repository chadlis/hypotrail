// The command that opens the Study notebook in Marimo, which Hypotrail does not install. It runs `marimo edit --watch` on the
// notebook that `hypotrail_deliver` writes beside the Study, so that the open notebook follows each new write of the file.
import * as fs from "node:fs/promises";
import * as path from "node:path";
import * as vscode from "vscode";
import { DELIVERABLES, deliveryFolder } from "./deliverable-tool";
import { chooseStudy } from "./studies";

const COPY = "Copy the command";

// The executable `name` in the first folder of the PATH that holds one, as Marimo's own launcher would be found.
async function onPath(name: string): Promise<string | undefined> {
  const names = process.platform === "win32" ? [`${name}.exe`, `${name}.cmd`, `${name}.bat`] : [name];
  for (const folder of (process.env.PATH ?? "").split(path.delimiter)) {
    if (folder === "") continue;
    for (const file of names) {
      const candidate = path.join(folder, file);
      const found = await fs.stat(candidate).then((stat) => stat.isFile(), () => false)
        && await fs.access(candidate, fs.constants.X_OK).then(() => true, () => false);
      if (found) return candidate;
    }
  }
  return undefined;
}

export async function openNotebook(showStationsPanel?: () => void): Promise<void> {
  const study = await chooseStudy(showStationsPanel);
  if (study === undefined) return;
  const folder = deliveryFolder(study);
  const notebook = path.join(folder, DELIVERABLES.notebook.file);
  if (!(await fs.stat(notebook).then((stat) => stat.isFile(), () => false))) {
    await vscode.window.showInformationMessage(`The Study notebook is not written yet (${notebook}). Ask the chat to write it, then run this command again.`);
    return;
  }
  const marimo = await onPath("marimo");
  if (marimo === undefined) {
    // The same command as the one the notebook's own header and `hypotrail_deliver` give: `--sandbox` installs what it imports.
    const command = `uvx marimo edit --sandbox --watch ${JSON.stringify(notebook)}`;
    const chosen = await vscode.window.showWarningMessage(`Marimo is not installed, or not on the PATH. Open the Study notebook with: ${command}`, COPY);
    if (chosen === COPY) await vscode.env.clipboard.writeText(command);
    return;
  }
  vscode.window.createTerminal({ name: "Marimo: Study notebook", shellPath: marimo, shellArgs: ["edit", "--watch", notebook], cwd: folder }).show();
}
