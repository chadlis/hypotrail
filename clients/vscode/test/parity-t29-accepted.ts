import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { compare, type Difference, type DomRecord } from "./parity-harness";

type Scope = "now" | "document";
type ExactDifference = Omit<Difference, "build"> & { build: string | null };
export type ObservedView = {
  differences: ExactDifference[];
  projection?: { build: string; reference: string };
};
type Views = Record<string, ObservedView>;

const file = join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json");
const { scopes } = JSON.parse(readFileSync(file, "utf8")) as { scopes: Record<Scope, Views> };

function fingerprint(records: DomRecord[]): string {
  const projection = records.map(({ tag, classes, data, values, text }) =>
    [tag, classes, data, Object.entries(values).sort(), text]);
  return createHash("sha256").update(JSON.stringify(projection)).digest("hex");
}

export function observeT29Differences(scope: Scope, build: DomRecord[], reference: DomRecord[]): ObservedView {
  const path = (records: DomRecord[]) => records.findIndex(({ values }) => values["data-block"] === "path");
  const referenceEnd = scope === "document" ? path(reference) : reference.length;
  assert.ok(referenceEnd >= 0, "the document reference has a Path boundary");
  const buildEnd = scope === "document" ? path(build) : build.length;
  // The recorded T29 build had no Path. In that case the full build is the prefix to check.
  const buildPrefix = buildEnd < 0 ? build : build.slice(0, buildEnd);
  const referencePrefix = reference.slice(0, referenceEnd);
  const differences = compare(buildPrefix, referencePrefix)
    .map((difference) => ({ ...difference, build: difference.build ?? null }));
  if (!differences.some(({ check }) => check === "structure")) return { differences };

  // The strict comparator stops at the first structural mismatch. Lock both projections so any
  // further change within the checked area still fails, even when that first mismatch is unchanged.
  return {
    differences,
    projection: { build: fingerprint(buildPrefix), reference: fingerprint(referencePrefix) },
  };
}

export function assertT29AcceptedDifferences(scope: Scope, views: Views): void {
  const observed = Object.fromEntries(Object.entries(views).filter(([, view]) => view.differences.length > 0));
  assert.deepEqual(observed, scopes[scope], `T29 ${scope} differences must match the owner's exact list`);
}
