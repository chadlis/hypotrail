// The command that opens the Study notebook in Marimo. No test needs Marimo: a `marimo` on the PATH is an empty executable file
// the test writes, and the terminal is the stub's, which starts nothing.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { activate } from "../src/extension";
import { deliveryFolder } from "../src/deliverable-tool";
import { openNotebook } from "../src/notebook-command";
import * as stub from "./vscode-stub";

type Context = { after(fn: () => void): void };

function temporary(t: Context, prefix: string): string {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), prefix)));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

// A workspace with one Study, and its notebook written beside it when `written` is true.
function studyWorkspace(t: Context, written = true): { study: string; notebook: string } {
  const root = temporary(t, "hypotrail-notebook-");
  const study = path.join(root, "bike study");
  fs.mkdirSync(study);
  fs.writeFileSync(path.join(study, "study.json"), "{}");
  const notebook = path.join(deliveryFolder(study), "notebook.py");
  if (written) {
    fs.mkdirSync(path.dirname(notebook));
    fs.writeFileSync(notebook, "import marimo\n");
  }
  stub.reset();
  stub.state.folders = [root];
  return { study, notebook };
}

// The PATH for the test: one folder, holding an executable `marimo` when `marimo` is true.
function onPath(t: Context, marimo: boolean): string {
  const bin = temporary(t, "hypotrail-path-");
  if (marimo) fs.writeFileSync(path.join(bin, "marimo"), "", { mode: 0o755 });
  const saved = process.env.PATH;
  process.env.PATH = bin;
  t.after(() => { process.env.PATH = saved; });
  return bin;
}

async function runOpenNotebook(): Promise<void> {
  activate({ subscriptions: [] } as never);
  const command = stub.state.commands.get("hypotrail.openNotebook");
  assert.ok(command, "the command is registered");
  await command();
}

const skipOnWindows = { skip: process.platform === "win32" ? "the fake marimo is a POSIX executable" : false };

test("the command starts marimo edit --watch on the Study notebook in a VS Code terminal and shows it", skipOnWindows, async (t) => {
  const { notebook } = studyWorkspace(t);
  const bin = onPath(t, true);
  await runOpenNotebook();
  assert.deepEqual(stub.callsOf("createTerminal").map((call) => call.args[0]), [{
    name: "Marimo: Study notebook",
    shellPath: path.join(bin, "marimo"),
    shellArgs: ["edit", "--watch", notebook],
    cwd: path.dirname(notebook),
  }]);
  assert.equal(stub.callsOf("terminal.show").length, 1);
  assert.deepEqual([...stub.callsOf("showWarningMessage"), ...stub.callsOf("showInformationMessage")], []);
});

test("without Marimo on the PATH, the message gives the exact uvx command and starts nothing", async (t) => {
  const { notebook } = studyWorkspace(t);
  onPath(t, false);
  const command = `uvx marimo edit --sandbox --watch ${JSON.stringify(notebook)}`;
  stub.state.warningChoice = "Copy the command";
  await runOpenNotebook();
  assert.deepEqual(stub.callsOf("createTerminal"), []);
  assert.deepEqual(stub.callsOf("showWarningMessage").map((call) => call.args), [[
    `No Marimo program that this command can start directly is on the PATH. Open the Study notebook with: ${command}`,
    "Copy the command",
  ]]);
  assert.deepEqual(stub.callsOf("clipboard.writeText").map((call) => call.args), [[command]]);
});

test("before the notebook is written, the command says so and starts nothing", skipOnWindows, async (t) => {
  const { notebook } = studyWorkspace(t, false);
  onPath(t, true);
  await runOpenNotebook();
  assert.deepEqual(stub.callsOf("createTerminal"), []);
  assert.deepEqual(stub.callsOf("showInformationMessage").map((call) => call.args), [[
    `The Study notebook is not written yet (${notebook}). Ask the chat to write it, then run this command again.`,
  ]]);
});

// Windows starts a .cmd or .bat file through cmd.exe, which would read the notebook path: only a marimo.exe is started
// directly. The platform is given to the lookup, so this runs on every platform.
test("on Windows, a marimo.cmd or marimo.bat on the PATH is not started and the message gives the uvx command", async (t) => {
  const { notebook } = studyWorkspace(t);
  const bin = temporary(t, "hypotrail-path-");
  for (const file of ["marimo.cmd", "marimo.bat"]) fs.writeFileSync(path.join(bin, file), "", { mode: 0o755 });
  await openNotebook(undefined, { platform: "win32", PATH: bin });
  assert.deepEqual(stub.callsOf("createTerminal"), []);
  assert.deepEqual(stub.callsOf("showWarningMessage").map((call) => call.args[0]), [
    `No Marimo program that this command can start directly is on the PATH. Open the Study notebook with: uvx marimo edit --sandbox --watch ${JSON.stringify(notebook)}`,
  ]);
});

test("on Windows, a marimo.exe on the PATH is started directly", async (t) => {
  const { notebook } = studyWorkspace(t);
  const bin = temporary(t, "hypotrail-path-");
  for (const file of ["marimo.cmd", "marimo.exe"]) fs.writeFileSync(path.join(bin, file), "", { mode: 0o755 });
  await openNotebook(undefined, { platform: "win32", PATH: bin });
  assert.deepEqual(stub.callsOf("createTerminal").map((call) => (call.args[0] as { shellPath: string }).shellPath), [path.join(bin, "marimo.exe")]);
  assert.deepEqual(stub.callsOf("showWarningMessage"), []);
  assert.ok(notebook);
});

test("a relative folder of the PATH is not searched for marimo", async (t) => {
  studyWorkspace(t);
  const bin = temporary(t, "hypotrail-path-");
  fs.writeFileSync(path.join(bin, "marimo"), "", { mode: 0o755 });
  const platform = process.platform === "win32" ? "linux" : process.platform;
  await openNotebook(undefined, { platform, PATH: path.relative(process.cwd(), bin) });
  assert.deepEqual(stub.callsOf("createTerminal"), []);
  assert.equal(stub.callsOf("showWarningMessage").length, 1);
});
