// T33a: the charts of steps 10 and 11, drawn from synthetic chart states of the English twin and compared, element by
// element, with the DOM fixtures of the reference (spec 6.0, the DOM check), and the variant budget line.
//
// The reference never shows step 10 as Now (the engine runs past it): its two charts are checked on the twin's
// registered values, against the figures the independent count of 2026-11-30 also finds.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { chartPage, chartSlice, differences, fixture, matching, section, state, type Projected } from "./journey-charts";
import { CHARTS_B_CONTEXT, CHARTS_C_STATES, CHARTS_C_VARIANTS } from "./parity-golden";
import { modelEvidence } from "../src/journey/model-evidence";

const texts = (elements: Projected[], tag = "text") => elements.filter((e) => e.tag === tag).map((e) => e.text);

for (const screen of ["10-models", "11-model_variant"]) {
  test(`step 11's charts on screen ${screen} equal the reference's elements`, async (t) => {
    const evaluate = await chartPage(t);
    const current = fixture(screen).current;
    const chartState = state("11-model_variant");
    const others = matching(current, (e) => e.tag === "details" && e.classes.includes("sc-f"), 1).filter(([, summary]) => summary.text.startsWith("Other charts"));
    assert.deepEqual(differences(await section(evaluate, chartState, "variants.shape"), [...chartSlice(current, "residual_by_feature"), ...others[0]]), []);
    const pending = matching(current, (e) => e.tag === "p" && e.classes.includes("sc-pending"));
    assert.deepEqual(differences(await section(evaluate, chartState, "variants.period"), pending[0]), []);
  });
}

test("the variant budget line equals the reference at steps 11 and 12 and shows only there", async (t) => {
  const evaluate = await chartPage(t);
  const budgetOf = (screen: string, part: "current" | "review") =>
    matching(fixture(screen)[part], (e) => e.tag === "div" && e.classes.includes("sc-budget"), 6)[0];
  const budget = (name: string, step: string) => evaluate(`(() => {
    const chartState = ${JSON.stringify(state(name))};
    const node = Hypotrail.parts.stepcard.budget(ChartHarness.context(chartState), { step: ${JSON.stringify(step)} });
    return node ? ChartHarness.render([node]) : null;
  })()`);
  assert.deepEqual(differences(await budget("11-model_variant", "model_variant"), budgetOf("11-model_variant", "current")), []);
  // The review of screen 11 is the state of step 12: two of the three variants used.
  const used = budgetOf("11-model_variant", "review");
  assert.deepEqual(used.filter((e) => e.tag === "i").map((e) => e.classes), [["sc-u"], ["sc-u"], []]);
  assert.deepEqual(differences(await budget("11-model_variant-done", "model_choice"), used), []);
  assert.equal(await budget("11-model_variant", "models"), null);
});

test("step 10's model dots draw the engine's per-fold errors and their means", async (t) => {
  // Follow the engine, as the old renderer did: the reference's hand-drawn dots are illustrative (audit R2).
  const evaluate = await chartPage(t);
  const drawn = await section(evaluate, state("10-models"), "models.beat");
  const svg = drawn.find((e) => e.data.includes("data-model-dots"));
  assert.ok(svg);
  // The marked mean is the mean of the five folds (7.17 and 3.70), as the engine registers it, not the out-of-fold error of all
  // rows (7.16 and 3.69): the audit finds both.
  assert.deepEqual(texts(drawn).filter((x) => /^\d+\.\d\d$/.test(x)), ["7.17", "3.70"]);
  assert.deepEqual(texts(drawn).filter((x) => /^[A-Z]/.test(x)), ["The reference (predict the mean)", "The linear model"]);
  assert.equal(drawn.filter((e) => e.tag === "circle").length, 5 + 1 + 5 + 1 + 2);
  // Each fold dot sits at its engine value on the shared axis (12 + (v - lo) / (hi - lo) * 276, lo and hi the whole units
  // around the folds): read back, the dots give the per-fold errors the independent count finds.
  const folds = await evaluate(`(() => {
    const chartState = ${JSON.stringify(state("10-models"))};
    const question = chartState.card.questions.find((q) => q.id === "models.beat");
    const [svg] = Hypotrail.components.stepChart(ChartHarness.context(chartState), question, chartState.card);
    const xs = [...svg.querySelectorAll('circle[data-mark="fold"]')].map((c) => Number(c.getAttribute("cx")));
    return xs;
  })()`);
  const all = [6.69, 7.29, 5.30, 5.78, 10.79, 3.11, 3.79, 2.40, 2.94, 6.26];
  const [lo, hi] = [Math.floor(Math.min(...all)), Math.ceil(Math.max(...all))];
  assert.deepEqual(folds.map((x: number) => (lo + ((x - 12) * (hi - lo)) / 276).toFixed(2)), all.map((v) => v.toFixed(2)));
  const others = drawn.filter((e) => e.tag === "summary").map((e) => e.text);
  assert.deepEqual(others, ["Other charts (1)"]);
});

