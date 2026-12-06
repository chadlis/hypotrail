import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { BLOCKS, CHARTS, SCREENS, excluding, keptState, label, region, splitNumbers, value, type Difference, type DomRecord, type JourneyState } from "./parity-harness";
import { withSince, writeSequence } from "./journey-states";

type Scope = "now" | "document" | "path";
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
  // The Path region of each review view: the view opens its step's review form.
  path: SCREENS.filter(({ state, review }) => !openedStates.has(review ?? state)).map(({ id }) => `${id} review`),
};

const file = join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json");
type GapSet = { ticket: number; observations: Partial<Record<Scope | "end" | "whatif", Record<string, ExactDifference[]>>> };
const { scopes, provisionalProductGaps = [], ownerAcceptedProductGaps = [] } = JSON.parse(readFileSync(file, "utf8")) as {
  scopes: Partial<Record<Scope, Views>>;
  provisionalProductGaps?: GapSet[];
  ownerAcceptedProductGaps?: GapSet[];
};
// A set the owner signed is still a product gap: its records stay in every comparison, and only the provisional sets
// keep the final walk open.
const productGaps = [...ownerAcceptedProductGaps, ...provisionalProductGaps];

type StateLoader = (state: string) => JourneyState;

export function t29ReplayLoader(
  scope: Scope, view: string, sources: { kept: StateLoader; matchedSince: StateLoader } = { kept: keptState, matchedSince: withSince },
): StateLoader {
  assert.ok(t29PreOpeningViews[scope].includes(view), `T29 replay requires a sealed view: ${view}`);
  const load = scope === "document" && view === "12-model_choice" ? sources.matchedSince : sources.kept;
  return (state) => {
    assert.ok(!openedStates.has(state), `T29 replay requires a sealed state: ${state}`);
    const value = load(state);
    assert.equal(value.pills?.final_test?.state, "sealed", `T29 replay requires a sealed read: ${state}`);
    return value;
  };
}

type ChartRegion = "Charts of steps 1 to 6" | "Charts of steps 7 to 9" | "Charts of steps 10 and 11" | "Charts of steps 12 to 14";
type Region = "Discovery reading" | ChartRegion | "Path" | "Tools frame" | "My notions" | "How this panel works"
  | "What if?" | "The data" | "Deliverables";

// Each owning PR removes its entry when its region joins the strict comparison.
const excludedRegions: Readonly<Partial<Record<Region, string>>> = {
  "Discovery reading": "T31 (#445)",
};

const drawers: Record<string, Region> = {
  "tools:notions": "My notions",
  "tools:how": "How this panel works",
  "tools:whatif": "What if?",
  "tools:data": "The data",
  "tools:deliverables": "Deliverables",
};

// A chart belongs to the step of the Now card that shows it. A review view is captured on a later state, so its Now
// can show a later step than the screen's own number: 09 review shows step 11. The card's heading names that step.
function stepOf(record: DomRecord): number | undefined {
  if (!record.classes.includes("sc-nowh")) return undefined;
  const step = /\bStep (\d+)\//.exec(record.text)?.[1];
  return step === undefined ? undefined : Number(step);
}

function chartsOf(step: number | undefined, view: string): ChartRegion {
  assert.ok(step !== undefined, `${view}: a chart is drawn outside a numbered Now step`);
  if (step <= 6) return "Charts of steps 1 to 6";
  if (step <= 9) return "Charts of steps 7 to 9";
  return step <= 11 ? "Charts of steps 10 and 11" : "Charts of steps 12 to 14";
}

// Until their tickets land, the build draws an empty chart slot. Anything drawn inside a chart slot is a later region
// rendered early.
function drawnLater(records: DomRecord[], view: string): Set<Region> {
  const drawn = new Set<Region>();
  let inside = false;
  let step: number | undefined;
  for (const record of records) {
    const block = record.values["data-block"];
    if (record.tag === "footer" || (block && block in BLOCKS && block !== "now")) step = undefined;
    step = stepOf(record) ?? step;
    if (inside && CHARTS.until(record)) inside = false;
    if (inside) {
      drawn.add(chartsOf(step, view));
      continue;
    }
    inside = CHARTS.from(record);
  }
  return drawn;
}

