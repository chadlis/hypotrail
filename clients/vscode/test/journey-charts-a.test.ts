// T31: the charts of steps 1 to 6 (block 3, "To answer, look"), drawn by media/components/stepcharts.ts in the built document
// from the old panel's inputs on the twin (test/parity-charts-a.json) and compared, element by element, with the twin's fixture
// of each step's screen through the shared parity harness. The kept journey/1 reads serve the same chart data, except where
// the sealed replay differs from the twin (#561); the two sealed T29 comparisons draw the charts from those kept reads.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { renderHtml } from "../src/journey/html";
import { CHROME, openDocument, opened, startChrome } from "./chrome";
import { CHARTS, IDENTITY, SCREENS as TWIN_SCREENS, compare, region, keptData, keptState, renderScreen, twin, type DomRecord } from "./parity-harness";

// The harness's projection, applied to one drawing instead of the whole #app.
const PROJECT = `((node) => [node, ...node.querySelectorAll("*")].map((element) => {
  const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
  return { tag: element.localName, classes: [...element.classList], data,
    values: Object.fromEntries(${JSON.stringify(IDENTITY)}.filter((name) => data.includes(name)).map((name) => [name, element.getAttribute(name)])),
    text: [...element.childNodes].filter((child) => child.nodeType === Node.TEXT_NODE).map((child) => child.nodeValue).join("") };
}))`;

type Screen = { questions: { id: string; n: number; chart: string; chartData: unknown }[]; snapshot?: unknown; data?: unknown };
const INPUTS: { screens: Record<string, Screen> } = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-a.json"), "utf8"));
const SCREENS = ["01-discover_data", "02-prediction_time", "03-feature_availability", "04-split", "05-error_metric", "06-success_criterion"];
const KINDS = ["sample_table", "structure_bars", "moment_timeline", "variables_board", "partition_strata", "folds", "metric_bars", "criterion_example"];

// The render loop's focus keeping (T26b) gives focusable elements `data-focus-id`; a chart does not.
const withoutFocusIds = (list: DomRecord[]) => list.map((element) => ({ ...element, data: element.data.filter((name) => name !== "data-focus-id") }));

// Each chart of a screen's Now, the harness's CHARTS span from each data-chart record.
function charts(screen: string): DomRecord[][] {
  const { current } = twin(screen);
  return current.flatMap((record, start) => (CHARTS.from(record) ? [withoutFocusIds(region(current.slice(start), CHARTS))] : []));
}

// The questions of a screen's current card in its kept read, with `chart_data` under the old panel's key.
type Question = { id: string; n: number; chart: string; chartData: any };
function questions(screen: string): Question[] {
  const entry = TWIN_SCREENS.find((candidate) => candidate.id === screen);
  assert.ok(entry, screen);
  const card = keptState(entry.state).cards.steps.find((step: { state: string }) => step.state === "current");
  return card.questions.map((q: { id: string; n: number; chart: string; chart_data: unknown }) => ({ id: q.id, n: q.n, chart: q.chart, chartData: q.chart_data }));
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
    const asked = INPUTS.screens[screen].questions;
    assert.equal(asked.length, expected.length, `${screen}: one chart per question`);
    const actual = await evaluate(`(() => {
      const ctx = ${CONTEXT(screen)};
      return ${JSON.stringify(asked)}.map((q) => {
        const node = Hypotrail.el("div", { className: "sc-chart", "data-chart": q.chart }, Hypotrail.components.stepChart(ctx, q, null));
        document.getElementById("app").appendChild(node);
        return ${PROJECT}(node);
      });
    })()`);
    asked.forEach((q, index) => {
      assert.deepEqual(compare(actual[index], expected[index]), [], `${screen}: ${q.chart}`);
      drawn.push(q.chart);
    });
  }
  assert.deepEqual([...new Set(drawn)].sort(), [...KINDS].sort());
  // The kinds of steps 1 to 6 come first; the later steps add theirs after them (T32 to T33b).
  assert.deepEqual((await evaluate("Hypotrail.components.STEP_CHART_KINDS")).slice(0, KINDS.length), KINDS);
});

// The kept reads keep floats at six significant digits (tests/_parity_late_walk.py).
const sixDigits = (value: unknown): unknown => typeof value === "number" ? Number(value.toPrecision(6))
  : Array.isArray(value) ? value.map(sixDigits)
  : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, sixDigits(item)])) : value;
// The sealed replay writes its own memberships: 400 development and 40 sealed rows, with no recorded strata (#561).
const REPLAY_SPLIT = ["split.sealed", "split.folds"];
const shapeOf = (value: unknown): unknown => Array.isArray(value) ? value.map(shapeOf)
  : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, shapeOf(item)]))
  : typeof value;