test("step 10's observed-against-predicted plot is square, on the development rows, with the diagonal", async (t) => {
  const evaluate = await chartPage(t);
  const drawn = await section(evaluate, state("10-models"), "models.where");
  const svg = drawn.find((e) => e.data.includes("data-observed-predicted"));
  assert.ok(svg);
  const domains = await evaluate(`(() => {
    const chartState = ${JSON.stringify(state("10-models"))};
    const question = chartState.card.questions.find((q) => q.id === "models.where");
    const [plot] = Hypotrail.components.stepChart(ChartHarness.context(chartState), question, chartState.card);
    return ["data-observed-predicted", "data-x-domain", "data-y-domain"].map((name) => plot.getAttribute(name)).concat(question.source.slot);
  })()`);
  assert.equal(domains[0], "fit.linear");
  assert.equal(domains[1], domains[2]);
  assert.equal(domains[3], "diag.regression");
  assert.ok(texts(drawn).includes("perfect prediction"));
  assert.ok(texts(drawn).includes("observed (mpg) ↑"));
  assert.ok(texts(drawn).includes("predicted (mpg) →"));
  assert.equal(drawn.filter((e) => e.tag === "circle").length, 150);
  assert.deepEqual(texts(drawn, "p"), ["150 of 318 rows shown."]);
});

test("step 11's bias by period, once computed, says what the old panel said on the twin's values", async (t) => {
  // The old renderer reads `models["fit.linear"].by_period` of the result it names; the engine registered the periods under
  // `residuals_by` of evaluate.regression instead, so the old panel drew its one-line "not available" here. The port keeps it.
  const evaluate = await chartPage(t);
  const drawn = await section(evaluate, state("11-model_variant-done"), "variants.period");
  assert.deepEqual(drawn.map((e) => [e.tag, e.classes, e.text]), [
    ["div", ["sc-chart"], ""], ["p", ["sc-unavailable"], "Chart not available in this version."]]);
  // Given periods in its own chart data, it draws each mean residual with its sign.
  const periods = { ...state("11-model_variant-done") };
  const question = periods.card.questions.find((q: { id: string }) => q.id === "variants.period");
  question.chartData = { unit: "mpg", groups: [{ label: "70–72", mean_residual: -2.4589994672661475 }, { label: "81–82", mean_residual: 5.27 }] };
  const bars = await section(evaluate, periods, "variants.period");
  assert.ok(bars.some((e) => e.data.includes("data-bias-period")));
  assert.deepEqual(texts(bars).filter((x) => /^[+-]\d/.test(x)), ["-2.46", "+5.27"]);
  assert.ok(texts(bars).includes("← over-predicted · mean bias (mpg) · under-predicted →"));
});

