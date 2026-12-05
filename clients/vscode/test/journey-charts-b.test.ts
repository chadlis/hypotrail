// T32: the charts of steps 7 to 9, drawn from synthetic chart states of the English twin and compared, element by element,
// with the DOM fixtures of the reference (spec 6.0, the DOM check): the computing state of step 7, the two charts of step 8,
// the three charts of step 9 with their "Other charts (n)" folds, and the pause note of step 9.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { type Projected, chartPage, chartSlice, differences, fixture, matching, section, state } from "./journey-charts";
import { CHARTS_B_CONTEXT } from "./parity-golden";

const has = (classes: string[], name: string) => classes.includes(name);

// Row G-38 of docs/parity/table.md, the owner's decision on #589 (point 5, "The horsepower histogram has no Y axis"):
// the horsepower histogram of step 8 gains a Y axis of counts that the twin and the old component lack. Its first
// element is the one record the twin has not; the old component's markup gains exactly these elements at its start.
const G38_AXIS_DIFFERENCE = { check: "structure", index: 2, anchor: null, reference: "rect.sc-f-pen", build: "line.sc-s-muted" };
const G38_AXIS_MARKUP: Record<string, string> = {
  "08-preprocessing/prep.changed": "<line x1=\"30\" y1=\"115\" x2=\"30\" y2=\"12\" class=\"sc-s-muted\" stroke-width=\"1\"></line><line x1=\"27\" y1=\"115\" x2=\"30\" y2=\"115\" class=\"sc-s-muted\" stroke-width=\"1\"></line><text x=\"25\" y=\"119\" font-size=\"10\" text-anchor=\"end\" class=\"sc-f-muted\">0</text><line x1=\"27\" y1=\"88.96\" x2=\"30\" y2=\"88.96\" class=\"sc-s-muted\" stroke-width=\"1\"></line><text x=\"25\" y=\"92.96\" font-size=\"10\" text-anchor=\"end\" class=\"sc-f-muted\">25</text><line x1=\"27\" y1=\"62.92\" x2=\"30\" y2=\"62.92\" class=\"sc-s-muted\" stroke-width=\"1\"></line><text x=\"25\" y=\"66.92\" font-size=\"10\" text-anchor=\"end\" class=\"sc-f-muted\">50</text><line x1=\"27\" y1=\"36.88\" x2=\"30\" y2=\"36.88\" class=\"sc-s-muted\" stroke-width=\"1\"></line><text x=\"25\" y=\"40.88\" font-size=\"10\" text-anchor=\"end\" class=\"sc-f-muted\">75</text><text x=\"0\" y=\"8\" font-size=\"10\" text-anchor=\"start\" class=\"sc-f-muted\">rows</text>",
};

test("step 7 while computing shows the pending line of each question, as the reference", async (t) => {
  const evaluate = await chartPage(t);
  const reference = matching(fixture("07-structural_eda").current, (e) => e.tag === "p" && has(e.classes, "sc-pending"));
  const chartState = state("07-structural_eda");
  const built: Projected[][] = [];
  for (const question of chartState.card.questions) built.push(await section(evaluate, chartState, question.id));
  assert.equal(reference.length, 2);
  assert.deepEqual(differences(built.flat(), reference.flat()), []);
});

test("step 8's two charts equal the reference's elements", async (t) => {
  const evaluate = await chartPage(t);
  const current = fixture("08-preprocessing").current;
  const chartState = state("08-preprocessing");
  assert.deepEqual(differences(await section(evaluate, chartState, "prep.changed"), chartSlice(current, "distribution_before_after")), [G38_AXIS_DIFFERENCE]);
  assert.deepEqual(differences(await section(evaluate, chartState, "prep.unchanged"), chartSlice(current, "verdicts_table")), []);
});

