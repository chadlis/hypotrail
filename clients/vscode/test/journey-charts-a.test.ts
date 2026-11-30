// T31: the charts of steps 1 to 6 (block 3, "To answer, look"), drawn by media/components/stepcharts.ts in the built document
// from the old panel's inputs on the English twin (test/parity-charts-a.json) and compared, element by element, with the twin's
// fixture of each step's screen.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { renderHtml } from "../src/journey/html";
import { CHROME, openDocument, opened, startChrome } from "./chrome";
import { PROJECT, fixture, type Projected } from "./parity-projection";

type Screen = { questions: { id: string; n: number; chart: string; chartData: unknown }[]; snapshot?: unknown; data?: unknown };
const INPUTS: { screens: Record<string, Screen> } = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-a.json"), "utf8"));
const SCREENS = ["01-discover_data", "02-prediction_time", "03-feature_availability", "04-split", "05-error_metric", "06-success_criterion"];
const KINDS = ["sample_table", "structure_bars", "moment_timeline", "variables_board", "partition_strata", "folds", "metric_bars", "criterion_example"];

// The render loop's focus keeping (T26b) gives focusable elements `data-focus-id`; a chart does not.
const withoutFocusIds = (list: Projected[]) => list.map((element) => ({ ...element, data: element.data.filter((name) => name !== "data-focus-id") }));

// Each chart of a screen's Now, from its `div.sc-chart` to the reading that follows it.
function charts(screen: string): Projected[][] {
  const { current } = fixture(screen);
  const out: Projected[][] = [];
  current.forEach((element, start) => {
    if (!element.classes.includes("sc-chart")) return;
    let end = start + 1;
    while (!current[end].classes.includes("sc-readx")) end += 1;
    out.push(withoutFocusIds(current.slice(start, end)));
  });
  return out;
}

const CONTEXT = (screen: string) => `({
  format: Hypotrail.format,
  snapshot: ${JSON.stringify(INPUTS.screens[screen].snapshot ?? null)},
  data: (view) => (view === "data" && ${JSON.stringify(INPUTS.screens[screen].data ?? null)} ? { model: ${JSON.stringify(INPUTS.screens[screen].data ?? null)} } : null),
  want: () => {},
})`;

