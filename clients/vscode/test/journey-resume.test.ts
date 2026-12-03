import assert from "node:assert/strict";
import { test } from "node:test";
import * as fs from "node:fs";
import * as path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { activate } from "../src/extension";
import { studyKey } from "../src/journey/controller";
import { DEBOUNCE_MS } from "../src/journey/watch";
import { keptObject, panelOf, runCommand, settle, success } from "./panel-harness";
import { state } from "./vscode-stub";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, toolOf, workspace } from "./tools-harness";
import { openDocument, startChrome } from "./chrome";
import { renderHtml } from "../src/journey/html";
import { previousDaySequence, rememberVisit } from "../src/journey/visits";

const RUN = "hypotrail_run";
const READ = "hypotrail_read_study";
const attempt = "one-interrupted-development-fit";
const words = ["Record the baseline run as interrupted, please."];
const stopped = "The mean baseline stopped before it finished: its outcome is unknown.";
const preview = exit(0, JSON.stringify({
  ok: true, write_sequence: 8, todo: [{ kind: "execution", runs: [
    { execution_id: attempt, activity: "fit.baseline", recoverable: true, state: "suspected", text: stopped },
  ] }],
}));

test("recovery confirms the person's exact words and starts only the recover writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, preview, preview, exit(0, JSON.stringify({ ok: true, attempt: { attempt_id: attempt, technical_status: "interrupted" } })));
  const input = { study, command: "recover", arguments: [`--attempt=${attempt}`, `--words=${JSON.stringify(words)}`], read_sequence: 8 };
  const prepared = await toolOf(RUN).prepareInvocation!({ input }, {}) as { confirmationMessages: { message: string } };
  assert.ok(prepared.confirmationMessages.message.includes(words[0]));
  assert.ok(prepared.confirmationMessages.message.includes(stopped));
  assert.equal(JSON.parse((await invokeAlone(RUN, input)).split("\n").at(-1)!).attempt.technical_status, "interrupted");
  assert.equal(calls.length, 3);
  assert.deepEqual(calls[2].args, [...FIRST, "recover", `--study=${study}`, `--attempt=${attempt}`, "--read-sequence=8", "--words-stdin", "--json"]);
});

test("recovery refuses a stale confirmation before starting the writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, preview);
  const input = {
    study, command: "recover",
    arguments: [`--attempt=${attempt}`, `--words=${JSON.stringify(words)}`],
    read_sequence: 7,
  };
  assert.match(await invokeAlone(RUN, input), /^Refused \(STUDY_CHANGED\)/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length], "journey");
});

test("a resumed read keeps the previous visit private and returns recap and changes together", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const old = { write_sequence: 8, kind: "requested", text: "A previous change." };
  const recent = { write_sequence: 10, kind: "run_interrupted", text: stopped };
  const store = new Map<string, unknown>();
  const globalState = { get: (key: string) => store.get(key), update: async (key: string, value: unknown) => { store.set(key, value); } };
  await rememberVisit(globalState, study, 8, new Date(2000, 0, 1), "chat");
  state.tools.length = 0;
  activate({ subscriptions: [], globalState } as never);
  const calls = recorder(t, exit(0, JSON.stringify({
    ok: true, write_sequence: 10, steps: { recap: "The plan, in order.", list: [] }, pause: null,
    since: [old, recent],
  })));
  const answer = await invokeAlone(READ, { study, part: "resume" });
  assert.equal(calls.length, 1);
  assert.ok(calls[0].args.includes("--since=0"));
  assert.ok(!calls[0].args.includes("--since=8"));
  const result = JSON.parse(answer.split("\n")[1]);
  assert.equal(result.recap, "The plan, in order.");
  assert.deepEqual(result.since, [recent]);
  assert.equal(result.resume_from, undefined);
});

