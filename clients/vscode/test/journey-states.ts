// The journey states the wave-4 tests draw, from the synthetic states of tests/fixtures/parity/synthetic/ (D-136: a view is
// built on them and accepted on T19b's kept reads).
import * as fs from "node:fs";
import * as path from "node:path";
import { syntheticState, type JourneyState } from "./parity-harness";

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
