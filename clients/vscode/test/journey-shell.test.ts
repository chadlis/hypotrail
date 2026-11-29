import { test } from "node:test";
import assert from "node:assert/strict";
import contract from "../contract.json";
import { activate } from "../src/extension";
import { openPanel } from "../src/panel";
import { cspProblems, keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { exit, recorder } from "./recorder";

const snapshot = { ok: true, schema_version: "journey/1", write_sequence: 2, pause: { question: "<b>Literal text</b>" } };
const unsupported = exit(2, JSON.stringify({
  ok: false, error: { code: "UNSUPPORTED_CAPABILITY", stage: "study", message: "No journey", details: { command: "journey" } },
}));

const commandOf = ({ args }: { args: string[] }): string => args[contract.first_arguments.length];
const withoutNonce = (document: string): string => document.replace(/nonce="[a-z0-9]+"/gi, 'nonce="nonce"').replace(/'nonce-[a-z0-9]+'/gi, "'nonce-nonce'");

test("the panel command routes a journey-capable Study to one guarded document", async (t) => {
  const [study] = workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(snapshot));

  await runCommand();
  const panel = panelOf();

  assert.deepEqual(calls.map((call) => call.args.slice(contract.first_arguments.length)), [
    ["journey", `--study=${study}`, "--part=pause", "--json"],
  ]);
  assert.equal(panel.documents.length, 1);
  assert.equal("title" in panel && panel.title, "Hypotrail · auto_mpg");
  const [document] = panel.documents;
  assert.ok(document.includes('<div id="app"></div>'));
  assert.ok(!document.includes(snapshot.pause.question));
  assert.deepEqual(cspProblems(document), []);
  assert.deepEqual(panel.options, { enableScripts: true, enableCommandUris: false, enableForms: false, localResourceRoots: [] });

  for (const message of [
    { v: 2, type: "unknown" },
    { v: 1, type: "ready" },
    { v: 2, type: "ready", unexpected: true },
  ]) panel.send(message);
  assert.deepEqual(panel.updates, []);
  assert.equal(calls.length, 1);

  panel.send({ v: 2, type: "ready" });
  assert.deepEqual(panel.updates.map((message) => (message as { type: string }).type), ["init", "snapshot"]);
  assert.deepEqual((panel.updates[1] as { model: unknown }).model, snapshot);
  assert.equal(panel.documents.length, 1);
});

test("a Bike Study routes to the byte-identical legacy document", async (t) => {
  const [study] = workspace(t, ["bike"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, unsupported, success(keptObject("status-success")));

  await runCommand();
  await settle();
  const routed = panelOf();
  const documents = routed.documents.map(withoutNonce);
  assert.equal(calls[0] && commandOf(calls[0]), "journey");
  assert.equal(calls[1] && commandOf(calls[1]), "status");
  routed.dispose();

  // The legacy renderer receives the same status fixture through the same bridge.
  const legacyCalls = recorder(t, success(keptObject("status-success")));
  openPanel({ study });
  await settle();
  assert.equal(commandOf(legacyCalls[0]), "status");
  assert.deepEqual(panelOf().documents.map(withoutNonce), documents);
});

test("a protected journey refusal never falls through to legacy status", async (t) => {
  workspace(t, ["sealed"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, exit(2, JSON.stringify({
    ok: false, error: { code: "RANKING_HELD_OUT_REFUSED", stage: "journey", message: "Protected", details: {} },
  })));

  await runCommand();
  await settle();

  assert.deepEqual(calls.map(commandOf), ["journey"]);
});
