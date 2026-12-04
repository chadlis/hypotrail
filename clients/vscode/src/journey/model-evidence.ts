import { explorationEvidence, fields } from "./exploration-evidence";

function groups(items: unknown, kind: "feature" | "period") {
  if (!Array.isArray(items)) return [];
  return items.map((entry) => {
    const source = fields(entry);
    const cells = Array.isArray(source.groups) ? source.groups : [];
    return { column: source.column, binned: source.binned, groups: cells.map((cell) => {
      const group = fields(cell);
      if (kind === "feature") {
        const { n, small_cell, value, mean_residual } = group;
        return n >= 30 && !small_cell ? { n, value, mean_residual } : { value, n, small_cell: true };
      }
      const { n_rows, small_count, value } = group;
      const mean = group.models?.linear?.mean_residual;
      return n_rows >= 30 && !small_count ? { n_rows, value, models: { linear: { mean_residual: mean } } }
        : { value, n_rows, small_count: true };
    }) };
  });
}

export function modelEvidence(read: Record<string, unknown>) {
  const model = explorationEvidence(read);
  const records = fields(read.values);
  const identifier = fields(records.bySlot)["diag.regression"];
  const diagnostics = fields(fields(records.byId)[identifier]).diagnostics;
  if (typeof identifier !== "string" || !diagnostics) return model;
  model.values.bySlot["diag.regression"] = identifier;
  model.values.byId[identifier] = { diagnostics: {
    unit: diagnostics.unit,
    by_feature: groups(diagnostics.by_feature, "feature"),
    residuals_by: groups(diagnostics.residuals_by, "period"),
  } };
  return model;
}