test("the kept reads serve the twin's chart data at steps 1 to 6, the replay's own split apart", () => {
  for (const screen of SCREENS) {
    const kept = questions(screen);
    const twinInputs = INPUTS.screens[screen].questions;
    assert.deepEqual(kept.map(({ id, n, chart }) => ({ id, n, chart })), twinInputs.map(({ id, n, chart }) => ({ id, n, chart })), screen);
    kept.forEach((q, index) => {
      if (REPLAY_SPLIT.includes(q.id)) return;
      // The twin carried the structure beside its cards; the kept read serves it in the question, from the walk's own rows.
      if (q.id === "data.structure") {
        assert.deepEqual(shapeOf(q.chartData), shapeOf(STRUCTURE), `${screen}: ${q.id}`);
        return;
      }
      assert.deepEqual(q.chartData, sixDigits(twinInputs[index].chartData ?? null), `${screen}: ${q.id}`);
    });
  }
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
  const summaries = twin("01-discover_data").current.filter((e: DomRecord, i: number, list: DomRecord[]) => e.tag === "summary" && list[i - 1].classes.includes("sc-f")).map((e: DomRecord) => e.text);
  assert.deepEqual(result.map((fold: { summary: string }) => fold.summary), summaries.slice(0, 2));
  assert.deepEqual(result, [
    { id: "sc-now-discover_data-data.row-dict", summary: "The 9 columns and their meaning", rows: 10, marks: 0 },
    { id: "sc-now-discover_data-data.row-q", summary: 'The 6 rows with "?", without the target', rows: 7, marks: 0 },
  ]);
});

test("the rows with a question mark that a journey/1 data part serves draw the fold the twin draws from the same rows", async (t) => {
  const evaluate = await page(t);
  type Special = { nRows: number; columns: string[]; items: { rowKey: string; cells: (string | null)[] }[] };
  const old = INPUTS.screens["01-discover_data"].data as { specialRows: Special };
  const twinRows = old.specialRows;
  // The twin's six rows as `journey --part data` serves them: each cell under its column, the special cell empty.
  const served = { result_id: "exploration-1", columns: twinRows.columns, n_rows: twinRows.nRows, items: twinRows.items.map((row) => ({
    row_key: row.rowKey, values: Object.fromEntries(twinRows.columns.map((name, i) => [name, row.cells[i]])) })) };
  const model = { ...(keptData("01-discover_data") as object), special_rows: served };
  const drawn = (data: unknown) => evaluate(`(() => {
    const ctx = { format: Hypotrail.format, snapshot: null, data: (view) => (view === "data" ? { model: ${JSON.stringify(data)} } : null) };
    const folds = Hypotrail.components.stepSampleFolds(ctx, (id, summary, body) => {
      const node = Hypotrail.el("details", {}, [Hypotrail.el("summary", { text: summary })]);
      node.appendChild(body());
      return node;
    }, "sc-now-discover_data-data.row");
    return folds.slice(1).map((fold) => [...fold.querySelectorAll("*")].map((node) => [node.tagName, node.className, node.children.length ? "" : node.textContent]));
  })()`);
  const [mine, theirs] = [await drawn(model), await drawn(old)];
  assert.deepEqual(mine, theirs);
  // The fold's summary is the twin's, and its cells are the twin's: the special cell empty, no target column.
  const summaries = twin("01-discover_data").current.filter((e: DomRecord, i: number, list: DomRecord[]) => e.tag === "summary" && list[i - 1].classes.includes("sc-f")).map((e: DomRecord) => e.text);
  assert.equal(mine[0]?.[0]?.[2], summaries[1]);
  assert.equal(mine[0].filter(([tag]: string[]) => tag === "TR").length, 7);
});

test("a chart kind not drawn yet, a missing input and a failing drawing each say so in one line", async (t) => {
  const evaluate = await page(t);
  const result = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format, snapshot: null, data: () => null };
    const line = (nodes) => nodes.map((node) => [node.className, node.dataset.chartUnavailable, node.textContent]);
    return {
      unknown: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "toString" }, null)),
      // nested_cv is a kind the old panel did not draw either.
      later: line(Hypotrail.components.stepChart(ctx, { id: "q", chart: "nested_cv" }, null)),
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

// Every step's chart is ported (T31 to T33b): a kind drawn at steps 1 to 11 is drawn on a later card too (the final test shows
// the split's strata), and a card past step 14 draws no chart.
test("a chart of a kind drawn at steps 1 to 11 is drawn on the cards of steps 12 and 13, and on no card past step 14", async (t) => {
  const evaluate = await page(t);
  const strata = INPUTS.screens["04-split"].questions.find((q) => q.chart === "partition_strata");
  assert.ok(strata);
  const result = await evaluate(`(() => {
    const ctx = ${CONTEXT("04-split")};
    const q = ${JSON.stringify(strata)};
    const count = (card, question) => Hypotrail.components.stepChart(ctx, question, card).length;
    const bars = { id: "q", chart: "bars", source: {}, chartData: { bars: [{ label: "a", value: 1 }] } };
    return { split: count({ n: 4 }, q), finalTest: count({ n: 13 }, q), quality: count({ n: 7 }, bars), models: count({ n: 10 }, bars),
      variants: count({ n: 11 }, bars), choice: count({ n: 12 }, bars), past: count({ n: 15 }, bars) };
  })()`);
  assert.ok(result.split > 0 && result.quality > 0 && result.models > 0 && result.variants > 0);
  assert.ok(result.finalTest > 0 && result.choice > 0);
  assert.equal(result.past, 0);
});

