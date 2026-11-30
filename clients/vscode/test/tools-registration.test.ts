import { test } from "node:test";
import assert from "node:assert/strict";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { activate } from "../src/extension";
import { MANIFEST } from "./tools-harness";
import * as stub from "./vscode-stub";

test("activation registers each tool the manifest contributes once, under its name, and keeps each registration among the subscriptions", () => {
  stub.reset();
  const context = { subscriptions: [] as unknown[], extensionPath: "/home/owner/hypotrail/clients/vscode" };
  activate(context as never);
  const contributed: string[] = MANIFEST.contributes.languageModelTools.map((entry: { name: string }) => entry.name);
  const registered = stub.callsOf("registerTool").map((call) => call.args[0] as string);
  assert.equal(contributed.length, 6);
  for (const name of contributed) assert.equal(registered.filter((each) => each === name).length, 1, name);
  for (const name of registered) assert.ok(contributed.includes(name), name);
  assert.equal(stub.state.tools.length, 6);
  for (const each of stub.state.tools) assert.ok(context.subscriptions.includes(each.disposable), each.name);
});

// The kept write tool and its shared checks were unchanged at main f34ffd7.
// The digest leaves out the two slices that belonged exclusively to the old read tool.
const DECIDE_CODE_SHA256 = "ed003d0d1462b4464a519d83bfa13fe9721d594e4814ae03e64095b882713c85";
const DECIDE_ENTRY_SHA256 = "2509bf82536d2c0084819a8894d4e0c4b8c90601c782c7da6e4b1d8d0e6260c9";
const sha256 = (text: string) => crypto.createHash("sha256").update(text).digest("hex");

test("the write tool's code, its manifest entry and its registration are byte for byte those of main", () => {
  const source = fs.readFileSync(path.join(__dirname, "..", "..", "src", "tools.ts"), "utf8");
  const from = source.indexOf("type DecideInput");
  const end = source.indexOf("\n};\n", source.indexOf("export const decideTool")) + "\n};\n".length;
  assert.ok(from >= 0 && end > from);
  assert.equal(sha256(source.slice(from, end)), DECIDE_CODE_SHA256);
  const entry = MANIFEST.contributes.languageModelTools.find((tool: { name: string }) => tool.name === "hypotrail_decide");
  assert.equal(sha256(JSON.stringify(entry)), DECIDE_ENTRY_SHA256);
  const extension = fs.readFileSync(path.join(__dirname, "..", "..", "src", "extension.ts"), "utf8");
  assert.equal(extension.split("\n").filter((line) => line.includes("hypotrail_decide")).join("\n"), '    vscode.lm.registerTool("hypotrail_decide", decideTool),');
});
