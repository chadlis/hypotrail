import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import {
  BLOCKS, CHARTS, KEPT_READS, SCREENS, compare, excluding, keptState, region, renderScreen, splitNumbers, tableRows, twin, type DomRecord,
} from "./parity-harness";

const TWIN = path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en");

const node = (tag: string, text = "", values: Record<string, string> = {}, classes: string[] = []): DomRecord => ({
  tag, classes, data: Object.keys(values).sort(), values, text,
});

test("the fifteen screens name their states and every kept state and twin loads", () => {
  assert.equal(SCREENS.length, 15);
  assert.deepEqual(SCREENS[3], { id: "04-split", step: "split", state: "04-split-pause", review: "05-error_metric-pause", navigate: false });
  assert.deepEqual(SCREENS[9], { id: "10-models", step: "models", state: "12-model_variant-pause", review: null, navigate: true });
  assert.deepEqual(SCREENS[14], { id: "15-done", step: "done", state: "18-done", review: null, navigate: false });
  assert.deepEqual(SCREENS.filter((screen) => screen.navigate).map((screen) => screen.id), ["10-models"]);
  for (const screen of SCREENS) {
    const reference = twin(screen.id);
    assert.ok(reference.current.length > 0 && reference.review.length > 0 && reference.chat.length > 0, screen.id);
    assert.equal(keptState(screen.state).schema_version, "journey/1", screen.state);
  }
  assert.throws(() => keptState("00-absent-pause"), /No kept read .*00-absent-pause.*T19b/);
  assert.throws(() => twin("../package"), /Unknown screen/);
});

test("the screen table follows the twin's screens and its journey captures", () => {
  // A journey capture is "<NN>-<step>[-pause|-run|-read].json"; branch, what-if and screen files carry a further dot or "@".
  const captures = fs.readdirSync(TWIN).filter((name) => /^\d{2}-[a-z_]+(-pause|-run|-read)?\.json$/.test(name))
    .map((name) => name.replace(/\.json$/, "")).sort();
  const stepOf = (capture: string) => capture.replace(/^\d{2}-/, "").replace(/-(pause|run|read)$/, "");
  const ids = fs.readdirSync(TWIN).filter((name) => name.endsWith(".dom.json")).map((name) => name.replace(/\.dom\.json$/, "")).sort();
  const steps = ids.map((id) => id.replace(/^\d{2}-/, ""));
  // A screen's current view is the last capture of its step and its review view the first capture of the next step.
  // Models has no state of its own: it shows the Model variant state navigated to path:models, with one view, and so
  // does the completion screen. Both twin slots of those two screens hold the same projection.
  const last = (step: string) => captures.filter((capture) => stepOf(capture) === step).at(-1);
  const first = (step: string) => captures.find((capture) => stepOf(capture) === step);
  const ordinary = steps.filter((step) => step !== "models");
  const expected = ids.map((id, index) => {
    const step = steps[index];
    const own = step === "models" ? "model_variant" : step;
    const next = ordinary[ordinary.indexOf(own) + 1];
    const single = step === "models" || next === undefined;
    if (single) assert.deepEqual(twin(id).current, twin(id).review, id);
    return { id, step, state: last(own), review: single ? null : first(next), navigate: step === "models" };
  });
  assert.equal(expected.length, 15);
  assert.deepEqual(SCREENS, expected);
});

test("a kept state is read by its base name, so a directory part cannot leave the kept-read folder", (t) => {
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), "kept-read-"));
  t.after(() => fs.rmSync(outside, { recursive: true, force: true }));
  fs.writeFileSync(path.join(outside, "14-model_choice-pause.journey.out"), JSON.stringify({ outside: true }));
  const kept = keptState("14-model_choice-pause");
  assert.deepEqual(keptState(path.relative(KEPT_READS, path.join(outside, "14-model_choice-pause"))), kept);
  assert.deepEqual(keptState("sub/14-model_choice-pause"), kept);
});

test("a screen renders from its kept read unless another loader is given", async (t) => {
  const screen = { ...SCREENS[0], state: "00-absent-pause" };
  await assert.rejects(renderScreen(t, "http://127.0.0.1:9", screen, "current"), /No kept read for 00-absent-pause/);
});

test("numbers split from their text keep the displayed precision", () => {
  assert.deepEqual(splitNumbers("MAE 3.69 mpg, -0.15, 56.6% of 1,234 rows (318)"), {
    skeleton: "MAE # mpg, #, # of # rows (#)", numbers: ["3.69", "-0.15", "56.6%", "1,234", "318"],
  });
  assert.deepEqual(splitNumbers("Step 4/14 · Q1"), { skeleton: "Step #/# · Q#", numbers: ["4", "14", "1"] });
  assert.deepEqual(splitNumbers("No figure"), { skeleton: "No figure", numbers: [] });
});

