import { fields as object } from "./exploration-evidence";
import { modelEvidence } from "./model-evidence";

type Fields = Record<string, any>;

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function chartEvidence(read: Fields, snapshot: Fields): Fields {
  const values = object(read.values);
  const byId = object(values.byId);
  const slots = object(values.bySlot);
  const finalId = slots["final_test.evaluation"];
  const result = modelEvidence(read);
  const cards = snapshot.cards?.steps;
  const choosing = Array.isArray(cards) && cards.find((card) => card?.step === "model_choice");
  const choices = choosing && choosing.questions;
  const choice = Array.isArray(choices) && choices.find((question) => question?.id === "choice.best");
  const choiceMetric = choice?.chart_data?.measure;
  const linearId = slots["evaluate.regression:linear"];
  const selection = object(byId[linearId]).selection;
  const configured = Object.entries(object(selection?.configurations));
  if (linearId && choice?.result_id === linearId && ["mae", "rmse"].includes(choiceMetric) && configured.length
      && configured.every(([, rows]) => Array.isArray(rows) && rows.length > 1
        && rows.every((row) => Number.isSafeInteger(row?.n_rows) && row.n_rows >= 30 && !row.small_cell && finite(row[choiceMetric])))) {
    const definitions: Fields = {};
    const differences: Fields = {};
    for (const [name, raw] of configured) {
      const slot = `evaluate.regression:${name}`;
      const id = slots[slot];
      const candidate = byId[id]?.tabular?.models?.candidate;
      if (typeof id !== "string" || candidate?.configuration !== name || !finite(candidate[choiceMetric])) continue;
      result.values.bySlot[slot] = id;
      result.values.byId[id] = { tabular: { models: { candidate: { configuration: name, [choiceMetric]: candidate[choiceMetric] } } } };
      definitions[name] = (raw as Fields[]).map((fold) => ({ n_rows: fold.n_rows, [choiceMetric]: fold[choiceMetric] }));
      const difference = object(selection?.differences?.[name]);
      differences[name] = { against: difference.against, mean: difference.mean, low: difference.low, high: difference.high };
    }
    const { best, pick, bound, se_of_best } = object(selection.one_se);
    if (result.values.byId[linearId] && Object.keys(definitions).length === configured.length) {
      result.values.byId[linearId] = {
        ...object(result.values.byId[linearId]),
        selection: { configurations: definitions, differences, one_se: { best, pick, bound, se_of_best } },
      };
    }
  }

  const closing = Array.isArray(cards) && cards.find((card) => card?.step === "conclusion");
  const questions = closing && closing.questions;
  const question = Array.isArray(questions) && questions.find((item) => item?.id === "conclusion.beat");
  const chart = question && object(question.chart_data);
  const opening = object(snapshot.pills?.final_test);
  const final = chart && object(chart.final);
  const measure = chart && chart.measure;
  const tabular = object(object(byId[finalId]).tabular);
  const models = object(tabular.models);
  const points = final && [["control", final.reference], ["candidate", final.model]];
  const interval = final && typeof finalId === "string" && finalId === question.result_id && finalId === final.result_id
    && Number.isSafeInteger(opening.rows) && opening.rows >= 30 && ["opened", "changed"].includes(opening.state)
    && ["mae", "rmse"].includes(measure)
    && points.every(([role, point]: [string, unknown]) => finite(point) && object(models[role])[measure] === point);
  const intervals: Fields = {};
  if (interval) {
    for (const role of ["control", "candidate"]) {
      const model = object(models[role]);
      const bounds = object(object(model.intervals)[measure]);
      if (finite(bounds.low) && finite(bounds.high) && bounds.low <= bounds.high) {
        intervals[role] = { low: bounds.low, high: bounds.high };
      }
    }
  }
  return {
    ...result,
    ...(Object.keys(intervals).length ? { finalIntervals: { resultId: finalId, measure, ...intervals } } : {}),
  };
}
