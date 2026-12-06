// "Predict before you look" against the real CLI on a real Study folder (spec 5.6: "A test greps the extension's process arguments
// and the Study folder for a planted answer after a full walk"). tests/test_journey_predict_leak.py walks a synthetic Study and, at
// each state, sends this script on stdin the Study's folder, the file that stands for the extension's globalState, the state's
// position in the walk and whether to answer. The script activates the extension on the vscode stub, opens the journey panel
// through the real bridge, answers every prediction the read lists (or none, in the walk the test compares with), then reads the
// Study again from the panel. It prints each child process the bridge started (its arguments, its environment and what it wrote
// on stdin), the answers it planted and the globalState it left. Every child process is the real one: execFile is only watched.
import Module = require("node:module");
import childProcess = require("node:child_process");
import * as fs from "node:fs";
import * as path from "node:path";
import { setTimeout } from "node:timers/promises";
import type * as Extension from "../src/extension";
import type * as PanelHarness from "./panel-harness";
import type * as Stub from "./vscode-stub";

// How long the script waits for each read of the panel, and for the panel to send what the walk waits for.
const WAIT_MS = 600_000;

// `require("vscode")` gives the stub of this folder, as the tests' hook makes it give, and nothing else of the hook is taken.
type Resolver = (request: string, ...rest: unknown[]) => string;
const loader = Module as unknown as { _resolveFilename: Resolver };
const resolve = loader._resolveFilename;
loader._resolveFilename = function (this: unknown, request: string, ...rest: unknown[]): string {
  return request === "vscode" ? path.join(__dirname, "vscode-stub.js") : resolve.call(this, request, ...rest);
};
const stub: typeof Stub = require("./vscode-stub");
// The walk drives the real CLI, which a loaded machine (a parallel test run) can slow past the panel's 30-second read limit:
// the panel then shows "no answer" instead of a snapshot and the walk fails without a leak. The script waits as long as its
// caller does instead. The limit is read at each call, so the bridge sees this value; the comparison never reads it.
const contract: { read_timeout_ms: number; write_timeout_ms: number } = require("../contract.json");
contract.read_timeout_ms = contract.write_timeout_ms = WAIT_MS;
const { activate }: typeof Extension = require("../src/extension");
const { panelOf, runCommand }: typeof PanelHarness = require("./panel-harness");

type Given = { folder: string; memento: string; position: number; answer: boolean };
type Call = { args: string[]; env: Record<string, string | undefined>; stdin: string };
type Message = { type: string; model?: Record<string, any>; predictions?: Record<string, string> };

// The extension's globalState, kept in a file outside the Study so that the answers of earlier states stay.
function fileMemento(file: string) {
  const all = (): Record<string, unknown> => (fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : {});
  return {
    get: <T>(key: string, fallback?: T): T => (Object.hasOwn(all(), key) ? all()[key] as T : fallback as T),
    update: async (key: string, value: unknown) => {
      const next = all();
      if (value === undefined) delete next[key]; else next[key] = value;
      fs.writeFileSync(file, JSON.stringify(next));
    },
  };
}

async function until<T>(found: () => T | undefined, what: string): Promise<T> {
  const deadline = Date.now() + WAIT_MS;
  while (Date.now() < deadline) {
    const value = found();
    if (value !== undefined) return value;
    await setTimeout(20);
  }
  throw new Error(`The panel did not send ${what}.`);
}

async function main(): Promise<void> {
  const given: Given = JSON.parse(fs.readFileSync(0, "utf8"));
  const calls: Call[] = [];
  const real = childProcess.execFile as (...all: unknown[]) => childProcess.ChildProcess;
  (childProcess as { execFile: unknown }).execFile = (program: string, args: string[], options: { env?: Record<string, string | undefined> }, ...rest: unknown[]) => {
    const call: Call = { args: [program, ...args], env: { ...(options?.env ?? process.env) }, stdin: "" };
    calls.push(call);
    const child = real(program, args, options, ...rest);
    if (child.stdin) {
      const write = child.stdin.write.bind(child.stdin) as (...all: unknown[]) => boolean;
      const end = child.stdin.end.bind(child.stdin) as (...all: unknown[]) => unknown;
      child.stdin.write = ((chunk: unknown, ...more: unknown[]) => { call.stdin += String(chunk); return write(chunk, ...more); }) as typeof child.stdin.write;
      child.stdin.end = ((chunk?: unknown, ...more: unknown[]) => {
        if (chunk !== undefined && typeof chunk !== "function") call.stdin += String(chunk);
        return end(chunk, ...more);
      }) as typeof child.stdin.end;
    }
    return child;
  };

  stub.reset();
  stub.state.folders = [given.folder];
  activate({ subscriptions: [], extensionPath: "", globalState: fileMemento(given.memento) } as never);
  await runCommand();
  const panel = panelOf();
  const updates = () => panel.updates as Message[];
  const snapshots = () => updates().filter((message) => message.type === "snapshot");
  panel.send({ v: 2, type: "ready" });
  const read = (await until(() => snapshots()[0], "its first snapshot")).model ?? {};

  // Every prediction the read lists gets an answer; the choice turns with the state's position, so the walk plants each choice.
  const planted: Record<string, string> = {};
  for (const question of given.answer && Array.isArray(read.predictions) ? read.predictions : []) {
    const choices: { id: string }[] = question.choices ?? [];
    if (!choices.length) continue;
    planted[question.id] = choices[given.position % choices.length].id;
    panel.send({ v: 2, type: "learn_set", key: "prediction", id: question.id, value: planted[question.id] });
  }
  const kept = () => updates().filter((message) => message.type === "learn_state").at(-1)?.predictions ?? {};
  await until(() => (Object.entries(planted).every(([question, choice]) => kept()[question] === choice) ? true : undefined), "the planted answers");

  // The panel reads the Study again with the answers kept.
  const before = snapshots().length;
  panel.send({ v: 2, type: "refresh" });
  await until(() => (snapshots().length > before ? true : undefined), "a snapshot after the refresh");
  process.stdout.write(JSON.stringify({ calls, planted, stored: fs.existsSync(given.memento) ? JSON.parse(fs.readFileSync(given.memento, "utf8")) : {} }));
}

main().catch((error: Error) => {
  process.stderr.write(String(error?.stack ?? error));
  process.exit(1);
});