test("nested_cv, which the old dispatcher (stepcharts.js CHARTS at 4ef4925) has no entry for, says the chart is not available", async (t) => {
  const evaluate = await chartPage(t);
  const drawn = await evaluate(`(() => {
    const ctx = ChartHarness.context({ snapshot: {}, values: { byId: {}, bySlot: {} }, nextAction: { kind: "decision" } });
    return ChartHarness.render(Hypotrail.components.stepChart(ctx, { chart: "nested_cv", source: {} }, {}));
  })()`);
  assert.deepEqual(drawn.map((e: Projected) => [e.tag, e.classes, e.text]), [["p", ["sc-unavailable"], "Chart not available in this version."]]);
});

test("the ported dots and curve components draw their old elements under the webview's guarded helpers", async (t) => {
  // Their figure frame and fluid width (values-table.js) are T31's: stand-ins return the chart and draw at one width.
  const evaluate = await chartPage(t);
  const drawn = await evaluate(`(() => {
    const HT = Hypotrail;
    const kept = { figure: HT.components.figure, fluid: HT.components.fluid };
    HT.components.figure = (container, figure) => HT.el("figure", {}, [figure.chart]);
    HT.components.fluid = (draw, width) => { const host = HT.el("div", {}, [draw(width)]); return host; };
    try {
      const dots = HT.components.dotScale(null, { title: "t", rows: [{ label: "m", point: 3.69, low: 3.37, high: 4.03, dots: [3.11, 6.26], pointText: "3.69", intervalText: "[3.37; 4.03]" }] });
      const curve = HT.components.curve(null, { title: "t", points: [{ x: 0, y: 0, label: "a" }, { x: 1, y: 1, label: "b" }], columns: [], rows: [] });
      const of = (node) => ChartHarness.render([node]).map((e) => [e.tag, e.classes.join("."), e.text].filter(Boolean).join(" "));
      return { dots: of(dots), curve: of(curve) };
    } finally { Object.assign(HT.components, kept); }
  })()`);
  assert.ok(drawn.dots.some((x: string) => x.startsWith("div ht-row")));
  assert.ok(drawn.dots.includes("div ht-lab m"));
  assert.ok(drawn.curve.some((x: string) => x.startsWith("svg")));
});

// A journey/1 read carries no `task`: the panel knows it from `init` (`ctx.task`), and the charts name the reference by it.
test("step 10's model dots name the reference by the panel's task when the read carries none", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("10-models");
  delete chartState.snapshot.task;
  const names = await evaluate(`(() => {
    const chartState = ${JSON.stringify(chartState)};
    const question = chartState.card.questions.find((q) => q.id === "models.beat");
    const ctx = { ...ChartHarness.context(chartState), task: "regression" };
    const [svg] = Hypotrail.components.stepChart(ctx, question, chartState.card);
    return [...svg.querySelectorAll("text")].map((node) => node.textContent).filter((text) => /^[A-Z]/.test(text));
  })()`);
  assert.deepEqual(names, ["The reference (predict the mean)", "The linear model"]);
});

test("model dots use the fold points and measure on the current Journey card", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("10-models");
  const question = chartState.card.questions.find((q: any) => q.id === "models.beat");
  question.chartData = { measure: "rmse", folds: [{ linear: 1, reference: 2 }, { linear: 2, reference: 3 }] };
  const means = await evaluate(`(() => {
    const state = ${JSON.stringify(chartState)};
    const question = state.card.questions.find((q) => q.id === "models.beat");
    const [plot] = Hypotrail.components.stepChart(ChartHarness.context(state), question, state.card);
    return [...plot.querySelectorAll('circle[data-mark="mean"]')].map((mark) => mark.nextElementSibling.textContent);
  })()`);
  assert.deepEqual(means, ["2.50", "1.50"]);
});

