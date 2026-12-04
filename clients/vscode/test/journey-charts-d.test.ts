// T33b: the charts of steps 12 to 14, drawn from synthetic chart states of the English twin and compared, element by
// element, with the DOM fixtures of the reference (spec 6.0, the DOM check).
//
// The final test's displays never read a final-test row. Step 13's state is sealed: its partition chart draws the counts by
// target bin of the pinned draw, as step 4 does. The state of step 14 carries no final-test record of the twin: the test adds
// hand-written ones that hold only the aggregates the reference shows (final errors 6.64 [5.76; 7.51] and 2.88 [2.38; 3.40];
// the reduction 56.6 % [43.6; 70.3] against a minimum of 10 %; the final bound 5.97). The observed-against-predicted plot of the
// final rows gets eighty made-up points on the axis the reference shows (0 to 50, ticks 0, 20 and 40): the fixture fixes their
// number, not their places.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { CHARTS_B_CONTEXT, CHARTS_C_VARIANTS, CHARTS_D_STATES } from "./parity-golden";
import { chartPage, chartSlice, differences, fixture, matching, section, state, type ChartState, type Projected } from "./journey-charts";

const othersOf = (elements: Projected[]) =>
  matching(elements, (e) => e.tag === "details" && e.classes.includes("sc-f"), 1).filter(([, summary]) => summary.text.startsWith("Other charts"));

function conclusion(): ChartState {
  const chartState = state("14-conclusion");
  const points = Array.from({ length: 80 }, (_, i) => ({ prediction: 10 + (i % 40) * 0.8, observed: 10 + (i % 40) * 0.8 + ((i % 7) - 3) }));
  chartState.values.byId["made-up-final-evaluation"] = {
    models: { "fit.baseline": { mae: 6.64 }, "fit.linear": { mae: 2.88 } },
    intervals: { "fit.baseline": { mae: { low: 5.76, high: 7.51 } }, "fit.linear": { mae: { low: 2.38, high: 3.40 } } },
    criterion: { gain: 0.566, low: 0.436, high: 0.703, minimum: 0.1, status: "met" },
  };
  chartState.values.byId["made-up-final-diagnostics"] = {
    unit: "mpg", models: { "fit.linear": { scatter: { points, axis: { min: 0, max: 50 }, n_shown: 80, n_rows: 80 } } },
  };
  chartState.values.bySlot["final_test.evaluation"] = "made-up-final-evaluation";
  chartState.values.bySlot["diag.final_test"] = "made-up-final-diagnostics";
  for (const question of chartState.card.questions) question.resultId = null;
  chartState.snapshot.criterionConfigurations = { finalTest: { bound: { value: 5.97 } } };
  return chartState;
}

test("step 12's two charts, the paired intervals' fold and the budget line equal the reference's elements", async (t) => {
  const evaluate = await chartPage(t);
  const current = fixture("12-model_choice").current;
  const chartState = state("12-model_choice");
  assert.deepEqual(differences(await section(evaluate, chartState, "choice.best"), [...chartSlice(current, "per_fold_dots"), ...othersOf(current)[0]]), []);
  assert.deepEqual(differences(await section(evaluate, chartState, "choice.simplest"), chartSlice(current, "one_se_rule")), []);
  const budget = matching(current, (e) => e.tag === "div" && e.classes.includes("sc-budget"), 6)[0];
  const drawn = await evaluate(`(() => {
    const chartState = ${JSON.stringify(chartState)};
    return ChartHarness.render([Hypotrail.parts.stepcard.budget(ChartHarness.context(chartState), chartState.card)]);
  })()`);
  assert.deepEqual(differences(drawn, budget), []);
});

test("step 12's paired intervals, opened, draw each variant's paired difference with the linear model", async (t) => {
  const evaluate = await chartPage(t);
  const opened = await section(evaluate, state("12-model_choice"), "choice.best", ["sc-now-model_choice-choice.best-o"]);
  const paired = opened.filter((e) => e.data.includes("data-paired"));
  assert.equal(paired.length, 1);
  const chart = opened.slice(opened.findIndex((e) => e.data.includes("data-paired")));
  const values = chart.filter((e) => e.tag === "text" && /^-?\d+\.\d\d$/.test(e.text)).map((e) => e.text);
  // The audit of 2026-11-30, recomputed from the development rows, finds the paired fold differences −0.01 (ridge) and −0.29
  // (EBM) against the linear model. No fixture shows this fold open.
  assert.ok(values.includes("-0.01") && values.includes("-0.29"), values.join(" "));
});

// The twin's registered selection as a journey/1 read's chart data carries it (step_cards._selection_chart), the variants
// named by the read's ledger instead of the old page's Decision, and no Evidence read yet (D-661).
function chartDataOnly(): ChartState {
  const chartState = state("12-model_choice");
  const [id] = Object.keys(chartState.values.byId);
  const selection = chartState.values.byId[id].model_selection;
  const chartData = { measure: "mae", result_id: id, one_se: { best: selection.one_se.best, pick: selection.one_se.pick, bound: selection.one_se.bound },
    configurations: selection.configurations.map((row: any) => ({ slot: row.slot, mean: row.mean, per_fold: row.per_fold,
      difference: row.difference && { against: row.difference.against, mean: row.difference.mean, low: row.difference.low, high: row.difference.high } })) };
  for (const question of chartState.card.questions) question.chartData = chartData;
  chartState.values = null;
  delete chartState.snapshot.decisions.model_variant;
  chartState.snapshot.ledger.variants.items = [{ configuration: "ridge_nested_cv", kind: "tuned", slot: "fit.variant" },
    { configuration: "ebm", family: "ebm", kind: "family", slot: "fit.variant:2" }];
  return chartState;
}

