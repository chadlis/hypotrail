import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { decisionLevel } from "../src/person-only";

// The level a human Decision of the write tool is recorded at, by the core's rule: these cases are also checked against the core's
// own `level` (tests/test_journey_delegation.py), so the two rules cannot drift apart.
const CASES: { source: string | null; words: boolean; level: string }[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "..", "test", "decision-levels.json"), "utf8"),
);

test("the write tool's modal derives a human Decision's level as the core does", () => {
  assert.ok(CASES.length >= 10);
  for (const { source, words, level } of CASES) assert.equal(decisionLevel(source ?? undefined, words), level, JSON.stringify(source));
});
