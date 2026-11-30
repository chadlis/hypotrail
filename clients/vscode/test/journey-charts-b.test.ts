// T32: the charts of steps 7 to 9, drawn from synthetic chart states of the English twin and compared, element by element,
// with the DOM fixtures of the reference (spec 6.0, the DOM check): the computing state of step 7, the two charts of step 8,
// the three charts of step 9 with their "Other charts (n)" folds, and the pause note of step 9.
import { test } from "node:test";
import assert from "node:assert/strict";
import { type Projected, chartPage, chartSlice, differences, fixture, matching, section, state } from "./journey-charts";

const has = (classes: string[], name: string) => classes.includes(name);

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
  assert.deepEqual(differences(await section(evaluate, chartState, "prep.changed"), chartSlice(current, "distribution_before_after")), []);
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
