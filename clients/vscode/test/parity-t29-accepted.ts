import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { SCREENS, label, splitNumbers, type Difference, type DomRecord } from "./parity-harness";

type Scope = "now" | "document";
type Position = { index: number | null; buildIndex: number | null; anchor: string | null; buildAnchor?: string | null };
type ExactDifference =
  | (Position & { check: "structure"; build: string | null; reference: string | null;
      buildRecord: DomRecord | null; referenceRecord: DomRecord | null })
  | (Position & Pick<Difference, "build" | "reference"> & ({ check: "text" } | { check: "number"; numberIndex: number }));
export type ObservedView = { differences: ExactDifference[] };
type Views = Record<string, ObservedView>;

// At state 17 the final test has already been opened. The same state supplies the
// final-test review and Conclusion current views, so both belong to the owner.
const openedStates = new Set(["17-conclusion-pause", "18-done"]);
export const t29PreOpeningViews: Record<Scope, readonly string[]> = {
  now: SCREENS.flatMap(({ id, state, review }) => [
    ...(openedStates.has(state) ? [] : [`${id} current`]),
    ...(openedStates.has(review ?? state) ? [] : [`${id} review`]),
  ]),
  document: SCREENS.filter(({ state }) => !openedStates.has(state)).map(({ id }) => id),
};

const file = join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json");
const { scopes } = JSON.parse(readFileSync(file, "utf8")) as { scopes: Record<Scope, Views> };

type ProjectedRecord = {
  record: DomRecord;
  label: string;
  structure: string;
  anchor: string | null;
  block: string | null;
  inlineContext: string | null;
};

function project(records: DomRecord[]): ProjectedRecord[] {
  let anchor: string | null = null;
  let block: string | null = null;
  return records.map((record, index) => {
    if (record.tag === "footer") {
      anchor = null;
      block = "footer";
    }
    anchor = record.values["data-anchor"] ?? anchor;
    block = record.values["data-block"] ?? block;
    const values = Object.keys(record.values).sort().map((name) => [name, record.values[name]]);
    const structure = JSON.stringify([record.tag, record.classes, record.data, values]);
    // Inline counts may have identical DOM attributes. Distinguish the edges of
    // adjacent bold counts when one variant adds a count between the common ends.
    const inlineContext = record.tag === "data" && record.data.includes("data-path")
      ? JSON.stringify([records[index - 2]?.tag, records[index + 1]?.tag])
      : null;
    return { record, label: label(record), structure, anchor, block, inlineContext };
  });
}

// Keep surviving elements aligned when a block is missing or added. Prefer identical records, then
// the same structure with different text, then a replacement over reporting it as two omissions.
const GAP_COST = 2;

// The shared tokenizer replaces numbers with "#". Escape literal markers first so text using
// a number sign cannot equal the placeholder or move it to a different position.
function t29Numbers(text: string) {
  return splitNumbers(text.replace(/[#\\]/g, (character) => character === "#" ? "\\h" : "\\\\"));
}

function cost(build: ProjectedRecord, reference: ProjectedRecord): number {
  if (build.block !== reference.block) return 2 * GAP_COST + 1;
  if (build.anchor !== reference.anchor || build.structure !== reference.structure) return 3;
  if (build.record.text === reference.record.text) return 0;
  return build.inlineContext === reference.inlineContext ? 1 : 2;
}

// The shared strict comparator deliberately stops at the first structural mismatch. The T29
// replay needs an explicit record for every change, including the full contents of unmatched elements.
export function observeT29Differences(_scope: Scope, build: DomRecord[], reference: DomRecord[]): ObservedView {
  const ours = project(build);
  const theirs = project(reference);
  const distance = Array.from({ length: ours.length + 1 }, () => new Uint32Array(theirs.length + 1));
  for (let i = ours.length; i >= 0; i--) {
    distance[i][theirs.length] = (ours.length - i) * GAP_COST;
  }
  for (let j = theirs.length; j >= 0; j--) {
    distance[ours.length][j] = (theirs.length - j) * GAP_COST;
  }
  for (let i = ours.length - 1; i >= 0; i--) {
    for (let j = theirs.length - 1; j >= 0; j--) {
      distance[i][j] = Math.min(
        cost(ours[i], theirs[j]) + distance[i + 1][j + 1],
        GAP_COST + distance[i + 1][j],
        GAP_COST + distance[i][j + 1],
      );
    }
  }

  const differences: ExactDifference[] = [];
  let i = 0;
  let j = 0;
  while (i < ours.length || j < theirs.length) {
    const paired = i < ours.length && j < theirs.length
      && distance[i][j] === cost(ours[i], theirs[j]) + distance[i + 1][j + 1];
    const takeBuild = paired || (i < ours.length && distance[i][j] === GAP_COST + distance[i + 1][j]);
    const takeReference = paired || !takeBuild;
    const a = takeBuild ? ours[i] : undefined;
    const b = takeReference ? theirs[j] : undefined;
    const position: Position = {
      index: takeReference ? j : null,
      buildIndex: takeBuild ? i : null,
      anchor: b ? b.anchor : a?.anchor ?? null,
    };
    if (a && b && a.anchor !== b.anchor) position.buildAnchor = a.anchor;
    if (!a || !b || cost(a, b) > 2) {
      differences.push({
        ...position, check: "structure", build: a?.label ?? null, reference: b?.label ?? null,
        buildRecord: a?.record ?? null, referenceRecord: b?.record ?? null,
      });
    } else if (a.record.text !== b.record.text) {
      const shown = t29Numbers(a.record.text);
      const expected = t29Numbers(b.record.text);
      if (shown.skeleton !== expected.skeleton) {
        differences.push({ ...position, check: "text", build: a.record.text, reference: b.record.text });
      } else {
        expected.numbers.forEach((value, slot) => {
          if (shown.numbers[slot] !== value) {
            differences.push({ ...position, check: "number", numberIndex: slot, build: shown.numbers[slot], reference: value });
          }
        });
      }
    }
    if (takeBuild) i++;
    if (takeReference) j++;
  }
  return { differences };
}

export function assertT29AcceptedDifferences(scope: Scope, views: Views): void {
  const expected = scopes[scope];
  const required = new Set(t29PreOpeningViews[scope]);
  const names = new Set([...required, ...Object.keys(views), ...Object.keys(expected)]);
  const changed: string[] = [];
  for (const name of names) {
    const actual = views[name]?.differences;
    const listed = expected[name]?.differences;
    if (!required.has(name) || actual === undefined || listed === undefined || !isDeepStrictEqual(actual, listed)) {
      changed.push(`${name} (observed ${actual?.length ?? "absent"}, listed ${listed?.length ?? "absent"})`);
    }
  }
  assert.ok(changed.length === 0, `T29 ${scope} differences must match the owner's exact list: ${changed.join(", ")}`);
}
