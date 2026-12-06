// The command that opens the Study notebook in Marimo. No test needs Marimo: a `marimo` on the PATH is an empty executable file
// the test writes, and the terminal is the stub's, which starts nothing.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { activate } from "../src/extension";
import { deliveryFolder } from "../src/deliverable-tool";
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
    `Marimo is not installed, or not on the PATH. Open the Study notebook with: ${command}`,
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
