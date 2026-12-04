import * as fs from "node:fs";
import * as path from "node:path";
import { BLOCKS, excluding, hasClass, keptState, region, tag, type DomRecord, type JourneyState, type Span } from "./parity-harness";

const CAPTURES = path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en");

// Exercise the fold with the twin's initial digest. The kept walk reads have no previous Write sequence.
export function withSince(state: string): JourneyState {
  const read = keptState(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  const items: any[] = capture.digest?.digest?.items ?? [];
  read.since = items.map((item) => ({ write_sequence: item.revision, kind: item.kind, text: item.text }));
  return read;
}

// The picture of block 1 (T30 draws it): its SVG, up to the caption's wrapper.
export const PICTURE: Span = { from: hasClass("sc-pic"), until: tag("div") };

// Until T30 draws the picture, its wrapper is marked as without one; the mark is set apart in the comparisons.
export const withoutNoPicture = (records: DomRecord[]): DomRecord[] =>
  records.map((record) => ({ ...record, classes: record.classes.filter((name) => name !== "sc-idea-nopic") }));

// The Now region, cut before the footer while the later blocks are not drawn. Charts and the picture stay in: the T29
// checker sets them apart after checking that they are not drawn early. The brief of block 0 is set apart here because
// the accepted-differences list counts Now positions without it; it is compared word for word by its own check and in
// the whole document.
export function nowRegion(records: DomRecord[]): DomRecord[] {
  const now = region(records, BLOCKS.now);
  const end = now.findIndex((record) => record.tag === "footer");
  return withoutNoPicture(excluding(end < 0 ? now : now.slice(0, end), [BRIEF]));
}

// The use-case brief of block 0 (T11 gives the Workload's brief), and "Predict before you look" (T36), which the Now
// comparison sets apart in the twin only: on the build, the T29 checker refuses it while T36 has not landed.
export const BRIEF: Span = { from: (record) => record.values["data-block"] === "brief", until: (record) => record.values["data-block"] === "picture" };
export const PREDICT: Span = { from: hasClass("ht-predict-now"), until: (record) => record.tag === "details" || record.values["data-block"] === "path" };

// G-2 applied to the twin: the counter the person saw, "revision N", is shown as "write N (Write sequence)".
export const writeSequence = (records: DomRecord[]): DomRecord[] =>
  records.map((record) => ({ ...record, text: record.text.replace(/\brevision (\d+)\b/g, "write $1 (Write sequence)") }));
