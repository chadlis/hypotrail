import assert from "node:assert/strict";
import { test } from "node:test";
import { activate } from "../src/extension";
import { keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { callsOf, state } from "./vscode-stub";
import type { Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import { protocol } from "../src/journey/protocol";

test("the panel opens only a file named by a receipt in its current Study read", async () => {
  const locator = "a".repeat(64);
  const read: Outcome = { outcome: "success", object: { schema_version: "journey/1", write_sequence: 4, deliverables: [
    { locator, files: [{ name: "lesson.html", sha256: "b".repeat(64) }] },
  ] } };
  const calls: string[][] = [];
  const receive = journeyReceiver(read, async () => read, () => {}, {
    openDelivery: async (receipt: string, name: string) => { calls.push([receipt, name]); return true; },
  });

  receive(protocol.envelope("open_delivery", { receipt: "c".repeat(64), fileName: "lesson.html" }));
  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "../lesson.html" }));
  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "other.html" }));
  assert.deepEqual(calls, []);

  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "lesson.html" }));
  assert.deepEqual(calls, [[locator, "lesson.html"]]);
});


test("a verified delivery opens its checked text through the read-only editor", async (t) => {
  workspace(t, ["study"]);
  activate({ subscriptions: [] } as never);
  const locator = "a".repeat(64);
  const name = "lesson\t{path}.html";
  const content = "<p>A lesson from recorded evidence.</p>";
  const calls = recorder(t, success(keptObject("status-success")), success({
    ok: true, schema_version: "journey/1", write_sequence: 4, deliverables: [
      { locator, files: [{ name, sha256: "b".repeat(64) }] },
    ],
  }), success({ ok: true, file: { name, language: "html", content } }));
  let uri: { scheme: string; path: string } | undefined;
  let shown: string | undefined;
  state.shown = async (target) => {
    uri = target as typeof uri;
    assert.ok(uri);
    shown = state.textProviders.get(uri.scheme)?.provideTextDocumentContent(uri);
    return {};
  };
  await runCommand();
  panelOf().send(protocol.envelope("open_delivery", { receipt: locator, fileName: name }));
  await settle();
  assert.ok(calls[2].args.includes(`--file-name=${name}`));
  assert.equal(uri?.scheme, "hypotrail-delivery");
  assert.equal(shown, content);
  assert.ok(uri && uri.path.endsWith(`/${name}`));
  assert.equal(state.textProviders.get(uri.scheme)?.provideTextDocumentContent(uri), undefined);
  assert.deepEqual(callsOf("executeCommand").map(({ args }) => args[0]), [
    "workbench.action.files.setActiveEditorReadonlyInSession",
  ]);
});
