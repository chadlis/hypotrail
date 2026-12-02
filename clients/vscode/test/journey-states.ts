import * as fs from "node:fs";
import * as path from "node:path";
import { keptState, type JourneyState } from "./parity-harness";

const CAPTURES = path.join(__dirname, "..", "..", "..", "..", "tests", "fixtures", "parity", "reference-en");

// Exercise the fold with the twin's initial digest. The kept walk reads have no previous Write sequence.
export function withSince(state: string): JourneyState {
  const read = keptState(state);
  const capture = JSON.parse(fs.readFileSync(path.join(CAPTURES, `${state}.json`), "utf8"));
  const items: any[] = capture.digest?.digest?.items ?? [];
  read.since = items.map((item) => ({ write_sequence: item.revision, kind: item.kind, text: item.text }));
  return read;
}