test("the panel resumes from the Write sequence shown on the previous day for this Study", async () => {
  const cache = new Map<string, unknown>();
  const store = { get: (key: string) => cache.get(key), update: async (key: string, value: unknown) => { cache.set(key, value); } };
  const firstDay = new Date(2026, 11, 2, 12);
  const nextDay = new Date(2026, 11, 3, 12);
  await rememberVisit(store, "/workspace/first", 8, firstDay);
  assert.equal(previousDaySequence(store, "/workspace/first", 10, firstDay), undefined);
  assert.equal(previousDaySequence(store, "/workspace/first", 10, nextDay), 8);
  assert.equal(previousDaySequence(store, "/workspace/second", 10, nextDay), undefined);
  assert.equal(previousDaySequence(store, "/workspace/first", 6, nextDay), undefined);
  for (const invalid of [8.5, Infinity, NaN, -1]) {
    assert.equal(previousDaySequence(store, "/workspace/first", invalid, nextDay), undefined);
    await rememberVisit(store, "/workspace/first", invalid, nextDay);
    assert.equal(previousDaySequence(store, "/workspace/first", 10, nextDay), 8);
  }
});


test("a later-day panel opens with the recap and keeps Since in its place", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const page = await openDocument(t, address, renderHtml(), 600, 900, `
    window.acquireVsCodeApi = () => ({postMessage() {}, getState: () => ({folds: {since: false, 'since-resume': false}}), setState() {}});
  `);
  const result = await page.send("Runtime.evaluate", {
    expression: `
      const receive = (data) => window.dispatchEvent(new MessageEvent("message", {data: {v: 2, ...data}}));
      const model = {schema_version: 'journey/1', write_sequence: 10, resumed: true,
        steps: {recap: "The plan, in order.", total: 14, list: [], current: null},
        since: [{write_sequence: 10, kind: "requested", text: "A chart was computed."}]};
      receive({type: "init", stage: "v3", reviewer: false, learningLayer: true, chatInsert: false, task: "regression"});
      receive({type: "snapshot", revision: 10, model});
      const recap = document.querySelector('main [data-resumed-recap] + [data-block="since"]')?.previousElementSibling?.textContent;
      const headerHasRecap = Boolean(document.querySelector('header [data-resumed-recap]'));
      const since = document.querySelector('main [data-block="since"] > summary')?.textContent;
      receive({type: "snapshot", revision: 11, model: {...model, write_sequence: 11, since: []}});
      const recapWithNoChanges = document.querySelector('main [data-resumed-recap] + details:not([open])[data-block="since"]')?.previousElementSibling?.textContent;
      receive({type: "snapshot", revision: 12, model: {...model, write_sequence: 12, resumed: false, since: []}});
      ({recap, since, headerHasRecap, recapWithNoChanges, ordinaryHasSince: Boolean(document.querySelector('[data-block="since"]'))});
    `, returnByValue: true,
  });
  assert.equal(result.exceptionDetails, undefined);
  assert.deepEqual(result.result.value, {
    recap: "The plan, in order.", since: "Since your last visit1 change", headerHasRecap: false,
    recapWithNoChanges: "The plan, in order.", ordinaryHasSince: false,
  });
});


test("a fresh next-day chat discovers the Study's earlier chat read", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const store = new Map<string, unknown>([
    [`hypotrail.visit.chat.${studyKey(study)}`, { day: new Date(2000, 0, 1).toDateString(), sequence: 8 }],
  ]);
  state.tools.length = 0;
  activate({ subscriptions: [], globalState: {
    get: (key: string) => store.get(key), update: async (key: string, value: unknown) => { store.set(key, value); },
  } } as never);
  const pause = success({ ok: true, write_sequence: 10, steps: { recap: "The plan, in order.", list: [] }, pause: null });
  const refused = exit(2, JSON.stringify({ ok: false, error: { code: "STUDY_CHANGED" } }));
  const recap = success({ ok: true, write_sequence: 10, steps: { recap: "The plan, in order.", list: [] },
    since: [{ write_sequence: 10, kind: "run_interrupted", text: stopped }] });
  const calls = recorder(t, pause, pause, refused, pause, recap, pause);
  const current = async () => JSON.parse((await invokeAlone(READ, { study })).split("\n")[1]);
  const first = await current();
  assert.equal(first.resume_available, true);
  assert.equal(first.resume_from, undefined);
  assert.equal((await current()).resume_available, true);
  assert.match(await invokeAlone(READ, { study, part: "resume" }), /STUDY_CHANGED/);
  assert.equal((await current()).resume_available, true);
  assert.match(await invokeAlone(READ, { study, part: "resume" }), /The plan, in order/);
  assert.equal((await current()).resume_available, undefined);
  assert.equal(calls.length, 6);
});

