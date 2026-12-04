import * as fs from "node:fs";
import * as path from "node:path";
import { BLOCKS, excluding, keptState, region, type DomRecord, type JourneyState, type Span } from "./parity-harness";

const CAPTURES = path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en");

// Exercise the fold with the twin's initial digest. The kept walk reads have no previous Write sequence.
export function withSince(state: string): JourneyState {
  const read = keptState(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  const items: any[] = capture.digest?.digest?.items ?? [];
  read.since = items.map((item) => ({ write_sequence: item.revision, kind: item.kind, text: item.text }));
  return read;
}

// The Now region, up to the Path block or, until the path is ported, the Tools block, and cut before the footer. Charts
// stay in: the T29 checker sets them apart after checking that they are not drawn early. The brief of block 0 is set apart here because
// the accepted-differences list counts Now positions without it; it is compared word for word by its own check and in
// the whole document.
export function nowRegion(records: DomRecord[]): DomRecord[] {
  const now = region(records, BLOCKS.now);
  const end = now.findIndex((record) => record.tag === "footer");
  return excluding(end < 0 ? now : now.slice(0, end), [BRIEF]);
}

// The use-case brief of block 0 (T11 gives the Workload's brief).
export const BRIEF: Span = { from: (record) => record.values["data-block"] === "brief", until: (record) => record.values["data-block"] === "picture" };

// G-2 applied to the twin: the counter the person saw, "revision N", is shown as "write N (Write sequence)".
export const writeSequence = (records: DomRecord[]): DomRecord[] =>
  records.map((record) => ({ ...record, text: record.text.replace(/\brevision (\d+)\b/g, "write $1 (Write sequence)") }));