test("each residual fold uses its own feature from the grouped Evidence", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("11-model_variant");
  const question = chartState.card.questions.find((q: any) => q.id === "variants.shape");
  const id = "development-linear";
  const group = (mean: number) => [{ mean_residual: mean, n: 30 }, { mean_residual: mean * 2, n: 40 }];
  chartState.values = {
    byId: { [id]: { diagnostics: { unit: "mpg", by_feature: [
      { column: "weight", groups: group(0.5) }, { column: "horsepower", groups: group(1) },
    ] } } },
    bySlot: { "diag.regression": id },
  };
  question.resultId = id;
  question.chartData = { column: "weight" };
  question.otherCharts = [{ chart: "residual_by_feature", resultId: id, slot: "diag.regression#horsepower" }];
  const drawn = await section(evaluate, chartState, "variants.shape", ["sc-now-model_variant-variants.shape-o"]);
  assert.equal(drawn.filter((item) => item.data.includes("data-residual-feature")).length, 2);
  assert.ok(texts(drawn, "p").includes("horsepower"));
  assert.ok(texts(drawn).includes("weight"));
  assert.ok(texts(drawn).includes("horsepower"));
});

test("step 11's residual chart draws its own chart data until the Evidence is read", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("11-model_variant");
  chartState.values = null;
  const question = chartState.card.questions.find((q: any) => q.id === "variants.shape");
  question.chartData = { column: "weight", unit: "mpg", result_id: question.resultId, groups: [
    { value: "a", n: 4, small_cell: true }, { value: "b", n: 60, mean_residual: -1.5 }, { value: "c", n: 60, mean_residual: 2 },
  ] };
  const drawn = await section(evaluate, chartState, "variants.shape");
  const svg = drawn.find((e) => e.data.includes("data-residual-feature"));
  assert.ok(svg, JSON.stringify(drawn.map((e) => e.text)));
  // The small group keeps its count only: two points, numbered 1 and 2, and the y axis names the unit.
  assert.equal(drawn.filter((e) => e.tag === "circle").length, 2);
  assert.ok(texts(drawn).includes("observed − predicted (mpg)"));
  assert.ok(texts(drawn).includes("weight"));
});

// The old component's markup for each chart of steps 10 and 11 and each "Other charts" entry, drawn from the twin's chart
// states (test/parity-golden.ts, charts-c): the oracle of geometry and attributes, which the DOM fixtures do not record.
const GOLDEN: Record<string, string> = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-c.golden.json"), "utf8")).charts;

test("each chart of steps 10 and 11 has the old component's markup, its other charts included", async (t) => {
  const evaluate = await chartPage(t);
  const actual: Record<string, string> = {};
  for (const name of CHARTS_C_STATES) {
    Object.assign(actual, await evaluate(`(() => {
      const state = ${JSON.stringify(state(name))};
      ${CHARTS_B_CONTEXT}
      ${CHARTS_C_VARIANTS}
      return Object.fromEntries(state.card.questions.filter((q) => q.status !== "pending").flatMap((q) => [
        [${JSON.stringify(name)} + "/" + q.id, Hypotrail.components.stepChart(ctx, q, state.card)],
        ...(q.otherCharts || []).map((o) => [${JSON.stringify(name)} + "/" + q.id + "/" + o.slot, Hypotrail.components.stepChart(ctx, { ...q, chart: o.chart, resultId: o.resultId, source: { ...q.source, slot: o.slot } }, state.card, o.chart, o.slot)]),
      ]).map(([key, nodes]) => {
        const node = document.createElement("div");
        node.append(...nodes);
        return [key, node.innerHTML];
      }));
    })()`));
  }
  assert.deepEqual(Object.keys(actual).sort(), Object.keys(GOLDEN).sort());
  for (const key of Object.keys(GOLDEN)) assert.equal(actual[key], GOLDEN[key], key);
});

test("the bias by period stays not available on the live panel's Evidence of the engine's periods", async (t) => {
  // The live panel's Evidence carries the engine's periods under `diagnostics.residuals_by` of diag.regression's record, the
  // linear model's, which is also variants.period's result. The old renderer reads only `models["fit.linear"].by_period`.
  const evaluate = await chartPage(t);
  const chartState = state("11-model_variant-done");
  const question = chartState.card.questions.find((q: any) => q.id === "variants.period");
  const id = question.resultId;
  const band = (value: string, mean: number) => ({ value, n_rows: 80, small_count: false, models: { linear: { mean_residual: mean } } });
  chartState.values = modelEvidence({ values: { bySlot: { "diag.regression": id }, byId: { [id]: { diagnostics: { unit: "mpg", by_feature: [],
    residuals_by: [{ column: "model_year", groups: [band("70-72", -2.46), band("81-82", 5.27)] }] } } } } }).values;
  question.chartData = null;
  assert.equal(chartState.values.bySlot["diag.regression"], id);
  const drawn = await section(evaluate, chartState, "variants.period");
  assert.deepEqual(drawn.map((e) => [e.tag, e.classes, e.text]), [
    ["div", ["sc-chart"], ""], ["p", ["sc-unavailable"], "Chart not available in this version."]]);
});

