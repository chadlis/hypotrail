// The branch walk against the real CLI (layer 1). `tests/_parity_branch_walk.py` starts it with the workspace folder and one
// request (`parity-branches.ts`, `Request`) on stdin, after preparing a synthetic Auto MPG Study. The extension is activated on the
// vscode stub and every child process is the real one. No model is called.
import Module = require("node:module");
import * as fs from "node:fs";
import * as path from "node:path";
import type * as Extension from "../src/extension";
import type * as Branches from "./parity-branches";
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
const branches: typeof Branches = require("./parity-branches");

async function main(): Promise<void> {
  const given: { folder: string; modal?: string | null } & Branches.Request = JSON.parse(fs.readFileSync(0, "utf8"));
  stub.reset();
  stub.state.folders = [given.folder];
  // The person's answer to the extension's final-test modal: its button, or none (the modal closed). The modal of Model choice and
  // Conclusion is answered with its button.
  const opening = given.modal === null ? undefined : given.modal ?? "Open the final test";
  stub.state.warningChoice = (_message, _options, button) => button === "Open the final test" ? opening : button as string;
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
  const branch = await branches.walkBranch(call, given);
  process.stdout.write(JSON.stringify({ ...branch, modals: stub.callsOf("showWarningMessage").map(({ args }) => args) }));
}

void main();
