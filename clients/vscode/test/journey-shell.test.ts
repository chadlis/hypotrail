import { test } from "node:test";
import assert from "node:assert/strict";
import contract from "../contract.json";
import { activate } from "../src/extension";
import { openPanel, openStudyRoute } from "../src/panel";
import { protocol } from "../src/journey/protocol";
import { journeyReceiver } from "../src/journey/controller";
import { startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { cspProblems, keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { keptState } from "./parity-harness";
import { exit, recorder } from "./recorder";
import * as stub from "./vscode-stub";

const snapshot = { ok: true, schema_version: "journey/1", write_sequence: 2, pause: { question: "<b>Literal text</b>" } };
const unsupported = exit(2, JSON.stringify({
  ok: false, error: { code: "UNSUPPORTED_CAPABILITY", stage: "study", message: "No journey", details: { command: "journey" } },
}));

const commandOf = ({ args }: { args: string[] }): string => args[contract.first_arguments.length];
const withoutNonce = (document: string): string => document.replace(/nonce="[a-z0-9]+"/gi, 'nonce="nonce"').replace(/'nonce-[a-z0-9]+'/gi, "'nonce-nonce'");

test("the panel command routes a journey-capable Study to one guarded document", async (t) => {
  const [study] = workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(snapshot));

  await runCommand();
  const panel = panelOf();

  assert.deepEqual(calls.map((call) => call.args.slice(contract.first_arguments.length)), [
    ["status", `--study=${study}`, "--since=0", "--json"],
    ["journey", `--study=${study}`, "--part=all", "--opening-history", "--json"],
  ]);
  assert.equal(panel.documents.length, 1);
  assert.equal("title" in panel && panel.title, "Hypotrail · auto_mpg");
  const [document] = panel.documents;
  assert.ok(document.includes('<div id="app"></div>'));
  assert.ok(!document.includes(snapshot.pause.question));
  assert.deepEqual(cspProblems(document), []);
  assert.deepEqual(panel.options, { enableScripts: true, enableCommandUris: false, enableForms: false, enableFindWidget: true, localResourceRoots: [] });

  for (const message of [
    { v: 2, type: "unknown" },
    { v: 1, type: "ready" },
    { v: 2, type: "ready", unexpected: true },
  ]) panel.send(message);
  assert.deepEqual(panel.updates, []);
  assert.equal(calls.length, 2);

  panel.send({ v: 2, type: "ready" });
  assert.deepEqual(panel.updates.map((message) => (message as { type: string }).type), ["init", "learn_state", "snapshot"]);
  assert.equal((panel.updates[0] as { stage: string }).stage, "v3");
  assert.equal((panel.updates[0] as { surface: unknown }).surface, "panel");
  // The host adds the Study's folder to the read, which heads the panel (T27).
  assert.deepEqual((panel.updates[2] as { model: unknown }).model, { ...snapshot, study });
  assert.equal(panel.documents.length, 1);
});

test("the protocol keeps the optional init surface from the companion", () => {
  const init = protocol.envelope("init", {
    stage: "v0", reviewer: false, learningLayer: true, chatInsert: false, task: "regression", language: "en",
  });
  assert.deepEqual(protocol.validateOutgoing(init), init);
  for (const surface of ["panel", "whatif"]) {
    const withSurface = { ...init, surface };
    assert.deepEqual(protocol.validateOutgoing(withSurface), withSurface);
  }
  assert.equal(protocol.validateOutgoing({ ...init, surface: "unknown" }), null);
});

test("a Bike Study routes to the byte-identical legacy document", async (t) => {
  const [study] = workspace(t, ["bike"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), unsupported, success(keptObject("status-success")));

  await runCommand();
  await settle();
  const routed = panelOf();
  const documents = routed.documents.map(withoutNonce);
  assert.equal(calls[0] && commandOf(calls[0]), "status");
  assert.equal(calls[1] && commandOf(calls[1]), "journey");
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
  const calls = recorder(t, success(keptObject("status-success")), exit(2, JSON.stringify({
    ok: false, error: { code: "RANKING_HELD_OUT_REFUSED", stage: "journey", message: "Protected", details: {} },
  })));

  await runCommand();
  await settle();

  assert.deepEqual(calls.map(commandOf), ["status", "journey"]);
});

test("a refused status stops routing before any journey or legacy follow-up read", async (t) => {
  workspace(t, ["refused"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, exit(2, JSON.stringify({
    ok: false, error: { code: "RANKING_HELD_OUT_REFUSED", stage: "status", message: "Protected", details: {} },
  })));

  await runCommand();
  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  panel.send({ v: 2, type: "refresh" });
  await settle();
  assert.deepEqual(calls.map(commandOf), ["status", "status"]);
  // The learning store answers the ready message too, whatever the read.
  assert.deepEqual(panel.updates.map((message) => (message as { type: string }).type), ["init", "learn_state", "load_error", "load_error"]);
});

test("refresh checks status before reading a journey after the Study changes", async (t) => {
  workspace(t, ["changes"]);
  activate({ subscriptions: [] } as never);
  const allowed = success(keptObject("status-success"));
  const denied = exit(2, JSON.stringify({
    ok: false, error: { code: "RANKING_HELD_OUT_REFUSED", stage: "status", message: "Protected", details: {} },
  }));
  const calls = recorder(t, allowed, success(snapshot), allowed, success(snapshot), denied, denied);
  await runCommand();
  const panel = panelOf();
  for (let i = 0; i < 3; i++) {
    panel.send({ v: 2, type: "refresh" });
    await settle();
  }
  assert.deepEqual(calls.map(commandOf), ["status", "journey", "status", "journey", "status", "status"]);
  assert.deepEqual(panel.updates.map((message) => (message as { type: string }).type), ["snapshot", "load_error", "load_error"]);
  assert.equal(panel.documents.length, 1);
});

test("a Journey anchor waits for the document and its snapshot, and is sent again until the page acknowledges it", async () => {
  const messages: { type: string; anchor?: unknown }[] = [];
  const first = { outcome: "success" as const, object: snapshot };
  const receiver = journeyReceiver(first, async () => first, (message) => messages.push(message));
  receiver.navigate("path:prediction_time");
  receiver.navigate("todo:reopened");
  await receiver.refresh();
  assert.ok(messages.every((message) => message.type !== "navigate"));
  receiver({ v: 2, type: "ready" });
  assert.deepEqual(messages.slice(-2).map((message) => message.type), ["snapshot", "navigate"]);
  assert.equal(messages.at(-1)?.anchor, "todo:reopened");
  // A document made again before it acknowledged the anchor receives it again.
  receiver({ v: 2, type: "ready" });
  assert.equal(messages.filter((message) => message.type === "navigate").length, 2);
  receiver({ v: 2, type: "navigated", anchor: "todo:reopened" });
  receiver({ v: 2, type: "ready" });
  assert.equal(messages.filter((message) => message.type === "navigate").length, 2);
});

test("a link to the open Study reaches its webview once the hidden document is shown again", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(snapshot));
  await runCommand();
  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  panel.setVisible(false);
  await openStudyRoute({ study, anchor: "path:prediction_time" });
  panel.setVisible(true);
  panel.send({ v: 2, type: "ready" });
  assert.equal(panel.documents.length, 1);
  assert.equal(calls.length, 2);
  assert.deepEqual(panel.updates.filter((entry: any) => entry.type === "navigate").map((entry: any) => entry.anchor),
    ["path:prediction_time"]);
});

test("an anchored link to a Study whose Track serves no Journey is refused and opens nothing", async (t) => {
  const [study] = workspace(t, ["bike"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), unsupported);
  await openStudyRoute({ study, anchor: "now" });
  assert.deepEqual(stub.callsOf("showErrorMessage").map((call) => call.args), [[contract.link_refusal]]);
  assert.deepEqual(stub.callsOf("createWebviewPanel"), []);
});

test("a Now link leaves its heading focused after the learning state reaches the real webview", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the anchor check.");
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await openStudyRoute({ study, anchor: "now" });
  const panel = panelOf();
  const page = await livePage(t, address, panel, panel.documents[0], 720, 730, null, `
    window.deliveredTypes = [];
    window.addEventListener("message", ({ data }) => window.deliveredTypes.push(data.type));
  `);
  await until(page.evaluate, `window.deliveredTypes.includes("navigate") && window.deliveredTypes.includes("learn_state")`);
  assert.equal(await page.evaluate(`document.activeElement === document.querySelector('[data-anchor="now"] h2')`), true);
});