test("the residual chart draws no group under the small-cell bound of the engine's diagnostics", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("11-model_variant");
  const question = chartState.card.questions.find((q: any) => q.id === "variants.shape");
  const id = "development-linear";
  chartState.values = { byId: { [id]: { diagnostics: { unit: "mpg", by_feature: [{ column: "weight", groups: [
    { value: "a", n: 12, mean_residual: 9 }, { value: "b", n: 40, mean_residual: -8, small_cell: true },
    { value: "c", n: 60, mean_residual: -1 }, { value: "d", n: 60, mean_residual: 1 }, { value: "e", n: 30, mean_residual: 2 },
  ] }] } } }, bySlot: { "diag.regression": id } };
  question.resultId = id;
  question.chartData = { column: "weight" };
  const drawn = await section(evaluate, chartState, "variants.shape");
  assert.ok(drawn.some((e) => e.data.includes("data-residual-feature")));
  assert.equal(drawn.filter((e) => e.tag === "circle").length, 3);
  assert.deepEqual(texts(drawn).filter((x) => /^\d$/.test(x)), ["1", "2", "3"]);
});

test("the live panel's Evidence keeps a small group's value and count only, as the engine's chart data does", () => {
  const read = { values: { bySlot: { "diag.regression": "linear" }, byId: { linear: { diagnostics: { unit: "mpg",
    by_feature: [{ column: "weight", binned: true, groups: [{ value: "a", n: 6, mean_residual: 9, mae: 9, small_cell: true },
      { value: "b", n: 60, mean_residual: 1, mae: 2, small_cell: false }] }],
    residuals_by: [{ column: "model_year", groups: [{ value: "70", n_rows: 5, small_count: true, models: { linear: { mean_residual: 4 } } }] }],
  } } } } };
  const diagnostics = (modelEvidence(read).values.byId as any).linear.diagnostics;
  assert.deepEqual(diagnostics.by_feature[0].groups, [{ value: "a", n: 6, small_cell: true }, { value: "b", n: 60, mean_residual: 1 }]);
  assert.deepEqual(diagnostics.residuals_by[0].groups, [{ value: "70", n_rows: 5, small_count: true }]);
});

test("the residual chart falls back as the old one did: to horsepower for a column it lacks, and draws a single group", async (t) => {
  // stepcharts.js residualByFeature at 4ef4925: the named column, else horsepower, else a binned column, else the first; no
  // lower bound on the groups drawn.
  const evaluate = await chartPage(t);
  const chartState = state("11-model_variant");
  const question = chartState.card.questions.find((q: any) => q.id === "variants.shape");
  const id = "development-linear";
  chartState.values = { byId: { [id]: { diagnostics: { unit: "mpg", by_feature: [
    { column: "weight", groups: [{ value: "a", n: 60, mean_residual: 1 }, { value: "b", n: 60, mean_residual: 2 }] },
    { column: "horsepower", groups: [{ value: "a", n: 60, mean_residual: 1 }, { value: "b", n: 6, mean_residual: 2, small_cell: true }] },
  ] } } }, bySlot: { "diag.regression": id } };
  question.resultId = id;
  question.chartData = { column: "acceleration" };
  const drawn = await section(evaluate, chartState, "variants.shape");
  assert.ok(texts(drawn).includes("horsepower"), JSON.stringify(drawn.map((e) => e.text)));
  assert.equal(drawn.filter((e) => e.tag === "circle").length, 1);
});
