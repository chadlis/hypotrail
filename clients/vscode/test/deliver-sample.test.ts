// The chat's first Study notebook at step 1 records the data card's sample under the chat's own request, once (chadlis/hypotrail#619).
// Here the CLI is a script: each test says what the Study answers, including a panel that records the sample first.
import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import { DELIVER } from "../src/deliverable-tool";
import { FIRST, invokeAlone, workspace } from "./tools-harness";

type Reply = { stdout: unknown; code?: number };

// A Study at step 1 whose sample is not recorded at Write sequence 5, and a status read that touches no public_check Attempt.
const STEP_ONE = { ok: true, write_sequence: 5, steps: { current: { step: "discover_data" } }, sample: null };
const STATUS = { ok: true, write_sequence: 5, attempts: [], assessments: [] };

function cli(t: { mock: { method: Function } }, answer: (argv: string[]) => Reply): string[][] {
  const started: string[][] = [];
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], _options: unknown, callback: (error: unknown, stdout: string, stderr: string) => void) => {
    const argv = args.slice(FIRST.length);
    started.push(argv);
    const { stdout, code = 0 } = answer(argv);
    const error = code === 0 ? null : Object.assign(new Error("exit"), { code });
    setImmediate(() => callback(error, JSON.stringify(stdout), ""));
    return {};
  });
  return started;
}

const REFUSED = { ok: false, error: { code: "WRITE_SEQUENCE_STALE", message: "The Study changed since it was read." } };

test("a sample the panel recorded meanwhile is reused: the chat's refused write counts no second look and the notebook is written", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  let recorded = false;
  const started = cli(t, (argv) => {
    if (argv[0] === "status") return { stdout: STATUS };
    if (argv[0] === "journey") return { stdout: recorded ? { ...STEP_ONE, write_sequence: 7, sample: { items: [] } } : STEP_ONE };
    if (argv[0] === "explore") {
      recorded = true; // the panel drew first, at the same Write sequence
      return { stdout: REFUSED, code: 2 };
    }
    return { stdout: { ok: true, report: { out: "notebook.py", receipt: "r" } } };
  });
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  const writes = started.filter((argv) => argv[0] === "explore" || argv[0] === "report");
  assert.deepEqual(writes.map((argv) => argv[0]), ["explore", "report"]);
  assert.ok(writes[0].includes("--request-id=chat-data-card-5"), JSON.stringify(writes[0]));
  assert.ok(writes[1].includes("--read-sequence=7"), JSON.stringify(writes[1]));
  assert.match(text, /was recorded meanwhile by another surface and is reused: no second look at the target is counted/);
  assert.match(text, /is written at /);
});

test("a sample the chat could not record writes no notebook and says that the sample was not recorded", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started = cli(t, (argv) => {
    if (argv[0] === "status") return { stdout: STATUS };
    if (argv[0] === "journey") return { stdout: STEP_ONE };
    if (argv[0] === "explore") return { stdout: REFUSED, code: 2 };
    return { stdout: { ok: true, report: { out: "notebook.py", receipt: "r" } } };
  });
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  assert.deepEqual(started.filter((argv) => argv[0] === "report"), []);
  assert.match(text, /^The data card's sample could not be recorded, so the Study notebook \(Marimo\) is not written\./);
  assert.doesNotMatch(text, /The CLI refused to write/);
});