// A journey/1 read carries no `qualityVerdicts` beside its cards: the verdicts table draws from the question's `chart_data`
// (spec 2.4, row 20), keyed as the old digest's `quality_verdicts`. The verdicts are the twin's, moved there.
test("step 8's verdicts table draws from the question's chart_data of a journey/1 read, as the reference", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("08-preprocessing");
  const { resultId, columns } = chartState.snapshot.qualityVerdicts;
  delete chartState.snapshot.qualityVerdicts;
  const question = chartState.card.questions.find((q: { id: string }) => q.id === "prep.unchanged");
  question.chartData = { result_id: resultId, columns };
  assert.deepEqual(differences(await section(evaluate, chartState, "prep.unchanged"), chartSlice(fixture("08-preprocessing").current, "verdicts_table")), []);
});

// A journey/1 read carries each question's registered aggregates in its `chart_data` (spec 2.4, row 20). Until the panel has
// read the Evidence, the charts of steps 8 and 9 draw them. The aggregates are the twin's records, keyed as the engine
// serves them (step_cards.py), and no Evidence is read.
function withChartData(name: string): any {
  const chartState = state(name);
  const byId = chartState.values.byId;
  const pick = (record: any, keys: string[]) => Object.fromEntries(keys.map((key) => [key, record[key]]));
  for (const question of chartState.card.questions) {
    const record = byId[question.resultId];
    const result = { result_id: question.resultId };
    if (question.chart === "distribution_before_after") {
      question.chartData = { ...result, column: record.column, bins: record.numeric.bins, log_bins: record.numeric.log_bins ?? null };
    } else if (question.chart === "histogram") {
      question.chartData = { ...result, ...pick(record, ["min", "max", "median", "q25", "q75", "mean", "sd", "n", "n_rows", "target", "unit"]) };
    } else if (question.chart === "trend_by_bins") {
      question.chartData = { ...result, ...pick(record, ["column", "overall_mean", "binned", "target", "unit"]), null_band: record.null_band.chart,
        groups: record.groups.map((group: any) => group.small_count ? pick(group, ["value", "n_rows"]) : pick(group, ["value", "n_rows", "mean", "interval"])) };
    } else if (question.chart === "correlation") {
      question.chartData = { ...result, ...pick(record, ["order", "level", "columns"]),
        pairs: record.pairs.map((pair: any) => pick(pair, ["a", "b", "measure", "value", "flag"])) };
    }
  }
  chartState.values = { byId: {}, bySlot: {} };
  return chartState;
}

test("with no Evidence read, the charts of steps 8 and 9 draw the read's chart_data as the reference", async (t) => {
  const evaluate = await chartPage(t);
  const preparation = withChartData("08-preprocessing");
  assert.deepEqual(differences(chartSlice(await section(evaluate, preparation, "prep.changed"), "distribution_before_after"),
    chartSlice(fixture("08-preprocessing").current, "distribution_before_after")), [G38_AXIS_DIFFERENCE]);
  const current = fixture("09-train_eda").current;
  const exploration = withChartData("09-train_eda");
  for (const [id, kind] of [["explore.target", "histogram"], ["explore.features", "trend_by_bins"], ["explore.redundant", "correlation"]]) {
    assert.deepEqual(differences(chartSlice(await section(evaluate, exploration, id), kind), chartSlice(current, kind)), [], id);
  }
});

test("a number drawn from a read's chart_data cites its path in the exploration record's values", async (t) => {
  const evaluate = await chartPage(t);
  const paths = async (chartState: any, id: string) => evaluate(`(() => {
    const chartState = ${JSON.stringify(chartState)};
    const question = chartState.card.questions.find((q) => q.id === ${JSON.stringify(id)});
    const host = document.createElement("div");
    host.append(...ChartHarness.section(chartState, question));
    return [...host.querySelectorAll("data[data-path]")].map((node) => node.getAttribute("data-path"));
  })()`);
  const trend = await paths(withChartData("09-train_eda"), "explore.features");
  assert.deepEqual(trend, [0, 1, 2, 3, 4].map((i) => `values.groups.${i}.mean`));
  const preparation = state("08-preprocessing");
  const question = preparation.card.questions.find((q: { id: string }) => q.id === "prep.unchanged");
  question.chartData = { result_id: preparation.snapshot.qualityVerdicts.resultId, columns: preparation.snapshot.qualityVerdicts.columns };
  delete preparation.snapshot.qualityVerdicts;
  const verdicts = await paths(preparation, "prep.unchanged");
  assert.ok(verdicts.length > 0 && verdicts.every((path: string) => path.startsWith("values.")), verdicts.join());
});