// A journey/1 read has no `dataStructure` and no `finalTest` beside its cards: the structure bars draw from the question's
// `chart_data` (spec 2.4, row 20), whose keys are those of the old digest's `data_structure`, with the development rows beside
// them. The values are the twin capture's (reference-en/01-discover_data.json, digest `data_structure` and
// `final_test.development_rows`).
const STRUCTURE = { development_rows: 318, duplicates: { rows: 0, identical_feature_rows: 0 },
  groups: [{ column: "car_name", groups: 254, rows_in_repeated_groups: 107 }] };

test("the structure bars draw from the question's chart_data of a journey/1 read, as the twin's step 1 shows them", async (t) => {
  const evaluate = await page(t);
  const [, expected] = charts("01-discover_data");
  const read = keptState("01-discover_data");
  const [actual, markup] = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format, snapshot: ${JSON.stringify(read)}, data: () => null, want: () => {} };
    const q = { id: "data.structure", n: 2, chart: "structure_bars", chartData: ${JSON.stringify(STRUCTURE)} };
    const node = Hypotrail.el("div", { className: "sc-chart", "data-chart": q.chart }, Hypotrail.components.stepChart(ctx, q, null));
    document.getElementById("app").appendChild(node);
    return [${PROJECT}(node), node.innerHTML];
  })()`);
  assert.deepEqual(compare(actual, expected), []);
  assert.equal(markup, GOLDEN.structure_bars.drawn);
});

// The sealed replay of step 1 as the panel draws it: the kept Data view answers the page's request (#565), and the kept read
// answers the structure question from the data card's look (#564). Only the walk's own numbers and rows may differ from the twin.
test("the sealed replay of step 1 draws the sample, its folds and the structure question's reading as the twin does", async (t) => {
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the replay check.");
  const screen = TWIN_SCREENS.find((entry) => entry.id === "01-discover_data")!;
  const drawn = await renderScreen(t, address, screen, "current");
  const shape = (records: DomRecord[]) => {
    const card = records.slice(records.findIndex((record) => record.values["data-block"] === "answer"),
      records.findIndex((record) => record.values["data-block"] === "limit"));
    return {
      rows: card.filter((record) => record.classes.includes("sc-key")).length,
      folds: card.filter((record, index) => record.tag === "summary" && card[index - 1]?.classes.includes("sc-f")).map((record) => record.text),
      parts: card.filter((record) => record.classes.includes("sc-rl")).map((record) => record.text),
      pending: card.filter((record) => record.classes.includes("sc-pending") || record.classes.includes("sc-unavailable")).length,
      structure: card.filter((record) => record.data.includes("data-structure-bars")).length,
    };
  };
  const expected = shape(twin("01-discover_data").current);
  // The walk's invented rows hold no empty horsepower cell, so its data card finds no row with "?" and draws no such fold.
  expected.folds = expected.folds.filter((summary) => !summary.includes('"?"'));
  assert.deepEqual(shape(drawn), expected);
});

// Spec v2 T31 lists media/css/lesson.css among the files it ports: the companion's style sheet at 4ef4925, as the English twin
// embeds it, gives the lesson pattern's folds, readings and lead their look.
test("the lesson pattern's folds, conclusion and lead take the old lesson style sheet", async (t) => {
  const evaluate = await page(t);
  const styles = await evaluate(`(() => {
    const { fold, intro } = Hypotrail.components;
    const lire = fold("lire", "How to read it", ["Each bar counts rows."]);
    const more = fold("more", "Learn more", ["A fold for a chip."]);
    const lead = intro("At this step, a lead.");
    const conclusion = Hypotrail.el("p", { className: "ht-concl" }, ["What we conclude."]);
    document.getElementById("app").append(lire, more, lead, conclusion);
    const style = (node) => getComputedStyle(node);
    return {
      fold: style(lire).borderLeftWidth, rounded: style(lire).borderTopLeftRadius !== "0px",
      marker: getComputedStyle(lire.querySelector("summary"), "::before").content,
      more: style(more).borderLeftWidth, lead: style(lead).borderLeftWidth, conclusion: style(conclusion).borderLeftWidth,
    };
  })()`);
  assert.deepEqual(styles, { fold: "4px", rounded: true, marker: '"▸"', more: "4px", lead: "2px", conclusion: "3px" });
});