test("a pending watcher refresh leaves the previous-day recap in the first delivered snapshot", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const journal = path.join(study, "write_journal");
  fs.mkdirSync(journal);
  const stored = new Map<string, unknown>();
  const globalState = { get: (key: string) => stored.get(key), update: async (key: string, value: unknown) => { stored.set(key, value); } };
  await rememberVisit(globalState, study, 8, new Date(2000, 0, 1));
  activate({ subscriptions: [], globalState } as never);
  const status = success({ ...keptObject("status-success"), write_sequence: 10 });
  const read = { schema_version: "journey/1", ok: true, write_sequence: 10, steps: {
    recap: "The plan, in order.", list: [], total: 14, current: null,
  }, since: [{ write_sequence: 10, kind: "requested", text: "A chart was computed." }] };
  const calls = recorder(t, status, success(read), status, success({ ...read, write_sequence: 11, since: [] }));
  await runCommand();
  const panel = panelOf();
  t.after(() => panel.dispose());
  fs.writeFileSync(path.join(journal, "000011.json"), "{}");
  await delay(DEBOUNCE_MS + 150);
  panel.send({ v: 2, type: "ready" });
  await settle();
  const snapshots = (panel.updates as { type: string; model?: Record<string, unknown> }[]).filter((update) => update.type === "snapshot");
  assert.equal(snapshots[0]?.model?.resumed, true);
  assert.deepEqual(snapshots[0]?.model?.since, read.since);
  assert.equal(calls.length, 4);
});

test("a panel retry keeps the previous-day cursor through an initial refusal", async (t) => {
  for (const stage of ["status", "journey"]) {
    await t.test(stage, async (t) => {
      const { studies: [study] } = workspace(t, ["study"]);
      const stored = new Map<string, unknown>();
      const globalState = { get: (key: string) => stored.get(key), update: async (key: string, value: unknown) => { stored.set(key, value); } };
      const previous = new Date(2000, 0, 1);
      await rememberVisit(globalState, study, 8, previous);
      activate({ subscriptions: [], globalState } as never);
      const status = success({ ...keptObject("status-success"), write_sequence: 10 });
      const refusal = exit(2, JSON.stringify({ ok: false, error: { code: "STUDY_CHANGED" } }));
      const read = { schema_version: "journey/1", ok: true, write_sequence: 10,
        steps: { recap: "The plan, in order.", list: [] }, since: [{ write_sequence: 10, kind: "run_interrupted", text: stopped }] };
      const initial = stage === "status" ? [refusal] : [status, refusal];
      const calls = recorder(t, ...initial, status, success(read), status, success({ ...read, since: [] }));
      await runCommand();
      const panel = panelOf();
      t.after(() => panel.dispose());
      panel.send({ v: 2, type: "ready" });
      await settle();
      const visitKey = `hypotrail.visit.${studyKey(study)}`;
      assert.deepEqual(stored.get(visitKey), { day: previous.toDateString(), sequence: 8 });
      panel.send({ v: 2, type: "refresh" });
      await settle();
      panel.send({ v: 2, type: "refresh" });
      await settle();
      const reads = calls.filter(({ args }) => args.includes("journey"));
      assert.ok(reads.at(-2)?.args.includes("--since=0"));
      assert.ok(reads.every(({ args }) => !args.includes("--since=8")));
      assert.ok(reads.at(-1)?.args.includes("--since=10"));
      const snapshots = (panel.updates as { type: string; model?: Record<string, unknown> }[]).filter((update) => update.type === "snapshot");
      assert.equal(snapshots[0]?.model?.resumed, true);
      assert.deepEqual(snapshots[0]?.model?.since, read.since);
      assert.equal(snapshots[1]?.model?.resumed, undefined);
      assert.deepEqual(stored.get(visitKey), { day: new Date().toDateString(), sequence: 10 });
    });
  }
});
