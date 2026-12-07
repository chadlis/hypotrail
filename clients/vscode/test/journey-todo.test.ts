// T28: "To handle" and "Since your last visit" (C-2). "To handle" appears only when something blocks, with the companion's
// items and words; with nothing to handle the block is absent, not empty. "Since your last visit" appears only when the read
// lists a change since the panel's previous read, folded, with its count. The twin digest checks the renderer's layout.
// Use the kept walk for the default screens and controlled inputs for the three blocking cases.
import { test } from "node:test";
import assert from "node:assert/strict";
import contract from "../contract.json";
import * as stub from "./vscode-stub";
import { activate } from "../src/extension";
import { pageModel } from "../src/journey/models/page";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { hasChrome, startChrome } from "./chrome";
import { withSince } from "./journey-states";
import { BLOCKS, SCREENS, compare, region, renderScreen, renderState, keptState, twin, type DomRecord } from "./parity-harness";

// The three states T19d adds, built on the state of step 4: a run stopped before it finished, deliverables gone out of date
// after a write, and a result that failed its integrity check.
const interrupted = () => ({ ...keptState("04-split-pause"), todo: [{ kind: "execution", runs: [{ execution_id: "e1", activity: "split", state: "interrupted" }] }] });
const outOfDate = () => ({ ...keptState("04-split-pause"), todo: [{ kind: "deliverables", artifacts: [{ name: "report", status: "stale", write_sequence: 3, message: "The report dates from write 3." }] }] });
const integrity = () => ({ ...keptState("04-split-pause"), todo: [{ kind: "integrity", limit: { id: "result_integrity", text: "A result's artifact does not match its digest." } }] });

// A region of the build, cut before the footer: until T29 draws Now, the block after these is the page's footer.
const cut = (records: DomRecord[], span: typeof BLOCKS.todo): DomRecord[] => {
  const kept = region(records, span);
  const end = kept.findIndex((record) => record.tag === "footer");
  return end < 0 ? kept : kept.slice(0, end);
};

const texts = (records: DomRecord[]) => records.map((record) => record.text).filter(Boolean);

test("the page model files each item of the read's todo by its kind, and nothing else", () => {
  assert.deepEqual(pageModel.toPageModel(keptState("04-split-pause"), { stage: "v3" }).todo, []);
  assert.deepEqual(pageModel.toPageModel(interrupted(), { stage: "v3" }).todo, [
    { kind: "execution", anchor: "todo:execution", runs: [{ executionId: "e1", activity: "split", step: null, text: null, state: "interrupted" }] },
  ]);
  assert.equal(pageModel.toPageModel(outOfDate(), { stage: "v3" }).todo[0].artifacts[0].revision, 3);
  assert.deepEqual(pageModel.toPageModel({ todo: [{ kind: "unknown" }, "x", null] }, { stage: "v3" }).todo, []);
  assert.equal(pageModel.toPageModel(withSince("04-split-pause"), { stage: "v3" }).since, true);
  assert.equal(pageModel.toPageModel(keptState("04-split-pause"), { stage: "v3" }).since, false);
  assert.equal(pageModel.stepOf("split", ["split"]), "split");
});

const reconfirmation = "Your answer on the variant to compare must be confirmed again: something it depends on changed after you confirmed it.";
const reopenedDecision = { step: "model_variant", n: 11, name: "Variants", text: reconfirmation };
const reopened = { kind: "reopened", anchor: "todo:reopened", decisions: [reopenedDecision] };

test("the page model carries a reopened Decision's text and position from T19d", () => {
  const page = pageModel.toPageModel({ todo: [reopened] }, { stage: "v3" });
  assert.deepEqual(page.todo, [reopened]);
  assert.deepEqual(pageModel.toPageModel({ todo: [{ ...reopened, decisions: [] }] }, { stage: "v3" }).todo, []);
});

test("To handle shows a reopened Decision in the core's words", async (t) => {
  if (!hasChrome(t, "The reopened Decision check")) return;
  const address = await startChrome(t);
  assert.ok(address);
  const state = { ...keptState("04-split-pause"), todo: [reopened] };
  const rendered = cut(await renderState(t, address, state), BLOCKS.todo);
  assert.deepEqual(texts(rendered), ["To handle (1)", "the decision to confirm again", reconfirmation]);
  assert.equal(rendered.find((record) => record.tag === "li")?.values["data-anchor"], "todo:reopened");
});