test("the three checks report structure, text and number differences in that order", () => {
  const reference = [node("section", "", { "data-anchor": "now" }), node("p", "Error 3.69 mpg"), node("p", "Next: the split")];
  assert.deepEqual(compare(reference, reference), []);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.70 mpg"), node("p", "Next: a split")], reference), [
    { check: "number", index: 1, anchor: "now", reference: "3.69", build: "3.70" },
    { check: "text", index: 2, anchor: "now", reference: "Next: the split", build: "Next: a split" },
  ]);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.69 mpg", {}, ["x"]), reference[2]], reference), [
    { check: "structure", index: 1, anchor: "now", reference: "p", build: "p.x" },
  ]);
  // Elements after a structure difference are not compared, even where their text or class differs too.
  assert.deepEqual(compare([reference[0], node("p", "Error 3.70 mpg", {}, ["x"]), node("p", "Next: a split"), node("span")], reference), [
    { check: "structure", index: 1, anchor: "now", reference: "p", build: "p.x" },
  ]);
  assert.deepEqual(compare(reference.slice(0, 2), reference), [
    { check: "structure", index: 2, anchor: "now", reference: "p", build: "(none)" },
  ]);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.69")], [reference[0], node("p", "Error 3.69 mpg")]), [
    { check: "text", index: 1, anchor: "now", reference: "Error 3.69 mpg", build: "Error 3.69" },
  ]);
});

test("an exception names a row of the parity table, an anchor, the reference figure and a bounded tolerance", () => {
  assert.ok(tableRows().includes("G-1"));
  const anchor = "path:model_choice";
  const reference = [node("li", "", { "data-anchor": anchor }), node("span", "EBM 3.40 mpg, linear 3.69 mpg, 56.6%")];
  const ebm = { row: "G-1", anchor, check: "number" as const, reference: "3.40", tolerance: 0.15 };
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.52 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }), []);
  // The exception names one figure: the linear model's figure under the same anchor stays checked.
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.40 mpg, linear 3.70 mpg, 56.6%")], reference, { exceptions: [ebm] }), [
    { check: "number", index: 1, anchor, reference: "3.69", build: "3.70" },
  ]);
  assert.equal(compare([reference[0], node("span", "EBM 3.56 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }).length, 1);
  assert.equal(compare([reference[0], node("span", "EBM 3.5 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }).length, 1);
  assert.equal(compare([reference[0], node("span", "EBM 3.52 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [{ ...ebm, anchor: "now" }] }).length, 1);
  const percent = { ...ebm, reference: "56.6%" };
  assert.equal(compare([reference[0], node("span", "EBM 3.40 mpg, linear 3.69 mpg, 56.7%")], reference, { exceptions: [percent] }).length, 1);
  const text = { row: "G-1", anchor, check: "text" as const, reference: "EBM 3.40 mpg, linear 3.69 mpg, 56.6%" };
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.40 mpg")], reference, { exceptions: [text] }), []);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...ebm, tolerance: 0.2 }] }), /at most 0.15/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, tolerance: 0.1 }] }), /at most 0.15/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, check: "structure" } as never] }), /not an exception/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, row: "G-99" }] }), /G-99 is not a row/);
});

test("regions and chart spans are cut the same way on the twin's flat element list", () => {
  const { current } = twin("04-split");
  const header = region(current, BLOCKS.header);
  assert.equal(header[0].values["data-block"], "header");
  assert.ok(header.some((record) => record.values["data-block"] === "progress"));
  assert.ok(!header.some((record) => record.tag === "main"));
  const now = region(current, BLOCKS.now);
  assert.equal(now[0].values["data-anchor"], "now");
  assert.ok(!now.some((record) => record.values["data-block"] === "path"));
  assert.ok(now.some((record) => record.values["data-chart"] === "folds"));
  const withoutCharts = excluding(now, [CHARTS]);
  assert.ok(!withoutCharts.some((record) => record.values["data-chart"] !== undefined));
  assert.ok(!withoutCharts.some((record) => record.classes.includes("sc-svg") && !record.classes.includes("sc-pic")));
  assert.ok(withoutCharts.some((record) => record.classes.includes("sc-pic")));
  assert.ok(withoutCharts.some((record) => record.data.includes("data-reading")));
  assert.equal(region(current, BLOCKS.path)[0].values["data-block"], "path");
  assert.equal(region(current, BLOCKS.tools).at(-1), current.at(-1));
  assert.deepEqual(region(current, BLOCKS.todo), []);
});