// The records outside every chart whose region is still excluded. A chart outside a numbered Now step is set apart too:
// no region owns it.
function withoutExcludedDrawings(records: DomRecord[]): DomRecord[] {
  const kept: DomRecord[] = [];
  let inside = false;
  let cut = false;
  let step: number | undefined;
  for (const record of records) {
    const block = record.values["data-block"];
    if (record.tag === "footer" || (block && block in BLOCKS && block !== "now")) step = undefined;
    step = stepOf(record) ?? step;
    if (inside && CHARTS.until(record)) inside = false;
    if (!inside) {
      inside = CHARTS.from(record);
      cut = inside && (step === undefined || excludedRegions[chartsOf(step, "")] !== undefined);
    }
    if (!inside || !cut) kept.push(record);
  }
  return kept;
}

function scopeRegions(records: DomRecord[], discoveryCurrent: boolean): Map<number, Region> {
  const regions = new Map<number, Region>();
  let path = false;
  let drawer: Region | undefined;
  let discoveryCard = false;
  let discoveryReading = false;
  for (const [index, record] of records.entries()) {
    const block = record.values["data-block"];
    const anchor = record.values["data-anchor"] ?? "";
    if (block === "path" || anchor === "path") path = true;
    if (record.tag === "footer" || block === "tools" || anchor.startsWith("tools:")) path = false;
    if (path) {
      regions.set(index, "Path");
      continue;
    }
    if (record.tag === "footer" || block || anchor.startsWith("tools:")) drawer = drawers[anchor];
    if (block === "tools") {
      regions.set(index, "Tools frame");
      if (records[index + 1]?.tag === "h2") regions.set(index + 1, "Tools frame");
    }
    if (drawer) regions.set(index, drawer);

    if (!discoveryCurrent) continue;
    if (block || record.classes.includes("sc-ev")) {
      discoveryCard = false;
      discoveryReading = false;
    }
    if (record.classes.includes("sc-qn")) discoveryCard = record.text === "Q2";
    if (discoveryCard && record.classes.includes("sc-readx")) discoveryReading = true;
    if (discoveryReading) regions.set(index, "Discovery reading");
    if (record.tag === "summary" && records[index - 1]?.classes.includes("sc-f")
      && (record.text === "The 9 columns and their meaning" || record.text === 'The 6 rows with "?", without the target')) {
      regions.set(index - 1, "Discovery reading");
      regions.set(index, "Discovery reading");
    }
  }
  return regions;
}

export function assertT29FinalScope(): void {
  const remaining = Object.entries(excludedRegions).map(([region, owner]) => `${region}: ${owner}`);
  for (const { ticket, observations } of provisionalProductGaps) {
    const count = Object.values(observations).flatMap(Object.values).flat().length;
    if (count > 0) remaining.push(`#${ticket}: ${count} provisional product observations`);
  }
  assert.ok(remaining.length === 0, `The final walk has outstanding exclusions or product gaps: ${remaining.join(", ")}`);
}

// The caller passes both views with their charts: they are set apart here, after the build is checked for drawing them
// early. The picture of block 1 is compared like the rest. Recorded positions count the records that remain.
export function observeT29ScopedDifferences(
  scope: Scope, view: string, withCharts: DomRecord[], referenceWithCharts: DomRecord[],
): ObservedView {
  assert.ok(t29PreOpeningViews[scope].includes(view), `T29 comparison requires a sealed view: ${view}`);
  const build = withoutExcludedDrawings(withCharts);
  const reference = withoutExcludedDrawings(referenceWithCharts);
  const discoveryCurrent = view === (scope === "now" ? "01-discover_data current" : "01-discover_data");
  for (const region of new Set([...drawnLater(withCharts, view), ...scopeRegions(build, discoveryCurrent).values()])) {
    assert.ok(!excludedRegions[region], `${view}: ${region} is rendered while excluded for ${excludedRegions[region]}`);
  }
  const omitted = new Set([...scopeRegions(reference, discoveryCurrent)]
    .filter(([, region]) => excludedRegions[region]).map(([index]) => index));
  return compareProjected(project(build), project(reference, omitted));
}

type ProjectedRecord = {
  index: number;
  record: DomRecord;
  label: string;
  structure: string;
  anchor: string | null;
  block: string | null;
  inlineContext: string | null;
};