test("the three blocking states draw the companion's items under To handle, before Since and Now", async (t) => {
  if (!hasChrome(t, "The To handle check")) return;
  const address = await startChrome(t);
  assert.ok(address);

  const run = cut(await renderState(t, address, interrupted()), BLOCKS.todo);
  assert.deepEqual(run.map((record) => `${record.tag}${record.classes.map((name) => "." + name).join("")}`), [
    "section.ht-todo", "h2", "ul", "li", "b", "br", "div.ht-acts", "span.ht-copywrap", "button.ht-copy",
  ]);
  assert.deepEqual(run[0].values, { "data-block": "todo" });
  assert.deepEqual(run[3].values, { "data-anchor": "todo:execution" });
  // An element's own text comes with it, before its children's: the body is the item's own text, after its bold title.
  assert.deepEqual(texts(run), [
    "To handle (1)",
    "The split stopped before it finished; its outcome is unknown. Say so in the chat, in your own words: this panel records nothing.",
    "Interrupted run · Split",
    "Copy \"The split was interrupted; what should we do?\"",
  ]);

  const stale = cut(await renderState(t, address, outOfDate()), BLOCKS.todo);
  assert.deepEqual(texts(stale), [
    "To handle (1)", "They date from write 3 (Write sequence); the study is at write 10 (Write sequence).", "Report out of date", "Ask for it in the chat.",
  ]);
  assert.deepEqual(stale[3].values, { "data-anchor": "todo:deliverables" });

  const page = await renderState(t, address, integrity());
  const failed = cut(page, BLOCKS.todo);
  // The core's text differs from the panel's words for the limit, so it is shown, and the core's own text is in "Details".
  assert.deepEqual(texts(failed), [
    "To handle (1)", "A result failed its integrity check", "A stored result failed its integrity check; it is not cited.",
    "Details", "A result's artifact does not match its digest.",
  ]);
  assert.deepEqual(failed[3].values, { "data-anchor": "todo:integrity" });
  const order = ["todo", "since", "now"].map((block) => page.findIndex((record) => record.values["data-block"] === block));
  assert.ok(order[0] >= 0 && order.every((index, at) => at === 0 || index < 0 || index > order[0]), JSON.stringify(order));
});

test("with nothing to handle the block is absent, not empty, on every screen", async (t) => {
  if (!hasChrome(t, "The To handle check")) return;
  const address = await startChrome(t);
  assert.ok(address);
  for (const screen of SCREENS) {
    const build = await renderScreen(t, address, screen, "current", keptState);
    assert.deepEqual(region(build, BLOCKS.todo), [], screen.id);
    assert.ok(!build.some((record) => record.classes.includes("ht-todo")), screen.id);
    assert.deepEqual(region(twin(screen.id).current, BLOCKS.todo), [], screen.id);
  }
});

test("Since your last visit renders the twin digest layout in current and review", async (t) => {
  if (!hasChrome(t, "The Since check")) return;
  const address = await startChrome(t);
  assert.ok(address);
  for (const screen of SCREENS) {
    for (const view of ["current", "review"] as const) {
      const build = cut(await renderScreen(t, address, screen, view, withSince), BLOCKS.since);
      const expected = region(twin(screen.id)[view], BLOCKS.since);
      assert.deepEqual(compare(build, expected), [], `${screen.id} ${view}`);
    }
  }
});

test("opened, Since your last visit lists one line per change, with \"requested from this panel\" where it applies", async (t) => {
  if (!hasChrome(t, "The Since fold")) return;
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success({ ...keptState("04-split-pause"), since: [
    { write_sequence: 5, kind: "decided", text: "The split was adopted.", engine_text: "Decision confirmed: split." },
    { write_sequence: 6, kind: "requested", text: "A chart was computed.", from_panel: true },
  ] }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="since"] > summary')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-block="since"] > summary').textContent`), "Since your last visit2 changes");
  await page.evaluate(`document.querySelector('[data-block="since"] > summary').click()`);
  await until(page.evaluate, `document.querySelector('[data-digest]')`);
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll('[data-digest] li')].map((li) => li.textContent)`), [
    "other A chart was computed. · requested from this panel", "other The split was adopted.",
  ]);
  const details = `document.querySelector('[data-digest-details]')`;
  assert.equal(await page.evaluate(`${details}?.open`), false);
  assert.equal(await page.evaluate(`${details}.querySelector('summary').textContent`), "Details: the engine's record of these changes");
  const reads = calls.length;
  await page.evaluate(`${details}.querySelector('summary').click()`);
  await until(page.evaluate, `${details}.open`);
  assert.deepEqual(await page.evaluate(`[...${details}.querySelectorAll('[data-engine-text]')].map((line) => [line.dataset.engineText, line.textContent])`), [
    ["digest:0", "Decision confirmed: split."],
  ]);
  assert.equal(calls.length, reads);
});