test("step 12's charts draw their chart data until the Evidence is read, the variants named from the read's ledger", async (t) => {
  const evaluate = await chartPage(t);
  const current = fixture("12-model_choice").current;
  const chartState = chartDataOnly();
  assert.deepEqual(differences(await section(evaluate, chartState, "choice.best"), [...chartSlice(current, "per_fold_dots"), ...othersOf(current)[0]]), []);
  assert.deepEqual(differences(await section(evaluate, chartState, "choice.simplest"), chartSlice(current, "one_se_rule")), []);
  const opened = await section(evaluate, chartState, "choice.best", ["sc-now-model_choice-choice.best-o"]);
  const paired = opened.slice(opened.findIndex((e) => e.data.includes("data-paired")));
  assert.deepEqual(paired.filter((e) => e.tag === "text" && /^-?\d+\.\d\d$/.test(e.text)).map((e) => e.text), ["-0.01", "-0.29"]);
  assert.deepEqual(paired.filter((e) => e.tag === "text" && e.text.includes(" − ")).map((e) => e.text),
    ["The ridge variant − The linear model", "The EBM variant − The linear model"]);
  // Chart data that names another Comparison than the question's is not drawn.
  for (const question of chartState.card.questions) question.chartData = { ...question.chartData, result_id: "another-comparison" };
  assert.deepEqual((await section(evaluate, chartState, "choice.simplest")).slice(1).map((e) => e.text), ["Reading the registered values..."]);
});

test("step 13's partition strata equal the reference's elements", async (t) => {
  const evaluate = await chartPage(t);
  assert.deepEqual(differences(await section(evaluate, state("13-final_test"), "final.what"), chartSlice(fixture("13-final_test").current, "partition_strata")), []);
});

test("step 14's three final-test charts equal the reference's elements", async (t) => {
  const evaluate = await chartPage(t);
  const current = fixture("14-conclusion").current;
  const chartState = conclusion();
  assert.deepEqual(differences(await section(evaluate, chartState, "conclusion.beat"), chartSlice(current, "dev_vs_final")), []);
  assert.deepEqual(differences(await section(evaluate, chartState, "conclusion.criterion"), chartSlice(current, "criterion_gauge")), []);
  assert.deepEqual(differences(await section(evaluate, chartState, "conclusion.where"), chartSlice(current, "observed_predicted")), []);
});

test("without a final-test result to read, each final chart says it is reading the registered values", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("14-conclusion");
  for (const id of ["conclusion.beat", "conclusion.criterion", "conclusion.where"]) {
    const drawn = await section(evaluate, { ...chartState, card: { ...chartState.card, questions: chartState.card.questions.map((q: object) => ({ ...q, resultId: null })) } }, id);
    assert.deepEqual(drawn.slice(1).map((e) => e.text), ["Reading the registered values..."], id);
  }
});

test("Model choice draws the registered selection for the chart's metric and Comparison", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = state("12-model_choice");
  const id = "development-linear";
  const variant = "development-ebm";
  const folds = (first: number, next: number) => [{ rmse: first, n_rows: 40 }, { rmse: next, n_rows: 40 }];
  chartState.values = { bySlot: { "evaluate.regression:linear": id, "evaluate.regression:ebm": variant }, byId: {
    [id]: { tabular: { models: { candidate: { configuration: "linear", rmse: 4 } } }, selection: {
      configurations: { linear: folds(3, 5), ebm: folds(4, 6) },
      differences: { ebm: { against: "linear", mean: 1, low: 0.8, high: 1.2 } },
      one_se: { best: "linear", pick: "linear", bound: 4.3 },
    } },
    [variant]: { tabular: { models: { candidate: { configuration: "ebm", rmse: 5 } } } },
  } };
  chartState.snapshot.ledger.variants.items = [{ configuration: "ebm", family: "ebm", kind: "family", slot: "fit.variant" }];
  for (const question of chartState.card.questions) {
    question.resultId = id;
    question.chartData = { measure: "rmse", result_id: id, configurations: [], one_se: null };
  }
  assert.ok((await section(evaluate, chartState, "choice.best")).some((item) => item.data.includes("data-per-fold")));
  assert.ok((await section(evaluate, chartState, "choice.simplest")).some((item) => item.text === "The EBM variant"));
});

test("the Conclusion uses its cited Comparison points and retains them without intervals", async (t) => {
  const evaluate = await chartPage(t);
  const chartState = conclusion();
  const question = chartState.card.questions.find((row: any) => row.id === "conclusion.beat");
  question.resultId = "recorded-final";
  question.chartData = { measure: "rmse", slot: "fit.linear", final_bound: 6,
    development: { result_id: "recorded-dev", model: 4, reference: 6.5 },
    final: { result_id: "recorded-final", model: 4.5, reference: 7 },
  };
  chartState.values.byId["made-up-final-evaluation"].models["fit.linear"].mae = 1234;
  const drawn = await section(evaluate, chartState, "conclusion.beat");
  assert.ok(drawn.some((item) => item.text === "The linear model"));
  assert.ok(drawn.some((item) => item.data.includes("data-dev-final")));
  assert.ok(drawn.every((item) => !item.text.includes("1,234")));
});

// The old component's markup for each chart of steps 12 to 14 and its "Other charts" entry, drawn from the twin's chart states
// (test/parity-golden.ts, charts-d): the oracle of geometry and attributes, which the DOM fixtures do not record.
const GOLDEN: Record<string, string> = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-charts-d.golden.json"), "utf8")).charts;

test("each chart of steps 12 to 14 has the old component's markup, its other charts included", async (t) => {
  const evaluate = await chartPage(t);
  const actual: Record<string, string> = {};
  for (const name of CHARTS_D_STATES) {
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
