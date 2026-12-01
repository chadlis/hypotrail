// T28: "To handle" and "Since your last visit" (C-2). "To handle" appears only when something blocks, with the companion's
// items and words; with nothing to handle the block is absent, not empty. "Since your last visit" appears only when the read
// lists a change since the panel's previous read, folded, with its count; its region equals the twin's on every screen.
// The states are synthetic until T19d keeps the walk's reads (D-136).
import { test } from "node:test";
import assert from "node:assert/strict";
import contract from "../contract.json";
import { activate } from "../src/extension";
import { pageModel } from "../src/journey/models/page";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { hasChrome, startChrome } from "./chrome";
import { withSince } from "./journey-states";
import { BLOCKS, SCREENS, compare, region, renderScreen, renderState, syntheticState, twin, type DomRecord } from "./parity-harness";

// The three states T19d adds, built on the state of step 4: a run stopped before it finished, deliverables gone out of date
// after a write, and a result that failed its integrity check.
const interrupted = () => ({ ...syntheticState("04-split-pause"), todo: [{ kind: "execution", runs: [{ execution_id: "e1", activity: "split", state: "interrupted" }] }] });
const outOfDate = () => ({ ...syntheticState("04-split-pause"), todo: [{ kind: "deliverables", artifacts: [{ name: "report", status: "stale", write_sequence: 3, message: "The report dates from write 3." }] }] });
const integrity = () => ({ ...syntheticState("04-split-pause"), todo: [{ kind: "integrity", limit: { id: "result_integrity", text: "A result's artifact does not match its digest." } }] });

// A region of the build, cut before the footer: until T29 draws Now, the block after these is the page's footer.
const cut = (records: DomRecord[], span: typeof BLOCKS.todo): DomRecord[] => {
  const kept = region(records, span);
  const end = kept.findIndex((record) => record.tag === "footer");
  return end < 0 ? kept : kept.slice(0, end);
};

const texts = (records: DomRecord[]) => records.map((record) => record.text).filter(Boolean);

test("the page model files each item of the read's todo by its kind, and nothing else", () => {
  assert.deepEqual(pageModel.toPageModel(syntheticState("04-split-pause"), { stage: "v3" }).todo, []);
  assert.deepEqual(pageModel.toPageModel(interrupted(), { stage: "v3" }).todo, [
    { kind: "execution", anchor: "todo:execution", runs: [{ executionId: "e1", activity: "split", state: "interrupted" }] },
  ]);
  assert.equal(pageModel.toPageModel(outOfDate(), { stage: "v3" }).todo[0].artifacts[0].revision, 3);
  assert.deepEqual(pageModel.toPageModel({ todo: [{ kind: "unknown" }, "x", null] }, { stage: "v3" }).todo, []);
  assert.equal(pageModel.toPageModel(withSince("04-split-pause"), { stage: "v3" }).since, true);
  assert.equal(pageModel.toPageModel(syntheticState("04-split-pause"), { stage: "v3" }).since, false);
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
  const state = { ...syntheticState("04-split-pause"), todo: [reopened] };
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
    "To handle (1)", "They date from write 3 (Write sequence); the study is at write 6 (Write sequence).", "Report out of date", "Ask for it in the chat.",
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
    const build = await renderScreen(t, address, screen, "current", syntheticState);
    assert.deepEqual(region(build, BLOCKS.todo), [], screen.id);
    assert.ok(!build.some((record) => record.classes.includes("ht-todo")), screen.id);
    assert.deepEqual(region(twin(screen.id).current, BLOCKS.todo), [], screen.id);
  }
});

test("on every screen of the twin, Since your last visit equals the reference's, current and review", async (t) => {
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
  recorder(t, success(keptObject("status-success")), success({ ...syntheticState("04-split-pause"), since: [
    { write_sequence: 5, kind: "decided", text: "The split was adopted." },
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
    "The split was adopted.", "A chart was computed. · requested from this panel",
  ]);
});

test("refresh reads Since from the last successful Journey snapshot", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const old = syntheticState("04-split-pause");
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
    ["journey", `--study=${study}`, "--part=pause", "--json"],
    ["status", `--study=${study}`, "--since=0", "--json"],
    ["journey", `--study=${study}`, "--part=all", `--since=${old.write_sequence}`, "--json"],
  ]);
  assert.deepEqual((panel.updates.at(-1) as { model: { since: unknown } }).model.since, since);
});
