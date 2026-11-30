// T28: "To handle" and "Since your last visit" (C-2). "To handle" appears only when something blocks, with the companion's
// items and words; with nothing to handle the block is absent, not empty. "Since your last visit" appears only when the read
// lists a change since the panel's previous read, folded, with its count; its region equals the twin's on every screen.
// The states are synthetic until T19d keeps the walk's reads (D-136).
import { test } from "node:test";
import assert from "node:assert/strict";
import { pageModel } from "../src/journey/models/page";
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

  const failed = cut(await renderState(t, address, integrity()), BLOCKS.todo);
  assert.deepEqual(texts(failed).slice(0, 2), ["To handle (1)", "A result failed its integrity check"]);
  assert.deepEqual(failed[3].values, { "data-anchor": "todo:integrity" });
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
