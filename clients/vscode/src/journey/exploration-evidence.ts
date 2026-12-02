export function fields(value: unknown): Record<string, any> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, any> : {};
}

export function explorationEvidence(read: Record<string, unknown>) {
  const values = fields(read.values);
  const records = fields(values.byId);
  const byId: Record<string, unknown> = {};
  const bySlot: Record<string, string> = {};
  for (const [slot, id] of Object.entries(fields(values.bySlot))) {
    if (typeof id !== "string" || (slot !== "split" && !slot.startsWith("eda."))) continue;
    const record = fields(records[id]);
    if (record.partition !== "dev" || typeof record.analysis !== "string") continue;
    bySlot[slot] = id;
    byId[id] = { partition: record.partition, analysis: record.analysis, values: record.values };
  }
  return { values: { byId, bySlot } };
}