test("Since your last visit groups recorded changes like the pinned companion", async (t) => {
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success({ ...keptState("04-split-pause"), since: [
    { write_sequence: 4, kind: "confirmed", text: "The split was adopted.", engine_text: "Decision confirmed: split." },
    { write_sequence: 6, kind: "run_failed", text: "The chart run stopped.", engine_text: "The chart failed." },
    { write_sequence: 8, kind: "result_added", text: "A chart was computed." },
    { write_sequence: 10, kind: "result_replaced", text: "A chart was computed again.", from_panel: true },
    { write_sequence: 12, kind: "confirmed", text: "The error measure was adopted." },
  ] }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  const summary = `document.querySelector('[data-block="since"] > summary')`;
  await until(page.evaluate, summary);
  assert.equal(await page.evaluate(`${summary}.textContent`), "Since your last visit5 changes");
  const reads = calls.length;
  await page.evaluate(`${summary}.click()`);
  await until(page.evaluate, `document.querySelector('[data-digest]')`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[data-digest] > li').length`), 4);
  const more = `document.querySelector('[data-digest-more]')`;
  assert.equal(await page.evaluate(`${more}?.open`), false);
  assert.equal(await page.evaluate(`${more}.querySelector('summary').textContent`), "Show all 5 changes");
  assert.deepEqual(await page.evaluate(`(() => {
    const list = getComputedStyle(document.querySelector('[data-digest]'));
    const disclosure = getComputedStyle(${more}.querySelector('summary'));
    return [list.listStyleType, list.display, list.flexDirection, disclosure.cursor];
  })()`), ["none", "flex", "column", "pointer"]);
  await page.evaluate(`${more}.querySelector('summary').click()`);
  await until(page.evaluate, `${more}.open`);
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll('[data-digest] > li, [data-digest-more] li')].map((row) => [
    row.getAttribute('data-group'), row.querySelector('[data-chip]')?.textContent ?? null,
    row.querySelector('[data-digest-text]')?.textContent ?? null, row.querySelector('[data-from-panel]')?.textContent ?? null,
  ])`), [
    ["needs", "needs you", "The chart run stopped.", null],
    ["evaluated", "re-evaluated", "A chart was computed again.", "requested from this panel"],
    ["evaluated", "re-evaluated", "A chart was computed.", null],
    ["resolved", "resolved", "The error measure was adopted.", null],
    ["resolved", "resolved", "The split was adopted.", null],
  ]);
  assert.equal(calls.length, reads);
});

test("refresh reads Since from the last successful Journey snapshot", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const old = keptState("04-split-pause");
  const since = [{ write_sequence: old.write_sequence + 2, kind: "confirmed", text: "The split was adopted." }];
  const current = { ...old, write_sequence: old.write_sequence + 2, since };
  const status = success(keptObject("status-success"));
  const calls = recorder(t, status, success(old), status, success(current));

  await runCommand();
  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  panel.send({ v: 2, type: "refresh" });
  await settle();

  assert.deepEqual(calls.map((call) => call.args.slice(contract.first_arguments.length)), [
    ["status", `--study=${study}`, "--since=0", "--json"],
    ["journey", `--study=${study}`, "--part=all", "--opening-history", "--json"],
    ["status", `--study=${study}`, "--since=0", "--json"],
    ["journey", `--study=${study}`, "--part=all", "--opening-history", `--since=${old.write_sequence}`, "--json"],
  ]);
  assert.deepEqual((panel.updates.at(-1) as { model: { since: unknown } }).model.since, since);
});


test("To handle copies the interrupted run's question without starting a CLI process", async (t) => {
  assert.ok(hasChrome(t, "The interrupted-run copy check"));
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(interrupted()));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  const copy = `document.querySelector('[data-anchor="todo:execution"] button[data-copy-question]')`;
  await until(page.evaluate, copy);
  await page.evaluate(`${copy}.click()`);
  await until(page.evaluate, `document.querySelector('[data-notice]')`);
  assert.equal(calls.length, 2);
  assert.deepEqual(stub.callsOf("clipboard.writeText").map((call) => call.args[0]), [[
    "Question about my Hypotrail study (study-mpg), write 10 (Write sequence).",
    "About: execution e1 (interrupted).",
    "My question: The split was interrupted; what should we do?",
    "This is a question, not a confirmation of anything.",
  ].join("\n")]);
  assert.equal(await page.evaluate(`document.querySelector('[data-copied]').textContent`), "Copied");
});


test("a rejected clipboard write never shows Copied", async (t) => {
  assert.ok(hasChrome(t, "The clipboard failure check"));
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(interrupted()));
  t.mock.method(stub.env.clipboard, "writeText", async () => { throw new Error("clipboard unavailable"); });
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  const copy = `document.querySelector('[data-anchor="todo:execution"] button[data-copy-question]')`;
  await until(page.evaluate, copy);
  await page.evaluate(`${copy}.click()`);
  await until(page.evaluate, `document.querySelector('[data-notice]')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-notice]').textContent`), "The question could not be copied. Nothing was sent.");
  assert.equal(await page.evaluate(`Boolean(document.querySelector('[data-copied]'))`), false);
  assert.equal(calls.length, 2);
});
