// The chat's first Study notebook at step 1 records the data card's sample under the chat's own request, once (chadlis/hypotrail#619).
// Here the CLI is a script: each test says what the Study answers, including a panel that records the sample first.
import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import { DELIVER } from "../src/deliverable-tool";
import { FIRST, invokeAlone, workspace } from "./tools-harness";

type Reply = { stdout: unknown; code?: number; raw?: boolean };

// A Study at step 1 whose sample is not recorded at Write sequence 5, and a status read that touches no public_check Attempt.
const STEP_ONE = { ok: true, write_sequence: 5, steps: { current: { step: "discover_data" } }, sample: null };
const STATUS = { ok: true, write_sequence: 5, attempts: [], assessments: [] };

function cli(t: { mock: { method: Function } }, answer: (argv: string[]) => Reply): string[][] {
  const started: string[][] = [];
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], _options: unknown, callback: (error: unknown, stdout: string, stderr: string) => void) => {
    const argv = args.slice(FIRST.length);
    started.push(argv);
    const { stdout, code = 0, raw = false } = answer(argv);
    const error = code === 0 ? null : Object.assign(new Error("exit"), { code });
    setImmediate(() => callback(error, raw ? String(stdout) : JSON.stringify(stdout), ""));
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

// Every way the write can end after this chat recorded the sample: the answer says that the look is counted, and what failed.
const RECORDED = "The data card's sample is recorded for the notebook by this chat: development rows drawn at random, target included, and the look at the target is counted once.";
const AFTER_RECORDING: [string, (argv: string[], seen: { status: number; journey: number }) => Reply | undefined, RegExp][] = [
  ["the read after the recording is refused", (argv, seen) => (argv[0] === "journey" && seen.journey > 2 ? { stdout: REFUSED, code: 2 } : undefined),
    /The Study could not be read again after that recording \(the CLI refused the read, with exit code 2: .*\), so the Study notebook \(Marimo\) is not written\./],
  ["the read after the recording gives no answer", (argv, seen) => (argv[0] === "journey" && seen.journey > 2 ? { stdout: "not json", raw: true } : undefined),
    /The Study could not be read again after that recording \(the CLI gave no usable answer to the read: no_json\), so the Study notebook \(Marimo\) is not written\./],
  ["the run tool's check before the notebook refuses", (argv, seen) => (argv[0] === "status" && seen.status > 1 ? { stdout: REFUSED, code: 2 } : undefined),
    /The Study notebook \(Marimo\) is not written: Refused \(STATUS_UNREADABLE\)/],
  ["the notebook's report is refused", (argv) => (argv[0] === "report" ? { stdout: REFUSED, code: 2 } : undefined),
    /The CLI refused to write the Study notebook \(Marimo\), with exit code 2/],
  ["the notebook's report gives no answer", (argv) => (argv[0] === "report" ? { stdout: "not json", raw: true } : undefined),
    /The CLI gave no usable answer \(no_json\)/],
];

for (const [name, fails, said] of AFTER_RECORDING) {
  test(`after this chat recorded the sample, ${name}: the answer says the look is counted and what failed`, async (t) => {
    const { studies: [study] } = workspace(t, ["bike"]);
    const seen = { status: 0, journey: 0 };
    let recorded = false;
    cli(t, (argv) => {
      if (argv[0] === "status" || argv[0] === "journey") seen[argv[0]] += 1;
      const failed = fails(argv, seen);
      if (failed) return failed;
      if (argv[0] === "status") return { stdout: STATUS };
      if (argv[0] === "journey") return { stdout: recorded ? { ...STEP_ONE, write_sequence: 7, sample: { items: [] } } : STEP_ONE };
      if (argv[0] === "explore") {
        recorded = true;
        return { stdout: { ok: true, exploration: { analysis: "data_card", reads_target: true } } };
      }
      return { stdout: { ok: true, report: { out: "notebook.py", receipt: "r" } } };
    });
    const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
    assert.ok(text.includes(RECORDED), text);
    assert.match(text, said);
    assert.doesNotMatch(text, /is written at /);
  });
}

test("a recording the CLI gave no answer to is said to have an unknown outcome, and no notebook is written", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started = cli(t, (argv) => {
    if (argv[0] === "status") return { stdout: STATUS };
    if (argv[0] === "journey") return { stdout: STEP_ONE };
    if (argv[0] === "explore") return { stdout: "not json", raw: true };
    return { stdout: { ok: true, report: { out: "notebook.py", receipt: "r" } } };
  });
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  assert.deepEqual(started.filter((argv) => argv[0] === "report"), []);
  assert.match(text, /^Whether the data card's sample is recorded is not known: the CLI gave no usable answer to its recording \(no_json\)/);
  assert.match(text, /The Study notebook \(Marimo\) is not written\. Read the Study again before trying again\./);
  assert.doesNotMatch(text, /could not be recorded/);
});