test("step 9's three charts and their other-charts folds equal the reference's elements", async (t) => {
  const evaluate = await chartPage(t);
  const current = fixture("09-train_eda").current;
  const chartState = state("09-train_eda");
  const others = matching(current, (e) => e.tag === "details" && has(e.classes, "sc-f"), 1).filter(([, summary]) => summary.text.startsWith("Other charts"));
  assert.deepEqual(others.map(([, summary]) => summary.text), ["Other charts (1)", "Other charts (4)"]);

  const target = await section(evaluate, chartState, "explore.target");
  assert.deepEqual(differences(target, [...chartSlice(current, "histogram"), ...others[0]]), []);
  const features = await section(evaluate, chartState, "explore.features");
  assert.deepEqual(differences(features, [...chartSlice(current, "trend_by_bins"), ...others[1]]), []);
  assert.deepEqual(differences(await section(evaluate, chartState, "explore.redundant"), chartSlice(current, "correlation")), []);
});

test("the pause note of step 9 equals the reference and shows only at the exploration pause", async (t) => {
  const evaluate = await chartPage(t);
  const reference = matching(fixture("09-train_eda").current, (e) => e.tag === "p" && has(e.classes, "sc-pause"), 1);
  const pause = (kind: string) => evaluate(`(() => {
    const ctx = ChartHarness.context({ snapshot: {}, values: { byId: {}, bySlot: {} }, nextAction: { kind: ${JSON.stringify(kind)} } });
    const note = Hypotrail.parts.stepcard.pause(ctx);
    return note ? ChartHarness.render([note]) : null;
  })()`);
  assert.deepEqual(differences(await pause("read_exploration"), reference[0]), []);
  assert.equal(await pause("decision"), null);
});

test("an opened other-charts fold draws each other chart under its column, and a kind not ported says so", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("09-train_eda");
  const opened = await section(evaluate, chartState, "explore.features", ["sc-now-train_eda-explore.features-o"]);
  const others = opened.filter((e) => e.data.includes("data-other-chart"));
  assert.equal(others.length, 4);
  assert.deepEqual(opened.filter((e) => e.tag === "p" && has(e.classes, "sc-ct")).map((e) => e.text), ["cylinders", "displacement", "horsepower", "origin"]);
  assert.equal(opened.filter((e) => e.data.includes("data-trend")).length, 5);

  const unknown = await evaluate(`(() => {
    const ctx = ChartHarness.context({ snapshot: {}, values: { byId: {}, bySlot: {} }, nextAction: { kind: "decision" } });
    return ChartHarness.render(Hypotrail.components.stepChart(ctx, { chart: "no_such_kind", source: {} }, {}));
  })()`);
  assert.deepEqual(unknown.map((e: { text: string }) => e.text), ["Chart not available in this version."]);
});

test("step 7 once done draws the missing cells per column and every verdict, the twin's numbers", async (t) => {
  // No DOM fixture holds step 7's charts open: the reference keeps them in a closed review fold. The check reads the figures of
  // the twin's quality check that the independent count also finds (horsepower: 6 missing cells of 318, 1.9 %).
  const evaluate = await chartPage(t);
  const chartState = state("07-structural_eda-done");
  const missing = await section(evaluate, chartState, "quality.missing");
  assert.ok(missing.some((e) => e.data.includes("data-missing-bars")));
  assert.ok(missing.some((e) => e.tag === "text" && e.text === "1.9% (6)"));
  const verdicts = await section(evaluate, chartState, "quality.shape");
  const table = verdicts.find((e) => e.data.includes("data-verdicts-table"));
  assert.ok(table);
  assert.ok(verdicts.some((e) => e.tag === "span" && e.text === "over its limit"));
  assert.ok(verdicts.some((e) => e.tag === "data" && e.text === "1.05"));
});

