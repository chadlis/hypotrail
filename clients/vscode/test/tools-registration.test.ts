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
  assert.equal(contributed.length, 7);
  for (const name of contributed) assert.equal(registered.filter((each) => each === name).length, 1, name);
  for (const name of registered) assert.ok(contributed.includes(name), name);
  assert.equal(stub.state.tools.length, 7);
  for (const each of stub.state.tools) assert.ok(context.subscriptions.includes(each.disposable), each.name);
});

// The digest of the interval from `type DecideInput` to the end of `decideTool`, taken after T20 removed the old read tool's helpers
// from that interval. The input type and `decideTool` itself keep the digests they have at main 0af65a8, so the write tool is unchanged.
const DECIDE_INPUT_SHA256 = "93fe9ab9b574074107fc0548fa9d0cf33b1aeec5fd668432e7ff8275b1163e31";
const DECIDE_TOOL_SHA256 = "c67d38af484a117494cad983308cf7856b0a93e8f648b4d2272d3d26a9dbe8db";
const DECIDE_CODE_SHA256 = "ed003d0d1462b4464a519d83bfa13fe9721d594e4814ae03e64095b882713c85";
const DECIDE_ENTRY_SHA256 = "2509bf82536d2c0084819a8894d4e0c4b8c90601c782c7da6e4b1d8d0e6260c9";
const sha256 = (text: string) => crypto.createHash("sha256").update(text).digest("hex");

test("the write tool's code, its manifest entry and its registration are byte for byte those of main", () => {
  const source = fs.readFileSync(path.join(__dirname, "..", "..", "src", "tools.ts"), "utf8");
  const from = source.indexOf("type DecideInput");
  const end = source.indexOf("\n};\n", source.indexOf("export const decideTool")) + "\n};\n".length;
  assert.ok(from >= 0 && end > from);
  // T18 adds the final test's own modal before the write. Hash main's interval with that addition taken out.
  const modalFrom = source.indexOf("// The final test is opened by the person");
  const modalEnd = source.indexOf("export const decideTool");
  const modalCall = [
    "    if (!(await finalTestConfirmed(resolved.study, input))) {",
    "      return answer(`Nothing was sent to the CLI: the user did not open the final test in the extension's dialog. Ask the user whether to open it, then call ${DECIDE} again.`);",
    "    }",
    "",
  ].join("\n");
  assert.ok(from < modalFrom && modalFrom < modalEnd);
  const withModal = source.slice(from, modalFrom) + source.slice(modalEnd, end);
  assert.equal(withModal.split(modalCall).length, 2);
  // chadlis/hypotrail#625 (#269) refuses a proxy Decision at Model choice or Conclusion and asks the person's modal for a human one,
  // with helpers that sit in the modal's interval above. Hash main's interval with these two additions taken out too.
  const proxyLine = "  if (personOnlyQuestion(input)) return PERSON_ONLY_PROXY;\n";
  const personCall = [
    "    const personOnly = await personOnlyRefusal(resolved.study, input);",
    "    if (personOnly !== undefined) return answer(personOnly);",
    "",
  ].join("\n");
  for (const added of [proxyLine, personCall]) assert.equal(withModal.split(added).length, 2, added);
  const checked = withModal.replace(modalCall, "").replace(proxyLine, "").replace(personCall, "");
  assert.equal(sha256(checked), DECIDE_CODE_SHA256);
  assert.equal(sha256(checked.slice(0, checked.indexOf("\n};\n") + "\n};\n".length)), DECIDE_INPUT_SHA256);
  assert.equal(sha256(checked.slice(checked.indexOf("export const decideTool"))), DECIDE_TOOL_SHA256);
  const entry = MANIFEST.contributes.languageModelTools.find((tool: { name: string }) => tool.name === "hypotrail_decide");
  assert.equal(sha256(JSON.stringify(entry)), DECIDE_ENTRY_SHA256);
  const extension = fs.readFileSync(path.join(__dirname, "..", "..", "src", "extension.ts"), "utf8");
  assert.equal(extension.split("\n").filter((line) => line.includes("hypotrail_decide")).join("\n"), '    vscode.lm.registerTool("hypotrail_decide", decideTool),');
});