async function page(t: TestContext) {
  assert.ok(fs.existsSync(CHROME), "The chart check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the chart check.");
  return opened(t, address, renderHtml(), 420, 700, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({ postMessage: (message) => window.posted.push(message), getState() {}, setState() {} });
  `);
}

test("the charts of steps 1 to 6 have the DOM of the twin's step screens", async (t) => {
  const evaluate = await page(t);
  const drawn: string[] = [];
  for (const screen of SCREENS) {
    const expected = charts(screen);
    const { questions } = INPUTS.screens[screen];
    assert.equal(questions.length, expected.length, `${screen}: one chart per question`);
    const actual = await evaluate(`(() => {
      const ctx = ${CONTEXT(screen)};
      return ${JSON.stringify(questions)}.map((q) => {
        const node = Hypotrail.el("div", { className: "sc-chart", "data-chart": q.chart }, Hypotrail.components.stepChart(ctx, q, null));
        document.getElementById("app").appendChild(node);
        return ${PROJECT}(node);
      });
    })()`);
    questions.forEach((q, index) => {
      assert.deepEqual(actual[index], expected[index], `${screen}: ${q.chart}`);
      drawn.push(q.chart);
    });
  }
  assert.deepEqual([...new Set(drawn)].sort(), [...KINDS].sort());
  assert.deepEqual(await evaluate("Hypotrail.components.STEP_CHART_KINDS"), KINDS);
});

// The old component's markup for each chart (4ef4925), drawn, after the slider moved, and the sample's folds: the oracle of
// geometry and attributes, which the fixtures do not record.
const GOLDEN: Record<string, { drawn: string; moved?: string; folds?: string[] }> =
  JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-a.golden.json"), "utf8")).charts;

test("each chart of steps 1 to 6 has the old component's markup, before and after the slider moves", async (t) => {
  const evaluate = await page(t);
  const actual: typeof GOLDEN = {};
  for (const screen of SCREENS) {
    Object.assign(actual, await evaluate(`(() => {
      const ctx = ${CONTEXT(screen)};
      return Object.fromEntries(${JSON.stringify(INPUTS.screens[screen].questions)}.map((q) => {
        const node = document.createElement("div");
        node.append(...Hypotrail.components.stepChart(ctx, q, null));
        const out = { drawn: node.innerHTML };
        const slider = node.querySelector("[data-timeline-slider]");
        if (slider) {
          slider.value = "0";
          slider.dispatchEvent(new Event("input"));
          out.moved = node.innerHTML;
        }
        if (q.chart === "sample_table") {
          out.folds = Hypotrail.components.stepSampleFolds(ctx, (id, summary, body) => {
            const fold = document.createElement("details");
            fold.setAttribute("data-fold-id", id);
            fold.setAttribute("data-summary", summary);
            fold.appendChild(body());
            return fold;
          }, "sc-now-discover_data-data.row").map((fold) => fold.outerHTML);
        }
        return [q.chart, out];
      }));
    })()`));
  }
  assert.deepEqual(Object.keys(actual).sort(), [...KINDS].sort());
  for (const kind of KINDS) assert.deepEqual(actual[kind], GOLDEN[kind], kind);
});

test("each chart of steps 1 to 6 has its accessible name, and a region the person can scroll is named", async (t) => {
  const evaluate = await page(t);
  const names: Record<string, string[]> = {};
  for (const screen of SCREENS) {
    Object.assign(names, await evaluate(`(() => {
      const ctx = ${CONTEXT(screen)};
      return Object.fromEntries(${JSON.stringify(INPUTS.screens[screen].questions)}.map((q) => {
        const node = Hypotrail.el("div", {}, Hypotrail.components.stepChart(ctx, q, null));
        return [q.chart, [...node.querySelectorAll("[role=img], [role=region]")].map((e) => e.getAttribute("role") + ": " + e.getAttribute("aria-label"))];
      }));
    })()`));
  }
  assert.deepEqual(names, {
    sample_table: ["region: Preview of development rows"],
    structure_bars: ["img: Structure of the development rows: counts of rows, distinct names, rows in repeated groups and exact duplicates"],
    moment_timeline: ['img: Prediction-moment timeline, a scenario assumption. Moment after "Body and weight fixed". Known before: cylinders, displacement, horsepower, weight, origin. Known after: none. Uncertain: acceleration.'],
    variables_board: ['img: Prediction-moment timeline, a scenario assumption. Moment after "Body and weight fixed". Known before: cylinders, displacement, horsepower, weight, origin. Known after: none. Uncertain: acceleration.'],
    partition_strata: ["img: Draw of the 80 sealed rows among the target bins, beside the 318 development rows. Counts only."],
    folds: ["img: Cross-validation with 5 folds: the 318 development rows in 5 blocks in the order of model year; in each round one block is predicted by a model fitted on the others; the 80 sealed rows stay aside."],
    metric_bars: ["img: Made-up example: errors 1, 1, 1, 1, 6; their mean, the MAE, is 2; the root of the mean of their squares, the RMSE, is about 2.83."],
    criterion_example: ["img: Made-up example: the reference, the criterion's minimum, the current method, the PO's target"],
  });
});

test("moving the prediction-moment slider redraws the timeline and posts no message", async (t) => {
  const evaluate = await page(t);
  const result = await evaluate(`(() => {
    const ctx = ${CONTEXT("02-prediction_time")};
    const [q] = ${JSON.stringify(INPUTS.screens["02-prediction_time"].questions)};
    const chart = Hypotrail.el("div", {}, Hypotrail.components.stepChart(ctx, q, null));
    document.getElementById("app").appendChild(chart);
    const slider = chart.querySelector("[data-timeline-slider]");
    const before = { value: slider.value, max: slider.max, text: slider.getAttribute("aria-valuetext"), posted: window.posted.length };
    slider.value = "0";
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    return {
      before,
      after: slider.getAttribute("aria-valuetext"),
      marker: [...chart.querySelectorAll("text")].map((node) => node.textContent).filter((text) => /moment$/.test(text)),
      kept: chart.querySelector("[data-kept]").textContent,
      dropped: chart.querySelector("[data-dropped]").textContent,
      posted: window.posted,
    };
  })()`);
  assert.deepEqual(result.before, { value: "1", max: "2", text: 'after "Body and weight fixed"', posted: 1 });
  assert.equal(result.after, 'after "Engine designed"');
  assert.deepEqual(result.marker, ["moved moment"]);
  assert.equal(result.kept, "Known before the moment (4): cylinders, displacement, horsepower, origin");
  assert.equal(result.dropped, "Known after (1): weight");
  // The only message the document ever posted is its own "ready": the slider sends nothing.
  assert.deepEqual(result.posted, [{ v: 2, type: "ready" }]);
});

test("the slider moved by the keyboard, by a change event and by the pointer posts no message", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The chart check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the chart check.");
  const page = await openDocument(t, address, renderHtml(), 420, 700, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({ postMessage: (message) => window.posted.push(message), getState() {}, setState() {} });
  `);
  const evaluate = async (expression: string) => (await page.send("Runtime.evaluate", { expression, returnByValue: true })).result.value;
  const box = await evaluate(`(() => {
    const ctx = ${CONTEXT("02-prediction_time")};
    const [q] = ${JSON.stringify(INPUTS.screens["02-prediction_time"].questions)};
    document.getElementById("app").append(...Hypotrail.components.stepChart(ctx, q, null));
    const slider = document.querySelector("[data-timeline-slider]");
    slider.focus();
    const r = slider.getBoundingClientRect();
    return { x: r.left + 2, y: r.top + r.height / 2, focused: document.activeElement === slider };
  })()`);
  assert.equal(box.focused, true);
  const key = async (code: string, keyCode: number) => {
    for (const type of ["keyDown", "keyUp"]) await page.send("Input.dispatchKeyEvent", { type, key: code, code, windowsVirtualKeyCode: keyCode });
  };
  await key("ArrowLeft", 37);
  const afterKey = await evaluate(`document.querySelector("[data-timeline-slider]").getAttribute("aria-valuetext")`);
  await key("ArrowRight", 39);
  await key("ArrowRight", 39);
  const afterKeys = await evaluate(`document.querySelector("[data-timeline-slider]").getAttribute("aria-valuetext")`);
  await evaluate(`document.querySelector("[data-timeline-slider]").dispatchEvent(new Event("change", { bubbles: true }))`);
  for (const type of ["mousePressed", "mouseReleased"]) {
    await page.send("Input.dispatchMouseEvent", { type, x: box.x, y: box.y, button: "left", clickCount: 1 });
  }
  const afterPointer = await evaluate(`document.querySelector("[data-timeline-slider]").getAttribute("aria-valuetext")`);
  assert.deepEqual([afterKey, afterKeys, afterPointer], ['after "Engine designed"', 'after "Performance tests"', 'after "Engine designed"']);
  assert.deepEqual(await evaluate("window.posted"), [{ v: 2, type: "ready" }]);
});