test("the four ported EDA components draw their old elements under the webview's guarded helpers", async (t) => {
  // Their figure frame (values-table.js) and the lesson's reading are T31's: a stand-in returns the chart it receives.
  const evaluate = await chartPage(t);
  const drawn = await evaluate(`(() => {
    const HT = Hypotrail;
    HT.copy.core = HT.copy.core || {};
    const kept = HT.components.figure;
    HT.components.figure = (container, figure) => figure.chart;
    try {
      const histogram = HT.components.histogram(null, { bins: [{ low: 0, high: 1, count: 2, countText: "2", edgeText: "0" }, { low: 1, high: 2, count: 0, countText: "0", edgeText: "1" }], title: "t" });
      const boxplot = HT.components.boxplot(null, { min: 1, q25: 2, median: 3, q75: 4, max: 5, texts: { min: "1", max: "5" }, title: "t" });
      const corr = HT.components.corr(null, { order: ["a", "b"], cell: () => ({ value: -0.7, text: "-0.70" }), title: "t", columns: [], rows: [] });
      const intervals = HT.components.intervalRows(null, { rows: [{ label: "m", point: 1, low: 0.5, high: 1.5, pointText: "1.0", intervalText: "[0.5; 1.5]" }], zero: true, title: "t" });
      const of = (node) => ChartHarness.render([node]).map((e) => [e.tag, e.classes.join("."), e.text].filter(Boolean).join(" "));
      return { histogram: of(histogram), boxplot: of(boxplot), corr: of(corr), intervals: of(intervals),
        heights: [...histogram.querySelectorAll("i")].map((i) => i.style.getPropertyValue("--v")) };
    } finally { HT.components.figure = kept; }
  })()`);
  assert.deepEqual(drawn.heights, ["100.00", "0.00"]);
  assert.deepEqual(drawn.histogram.slice(0, 5), ["div ht-hist", "div ht-yax", "span 2", "span 1", "span 0"]);
  assert.deepEqual(drawn.boxplot.slice(0, 2), ["svg ht-chart.ht-boxplot", "line ht-stroke-muted"]);
  assert.ok(drawn.corr.includes("div ht-c.ht-neg.ht-strong"));
  assert.ok(drawn.intervals.includes("div ht-val.ht-value 1.0 [0.5; 1.5]"));
});

// The old component's markup for each chart of steps 7 to 9 and each "Other charts" entry, drawn from the twin's chart states
// (test/parity-golden.ts, charts-b): the oracle of geometry and attributes, which the DOM fixtures do not record.
const GOLDEN: Record<string, string> = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-b.golden.json"), "utf8")).charts;

test("each chart of steps 7 to 9 has the old component's markup, its other charts included", async (t) => {
  const evaluate = await chartPage(t);
  const actual: Record<string, string> = {};
  for (const name of ["07-structural_eda-done", "08-preprocessing", "09-train_eda"]) {
    Object.assign(actual, await evaluate(`(() => {
      const state = ${JSON.stringify(state(name))};
      ${CHARTS_B_CONTEXT}
      return Object.fromEntries(state.card.questions.filter((q) => q.status !== "pending").flatMap((q) => [
        [${JSON.stringify(name)} + "/" + q.id, Hypotrail.components.stepChart(ctx, q, state.card)],
        ...(q.otherCharts || []).map((o) => [${JSON.stringify(name)} + "/" + q.id + "/" + o.slot, Hypotrail.components.stepChart(ctx, q, state.card, o.chart, o.slot)]),
      ]).map(([key, nodes]) => {
        const node = document.createElement("div");
        node.append(...nodes);
        return [key, node.innerHTML];
      }));
    })()`));
  }
  assert.deepEqual(Object.keys(actual).sort(), Object.keys(GOLDEN).sort());
  for (const key of Object.keys(GOLDEN)) {
    const open = GOLDEN[key].indexOf(">") + 1;
    const expected = Object.hasOwn(G38_AXIS_MARKUP, key) ? `${GOLDEN[key].slice(0, open)}${G38_AXIS_MARKUP[key]}${GOLDEN[key].slice(open)}` : GOLDEN[key];
    assert.equal(actual[key], expected, key);
  }
});
