// The journey states the wave-4 tests draw, from the synthetic states of tests/fixtures/parity/synthetic/ (D-136: a view is
// built on them and accepted on T19b's kept reads).
import * as fs from "node:fs";
import * as path from "node:path";
import { BLOCKS, CHARTS, excluding, hasClass, region, syntheticState, tag, type DomRecord, type JourneyState, type Span } from "./parity-harness";

const CAPTURES = path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en");

// The synthetic state with the defensibility count and limits of the old engine's capture of the same state, which the core
// gives with T19c (`pills.defensible.count` and `items`); the synthetic states keep only the checklist.
export function withDefensibility(state: string): JourneyState {
  const read = syntheticState(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  const { count, items } = capture.digest.defensibility;
  read.pills.defensible = { ...read.pills.defensible, count, items };
  return read;
}

// The synthetic state with "Since your last visit" filled from the old engine's digest of the same state: one change per item
// of its digest, as the core gives them with T19d (`since`, the changes after the panel's previous read). The twin's panel had
// never read the Study before, so its digest runs from the first write.
export function withSince(state: string): JourneyState {
  const read = withDefensibility(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  const items: any[] = capture.digest?.digest?.items ?? [];
  read.since = items.map((item) => ({ write_sequence: item.revision, kind: item.kind, text: item.text }));
  return read;
}

// The synthetic state as Now reads it: the changes of `withSince`; a computing step's pause of kind "running" (journey-pause/1),
// where the old engine's next action was a run and the synthetic generator wrote an action; and the variant budget of the old
// engine's ledger (`ledger.variants`, which the core gives with T19).
export function withNow(state: string): JourneyState {
  const read = withSince(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  if (capture.summary?.next_action?.kind === "run") read.pause = { ...read.pause, kind: "running", question: null, options: [] };
  const variants = capture.digest?.ledger?.variants;
  if (variants) read.ledger = { ...read.ledger, variants: { used: variants.used, max: variants.max } };
  return read;
}

// The picture of block 1 (T30 draws it): its SVG, up to the caption's wrapper.
export const PICTURE: Span = { from: hasClass("sc-pic"), until: tag("div") };

// Until T30 draws the picture, its wrapper is marked as without one; the mark is set apart in the comparisons.
export const withoutNoPicture = (records: DomRecord[]): DomRecord[] =>
  records.map((record) => ({ ...record, classes: record.classes.filter((name) => name !== "sc-idea-nopic") }));

// The Now region outside the charts and the picture, cut before the footer while the later blocks are not drawn.
export function nowWithoutCharts(records: DomRecord[]): DomRecord[] {
  const now = region(records, BLOCKS.now);
  const end = now.findIndex((record) => record.tag === "footer");
  return withoutNoPicture(excluding(end < 0 ? now : now.slice(0, end), [CHARTS, PICTURE]));
}