test("the sample's folds name the dictionary and the rows with a question mark as the twin does", async (t) => {
  const evaluate = await page(t);
  const result = await evaluate(`(() => {
    const ctx = ${CONTEXT("01-discover_data")};
    const folds = Hypotrail.components.stepSampleFolds(ctx, (id, summary, body) => {
      const node = Hypotrail.el("details", { "data-fold-id": id }, [Hypotrail.el("summary", { text: summary })]);
      node.appendChild(body());
      return node;
    }, "sc-now-discover_data-data.row");
    return folds.map((node) => ({ id: node.dataset.foldId, summary: node.querySelector("summary").textContent,
      rows: node.querySelectorAll("tr").length, marks: node.querySelectorAll(".sc-q").length }));
  })()`);
  const summaries = fixture("01-discover_data").current.filter((e, i, list) => e.tag === "summary" && list[i - 1].classes.includes("sc-f")).map((e) => e.text);
  assert.deepEqual(result.map((fold: { summary: string }) => fold.summary), summaries.slice(0, 2));
  assert.deepEqual(result, [
    { id: "sc-now-discover_data-data.row-dict", summary: "The 9 columns and their meaning", rows: 10, marks: 0 },
    { id: "sc-now-discover_data-data.row-q", summary: 'The 6 rows with "?", without the target', rows: 7, marks: 0 },
  ]);
});

test("a chart kind not drawn yet, a missing input and a failing drawing each say so in one line", async (t) => {
  const evaluate = await page(t);
  const result = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format, snapshot: null, data: () => null };
    const line = (nodes) => nodes.map((node) => [node.className, node.dataset.chartUnavailable, node.textContent]);
    return {
      unknown: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "toString" }, null)),
      later: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "model_dots" }, null)),
      noData: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "folds", chartData: null }, null)),
      reading: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "sample_table" }, null)),
      structure: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "structure_bars" }, null)),
      // A snapshot whose structure lacks its duplicates: the drawing throws, and says so.
      failing: line(Hypotrail.components.stepChart({ ...ctx, snapshot: { dataStructure: {} } }, { id: "q", chart: "structure_bars" }, null)),
    };
  })()`);
  const kind = [["sc-unavailable", "kind", "Chart not available in this version."]];
  assert.deepEqual(result, {
    unknown: kind, later: kind, noData: kind, structure: kind, failing: kind,
    reading: [["sc-unavailable", "reading", "Reading the registered values..."]],
  });
});
