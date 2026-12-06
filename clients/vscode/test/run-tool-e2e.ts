// The guide's tools driven as Copilot calls them, against the real CLI. The Python tests send the workspace's folder and the input on
// stdin. The optional tool name defaults to the run tool. The harness can also read the panel or simulate its Record control.
// The script activates the extension on the vscode stub and returns the response text and the arguments of calls started by the bridge,
// omitting the common prefix. Every child process is the real one: execFile is only watched.
import Module = require("node:module");
import childProcess = require("node:child_process");
import * as fs from "node:fs";
import * as path from "node:path";
import { setTimeout } from "node:timers/promises";
import contract from "../contract.json";
import type * as Extension from "../src/extension";
import type * as PanelHarness from "./panel-harness";
import type * as Stub from "./vscode-stub";

// `require("vscode")` gives the stub of this folder, as the tests' hook makes it give, and nothing else of the hook is taken.
type Resolver = (request: string, ...rest: unknown[]) => string;
const loader = Module as unknown as { _resolveFilename: Resolver };
const resolve = loader._resolveFilename;
loader._resolveFilename = function (this: unknown, request: string, ...rest: unknown[]): string {
  return request === "vscode" ? path.join(__dirname, "vscode-stub.js") : resolve.call(this, request, ...rest);
};
const stub: typeof Stub = require("./vscode-stub");
const { activate }: typeof Extension = require("../src/extension");
const { lastDocument, legacyStudy, panelOf, runCommand }: typeof PanelHarness = require("./panel-harness");

type Given = {
  folder: string;
  input: Record<string, unknown>;
  tool?: "hypotrail_read_study" | "hypotrail_run" | "hypotrail_check_text" | "hypotrail_answer" | "hypotrail_advance" | "hypotrail_deliver";
  panelRecord?: boolean | "ranking_review";
  panelRead?: boolean | "legacy_fallback";
  invokeAlone?: boolean;
};

async function waitForPanel(panel: Stub.StubPanel, marker: RegExp): Promise<string> {
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    const match = marker.exec(panel.webview.html);
    if (match !== null) return match[0];
    await setTimeout(20);
  }
  throw new Error(`The panel did not show ${marker}.`);
}

// This simulates the person's Record control on a temporary Study prepared by Python.
async function recordInPanel(words: unknown, target: Given["panelRecord"]): Promise<string> {
  await runCommand();
  const panel = panelOf();
  const [, record] = contract.messages;
  if (target === "ranking_review") {
    await waitForPanel(panel, new RegExp(`<button data-message="${record}" data-review="0"`));
    const nonce = /<script nonce="([a-f0-9]+)">/.exec(panel.webview.html)?.[1];
    if (nonce === undefined) throw new Error("The ranking review has no active document nonce.");
    panel.send({ message: record, review: 0, nonce, words });
  } else {
    await waitForPanel(panel, new RegExp(`<button data-message="${record}"`));
    panel.send({ message: record, pending: 0, option: 0, words });
  }
  return waitForPanel(panel, /<a href="[^"]+" data-recorded>/);
}

async function readJourneyPanel(): Promise<string> {
  await runCommand();
  const panel = panelOf();
  if (panel.documents.length !== 1 || !panel.webview.html.includes('<div id="app"></div>')) {
    throw new Error("The journey document did not open.");
  }
  panel.send({ v: 2, type: "ready" });
  const [init, learning, snapshot] = panel.updates as { type: string; model?: { schema_version?: string } }[];
  if (init?.type !== "init" || learning?.type !== "learn_state" || snapshot?.type !== "snapshot") {
    throw new Error("The Journey panel did not send its initial snapshot after the saved learning state.");
  }
  return snapshot.model?.schema_version ?? "";
}

function withoutDocumentNonce(document: string): string {
  const nonce = /<script nonce="([a-f0-9]+)">/.exec(document)?.[1];
  if (nonce === undefined) throw new Error("The legacy document has no nonce.");
  return document.replaceAll(nonce, "{nonce}");
}

async function compareLegacyDocuments(readPending: () => boolean): Promise<string> {
  async function openLegacy(): Promise<string[]> {
    await runCommand();
    const panel = panelOf();
    const deadline = Date.now() + 120_000;
    while (readPending()) {
      if (Date.now() >= deadline) throw new Error("The legacy panel reads did not finish.");
      await setTimeout(20);
    }
    const document = lastDocument();
    if (!document.includes('<main id="study">')) throw new Error("The legacy document did not open.");
    return [panel.documents[0], document].map(withoutDocumentNonce);
  }

  const routed = await openLegacy();
  panelOf().dispose();

  // Select the legacy renderer directly. Its reads still go through the real bridge.
  activate({ subscriptions: [], extensionPath: "" } as never, legacyStudy);
  const legacy = await openLegacy();
  if (legacy.some((document, index) => document !== routed[index])) {
    throw new Error("The routed legacy document differs from the direct legacy document.");
  }
  return "LEGACY_DOCUMENT_MATCH";
}

async function main(): Promise<void> {
  const given: Given = JSON.parse(fs.readFileSync(0, "utf8"));
  const calls: string[][] = [];
  const real = childProcess.execFile;
  let readsPending = 0;
  (childProcess as { execFile: unknown }).execFile = (program: string, args: string[], ...rest: unknown[]) => {
    calls.push(args.slice(args.indexOf("hypotrail") + 1));
    const start = real as (...all: unknown[]) => unknown;
    if (given.panelRead !== "legacy_fallback") return start(program, args, ...rest);
    const callback = rest.pop() as (...answer: unknown[]) => void;
    readsPending += 1;
    return start(program, args, ...rest, (...answer: unknown[]) => {
      try {
        callback(...answer);
      } finally {
        readsPending -= 1;
      }
    });
  };
  stub.reset();
  stub.state.folders = [given.folder];
  activate({ subscriptions: [], extensionPath: "" } as never);
  let text: string;
  let confirmation: unknown;
  try {
    if (given.panelRead === "legacy_fallback") {
      text = await compareLegacyDocuments(() => readsPending > 0);
    } else if (given.panelRead) {
      text = await readJourneyPanel();
    } else if (given.panelRecord) {
      text = await recordInPanel(given.input.words, given.panelRecord);
    } else {
      const tool = given.tool ?? "hypotrail_run";
      if (tool !== "hypotrail_read_study" && tool !== "hypotrail_run" && tool !== "hypotrail_check_text" && tool !== "hypotrail_answer" && tool !== "hypotrail_advance" && tool !== "hypotrail_deliver") throw new Error(`Tool outside the guide: ${tool}`);
      const registered = stub.state.tools.find((each) => each.name === tool)!;
      const prepared = given.invokeAlone ? undefined : await registered.tool.prepareInvocation?.({ input: given.input }, {});
      confirmation = (prepared as { confirmationMessages?: { message?: unknown } } | undefined)?.confirmationMessages?.message;
      const result = await registered.tool.invoke({ input: given.input, toolInvocationToken: undefined }, {});
      text = result.content.map((part) => (part as { value: string }).value).join("");
    }
  } catch (error) {
    text = (error as Error).message;
  }
  process.stdout.write(JSON.stringify({ text, calls, confirmation }));
}

void main();