function project(records: DomRecord[], omitted?: ReadonlySet<number>): ProjectedRecord[] {
  let anchor: string | null = null;
  let block: string | null = null;
  return records.flatMap((record, index) => {
    if (omitted?.has(index)) return [];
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
    return { index, record, label: label(record), structure, anchor, block, inlineContext };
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
  return compareProjected(project(build), project(reference));
}

function compareProjected(ours: ProjectedRecord[], theirs: ProjectedRecord[]): ObservedView {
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
      index: b?.index ?? null,
      buildIndex: a?.index ?? null,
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

// Whether the observed records are exactly the given lists merged, each list keeping its own order. A product-gap record
// can sit before a listed record of the same view, and both carry their DOM positions.
function merges(actual: ExactDifference[], lists: ExactDifference[][]): boolean {
  const failed = new Set<string>();
  const from = (positions: number[]): boolean => {
    const next = positions.reduce((total, position) => total + position, 0);
    if (next === actual.length) return positions.every((position, list) => position === lists[list].length);
    const key = positions.join();
    if (failed.has(key)) return false;
    const found = lists.some((list, index) => positions[index] < list.length && isDeepStrictEqual(actual[next], list[positions[index]])
      && from(positions.map((position, other) => other === index ? position + 1 : position)));
    if (!found) failed.add(key);
    return found;
  };
  return from(lists.map(() => 0));
}

export function assertT29AcceptedDifferences(scope: Scope, views: Views): void {
  // The path scope has no list of accepted differences: each of its differences is a product gap.
  const expected = scopes[scope] ?? Object.fromEntries(t29PreOpeningViews[scope].map((name) => [name, { differences: [] }]));
  const required = new Set(t29PreOpeningViews[scope]);
  const gapViews = productGaps.map(({ observations }) => observations[scope] ?? {});
  const names = new Set([...required, ...Object.keys(views), ...Object.keys(expected), ...gapViews.flatMap(Object.keys)]);
  const changed: string[] = [];
  for (const name of names) {
    const actual = views[name]?.differences;
    const listed = expected[name]?.differences;
    const gaps = gapViews.map((entries) => entries[name] ?? []);
    if (!required.has(name) || actual === undefined || listed === undefined || !merges(actual, [listed, ...gaps])) {
      const complete = [listed ?? [], ...gaps].flat().length;
      changed.push(`${name} (observed ${actual?.length ?? "absent"}, listed ${listed === undefined ? "absent" : complete})`);
    }
  }
  assert.ok(changed.length === 0, `T29 ${scope} differences must match the owner's exact list: ${changed.join(", ")}`);
}

// The end screen of the completed Study, after the opening (T38): the twin's 15-done current view against the kept 18-done
// read, Now through "And after". The reference's Azure ML card and the Azure ML sentences of "And after" are cut first:
// row G-6 omits them. Its counter "revision N" reads "write N (Write sequence)", as row G-2 shows it. The end has no owner
// list, so each of its differences is a recorded product gap.
export const endViews: readonly string[] = ["15-done current"];
const AZURE_ML = { from: value("data-azureml"), until: value("data-journey") };
const withoutAzureSentences = (records: DomRecord[]): DomRecord[] => records.map((record) => ({
  ...record, text: record.text.split(/(?<=\.) /).filter((sentence) => !/\bAzure\b/.test(sentence)).join(" "),
}));

export function observeEndDifferences(build: DomRecord[], reference: DomRecord[]): ObservedView {
  const twin = withoutAzureSentences(writeSequence(excluding(region(reference, BLOCKS.now), [AZURE_ML])));
  return observeT29Differences("now", region(build, BLOCKS.now), twin);
}

// The views of a comparison with no owner list: each of their differences is a recorded product gap.
function assertRecordedGaps(key: "end" | "whatif", names: readonly string[], views: Views): string[] {
  const gapViews = productGaps.map(({ observations }) => observations[key] ?? {});
  const changed: string[] = [];
  for (const name of new Set([...names, ...Object.keys(views), ...gapViews.flatMap(Object.keys)])) {
    const actual = views[name]?.differences;
    const gaps = gapViews.map((entries) => entries[name] ?? []);
    if (!names.includes(name) || actual === undefined || !merges(actual, gaps)) {
      changed.push(`${name} (observed ${actual?.length ?? "absent"}, listed ${gaps.flat().length})`);
    }
  }
  return changed;
}

export function assertEndDifferences(views: Views): void {
  const changed = assertRecordedGaps("end", endViews, views);
  assert.ok(changed.length === 0, `End differences must match the recorded product gaps: ${changed.join(", ")}`);
}

// The open What if drawer's body against the twin's What if view, on two kept reads (journey-whatif.test.ts).
export const whatifViews: readonly string[] = ["14-model_choice-pause", "18-done"];

export function assertWhatifDifferences(views: Views): void {
  const changed = assertRecordedGaps("whatif", whatifViews, views);
  assert.ok(changed.length === 0, `What if differences must match the recorded product gaps: ${changed.join(", ")}`);
}
