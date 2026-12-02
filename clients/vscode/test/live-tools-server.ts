// The extension's chat tools served over stdin and stdout, for the live chat demo (`scripts/parity/live_chat_demo.py`).
//
// The extension is activated on the vscode stub, as `parity-walk-e2e.ts` does, and every child process is the real CLI started by the
// bridge: a tool called here starts the same commands, with the same arguments and byte bounds, as in VS Code. Each request is one JSON
// line on stdin and each answer one JSON line on stdout. A request is answered before the next is read, except the extension's modal:
// while a tool waits for it, the server writes `{"id", "modal"}` and reads the person's `{"id", "choice"}` before it answers the tool.
//
//   {"id", "op": "prepare", "tool", "input"} -> {"id", "confirmation": {"title", "message"} | null} or {"id", "refusal": text}
//   {"id", "op": "invoke", "tool", "input"}  -> {"id", "result": text}, the tool's answer or the message of the error it threw
//
// "refusal" is the message of a `prepareInvocation` that threw: VS Code gives it to the model as the tool's answer, and asks no confirmation.
import Module = require("node:module");
import * as path from "node:path";
import * as readline from "node:readline";
import type * as Extension from "../src/extension";
import type * as Stub from "./vscode-stub";

type Resolver = (request: string, ...rest: unknown[]) => string;
const loader = Module as unknown as { _resolveFilename: Resolver };
const resolve = loader._resolveFilename;
loader._resolveFilename = function (this: unknown, request: string, ...rest: unknown[]): string {
  return request === "vscode" ? path.join(__dirname, "vscode-stub.js") : resolve.call(this, request, ...rest);
};
const stub: typeof Stub = require("./vscode-stub");
const { activate }: typeof Extension = require("../src/extension");

type Request = { id: number; op?: string; tool?: string; input?: Record<string, unknown>; choice?: string | null };

const lines = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();

async function next(): Promise<Request | undefined> {
  const line = await lines.next();
  return line.done ? undefined : JSON.parse(line.value) as Request;
}

function send(answer: Record<string, unknown>): void {
  process.stdout.write(`${JSON.stringify(answer)}\n`);
}

// The modal the tool shows is the person's to answer: its text goes out, and the choice that comes back is what VS Code would return.
let current = 0;
stub.window.showWarningMessage = async (...args: unknown[]): Promise<string | undefined> => {
  const [message, options, ...items] = args as [string, { modal?: boolean; detail?: string } | undefined, ...string[]];
  send({ id: current, modal: { message, detail: options?.detail ?? null, items } });
  const reply = await next();
  return reply?.choice ?? undefined;
};

async function serve(): Promise<void> {
  const given: { folder: string } = JSON.parse(process.argv[2]);
  stub.reset();
  stub.state.folders = [given.folder];
  activate({ subscriptions: [], extensionPath: "" } as never);
  send({ ready: stub.state.tools.map((each) => each.name) });
  for (let request = await next(); request !== undefined; request = await next()) {
    current = request.id;
    const tool = stub.state.tools.find((each) => each.name === request!.tool)?.tool;
    if (tool === undefined) {
      send({ id: request.id, result: `No tool named ${JSON.stringify(request.tool)} is registered.` });
      continue;
    }
    const input = request.input ?? {};
    if (request.op === "prepare") {
      try {
        const prepared = (await tool.prepareInvocation?.({ input }, {})) as { confirmationMessages?: { title: string; message: string } } | undefined;
        send({ id: request.id, confirmation: prepared?.confirmationMessages ?? null });
      } catch (error) {
        send({ id: request.id, refusal: (error as Error).message });
      }
    } else {
      // A tool that throws is answered with its error's message, as VS Code gives a failed tool call back to the model.
      try {
        const result = await tool.invoke({ input, toolInvocationToken: undefined }, { isCancellationRequested: false });
        send({ id: request.id, result: result.content.map((part) => part.value).join("") });
      } catch (error) {
        send({ id: request.id, result: (error as Error).message });
      }
    }
  }
}

void serve();
