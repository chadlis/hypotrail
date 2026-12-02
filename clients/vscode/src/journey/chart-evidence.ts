type Fields = Record<string, any>;

function object(value: unknown): Fields {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Fields : {};
}

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function chartEvidence(read: Fields, snapshot: Fields): Fields {
  const values = object(read.values);
  const byId = object(values.byId);
  const bySlot = { ...object(values.bySlot) };
  const finalId = bySlot["final_test.evaluation"];
  delete bySlot["final_test.evaluation"];
  const results: Fields = {};
  for (const [identifier, raw] of Object.entries(byId)) {
    if (identifier === finalId) continue;
    const { selection, ...record } = object(raw);
    const folds = Object.values(object(selection?.configurations));
    results[identifier] = folds.length && folds.every((group) => Array.isArray(group) && group.length > 1
        && group.every((fold) => Number.isSafeInteger(fold?.n_rows) && fold.n_rows >= 30 && !fold.small_cell))
      ? { ...record, selection } : record;
  }

  const cards = snapshot.cards?.steps;
  const closing = Array.isArray(cards) && cards.find((card) => card?.step === "conclusion");
  const questions = closing && closing.questions;
  const question = Array.isArray(questions) && questions.find((item) => item?.id === "conclusion.beat");
  const chart = question && object(question.chart_data);
  const opening = object(snapshot.pills?.final_test);
  const final = chart && object(chart.final);
  const measure = chart && chart.measure;
  const tabular = object(object(byId[finalId]).tabular);
  const interval = final && typeof finalId === "string" && finalId === question.result_id && finalId === final.result_id
    && Number.isSafeInteger(opening.rows) && opening.rows >= 30 && ["opened", "changed"].includes(opening.state)
    && ["mae", "rmse"].includes(measure);
  const intervals: Fields = {};
  if (interval) {
    for (const [role, point] of [["control", final.reference], ["candidate", final.model]]) {
      const model = object(object(tabular.models)[role]);
      const bounds = object(object(model.intervals)[measure]);
      if (finite(point) && model[measure] === point && finite(bounds.low) && finite(bounds.high) && bounds.low <= bounds.high) {
        intervals[role] = { low: bounds.low, high: bounds.high };
      }
    }
  }
  return {
    ...read,
    values: { byId: results, bySlot },
    ...(Object.keys(intervals).length ? { finalIntervals: { resultId: finalId, measure, ...intervals } } : {}),
  };
}
