// The scripted chat walk against the real CLI, then the three deliverables written from the chat after the end, the final test opened
// (D-981 item D3). `tests/test_chat_deliver_after_opening.py` starts it with the workspace folder and the Study on stdin, after preparing
// the synthetic Auto MPG Study of the chat walk. The extension is activated on the vscode stub and every child process is the real one:
// execFile is only watched, to keep the delivery's CLI calls. No model is called.
import Module = require("node:module");
import childProcess = require("node:child_process");
import * as fs from "node:fs";
import * as path from "node:path";
import type * as Extension from "../src/extension";
import { modalAnswers } from "./modal-answers";
import type * as Chat from "./parity-chat";
import type * as Stub from "./vscode-stub";

type Resolver = (request: string, ...rest: unknown[]) => string;
const loader = Module as unknown as { _resolveFilename: Resolver };
const resolve = loader._resolveFilename;
loader._resolveFilename = function (this: unknown, request: string, ...rest: unknown[]): string {
  return request === "vscode" ? path.join(__dirname, "vscode-stub.js") : resolve.call(this, request, ...rest);
};
const stub: typeof Stub = require("./vscode-stub");
const { activate }: typeof Extension = require("../src/extension");
const chat: typeof Chat = require("./parity-chat");

type Kept = { args: string[]; exit: number; stdout: string };

async function main(): Promise<void> {
  const given: { folder: string; study: string } = JSON.parse(fs.readFileSync(0, "utf8"));
  const calls: Kept[] = [];
  const real = childProcess.execFile as unknown as (...all: unknown[]) => unknown;
  (childProcess as { execFile: unknown }).execFile = (program: string, args: string[], options: unknown, callback: (...all: unknown[]) => void) => {
    const kept: Kept = { args: args.slice(args.indexOf("hypotrail") + 1), exit: 0, stdout: "" };
    calls.push(kept);
    return real(program, args, options, (error: { code?: unknown } | null, stdout: string, stderr: string) => {
      kept.exit = error === null ? 0 : typeof error.code === "number" ? error.code : -1;
      kept.stdout = stdout;
      callback(error, stdout, stderr);
    });
  };
  stub.reset();
  stub.state.folders = [given.folder];
  // The person opens the final test and records Model choice and Conclusion in the extension's modals; any other modal fails.
  stub.state.warningChoice = modalAnswers("Open the final test");
  activate({ subscriptions: [], extensionPath: "" } as never);
  const call: Chat.Call = async (name, input) => {
    const tool = stub.state.tools.find((each) => each.name === name)!.tool;
    try {
      await tool.prepareInvocation?.({ input }, {});
    } catch (error) {
      return (error as Error).message;
    }
    const result = await tool.invoke({ input, toolInvocationToken: undefined }, {});
    return result.content.map((part) => (part as { value: string }).value).join("");
  };
  let error: string | undefined;
  let walked = 0;
  const deliveries: { deliverable: string; answer: string }[] = [];
  try {
    await chat.walkChat(call, given.study);
    walked = calls.length;
    // The person asks for each deliverable after the end: each is written from a fresh read of the Study.
    for (const deliverable of ["lesson", "notebook", "workbench"]) {
      const read = await call(chat.READ, { study: given.study });
      const sequence = JSON.parse(read.split(/\n(.*)/s)[1]).write_sequence;
      deliveries.push({ deliverable, answer: await call("hypotrail_deliver", { study: given.study, deliverable, read_sequence: sequence }) });
    }
  } catch (caught) {
    error = (caught as Error).stack ?? String(caught);
  }
  process.stdout.write(JSON.stringify({ error, deliveries, walk_calls: calls.slice(0, walked), delivery_calls: calls.slice(walked) }));
}

void main();
