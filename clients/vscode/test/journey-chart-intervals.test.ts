import { test } from "node:test";
import assert from "node:assert/strict";
import { chartEvidence } from "../src/journey/chart-evidence";

test("the panel only receives intervals of the exact disclosed final Comparison and metric", () => {
  const id = "final-comparison";
  const record = { tabular: { models: {
    control: { rmse: 6, intervals: { rmse: { low: 5, high: 7 }, mae: { low: 0, high: 50 } } },
    candidate: { rmse: 4, intervals: { rmse: { low: 3, high: 5 } } },
  } }, omitted: "never-forward-this-field" };
  const read = { values: { byId: { [id]: record }, bySlot: { "final_test.evaluation": id } } };
  const points = { result_id: id, model: 4, reference: 6 };
  const question = { id: "conclusion.beat", result_id: id, chart_data: { measure: "rmse", final: points } };
  const snapshot = { pills: { final_test: { state: "opened", rows: 40 } },
    cards: { steps: [{ step: "conclusion", questions: [question] }] } };
  assert.deepEqual(chartEvidence(read, snapshot), { values: { byId: {}, bySlot: {} },
    finalIntervals: { resultId: id, measure: "rmse", control: { low: 5, high: 7 }, candidate: { low: 3, high: 5 } } });

  snapshot.pills.final_test.rows = 29;
  assert.deepEqual(chartEvidence(read, snapshot), { values: { byId: {}, bySlot: {} } });
  snapshot.pills.final_test.rows = 40;
  question.result_id = "other-comparison";
  assert.deepEqual(chartEvidence(read, snapshot), { values: { byId: {}, bySlot: {} } });
  question.result_id = id;
  points.model = 4.1;
  assert.deepEqual(chartEvidence(read, snapshot).finalIntervals, { resultId: id, measure: "rmse", control: { low: 5, high: 7 } });
});
