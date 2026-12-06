// The command that opens the Study notebook in Marimo, which Hypotrail does not install. It runs `marimo edit --watch` on the
// notebook that `hypotrail_deliver` writes beside the Study, so that the open notebook follows each new write of the file.
import * as fs from "node:fs/promises";
import * as path from "node:path";
import * as vscode from "vscode";
import { DELIVERABLES, deliveryFolder } from "./deliverable-tool";
import { chooseStudy } from "./studies";

const COPY = "Copy the command";

// The platform and the PATH the lookup reads, given by a test to check another platform's lookup.
export type Host = { platform: NodeJS.Platform; PATH: string | undefined };

// The executable `name` in the first absolute folder of the PATH that holds one, as Marimo's own launcher would be found. On
// Windows only `name.exe` counts: Windows starts a .cmd or .bat file through cmd.exe, which would read the notebook path.
async function onPath(name: string, host: Host): Promise<string | undefined> {
  const file = host.platform === "win32" ? `${name}.exe` : name;
  for (const folder of (host.PATH ?? "").split(host.platform === "win32" ? ";" : ":")) {
    if (!path.isAbsolute(folder)) continue;
    const candidate = path.join(folder, file);
    const found = await fs.stat(candidate).then((stat) => stat.isFile(), () => false)
      && await fs.access(candidate, fs.constants.X_OK).then(() => true, () => false);
    if (found) return candidate;
  }
  return undefined;
}

export async function openNotebook(showStationsPanel?: () => void, host: Host = { platform: process.platform, PATH: process.env.PATH }): Promise<void> {
  const study = await chooseStudy(showStationsPanel);
  if (study === undefined) return;
  const folder = deliveryFolder(study);
  const notebook = path.join(folder, DELIVERABLES.notebook.file);
  if (!(await fs.stat(notebook).then((stat) => stat.isFile(), () => false))) {
    await vscode.window.showInformationMessage(`The Study notebook is not written yet (${notebook}). Ask the chat to write it, then run this command again.`);
    return;
  }
  const marimo = await onPath("marimo", host);
  if (marimo === undefined) {
    // The same command as the one the notebook's own header and `hypotrail_deliver` give: `--sandbox` installs what it imports.
    const command = `uvx marimo edit --sandbox --watch ${JSON.stringify(notebook)}`;
    const chosen = await vscode.window.showWarningMessage(`No Marimo program that this command can start directly is on the PATH. Open the Study notebook with: ${command}`, COPY);
    if (chosen === COPY) await vscode.env.clipboard.writeText(command);
    return;
  }
  vscode.window.createTerminal({ name: "Marimo: Study notebook", shellPath: marimo, shellArgs: ["edit", "--watch", notebook], cwd: folder }).show();
}
