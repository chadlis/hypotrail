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
  assert.match(text, /^The data card's sample could not be recorded, so the Study notebook \(Marimo\) is not written\. This chat counted no look at the target\./);
  assert.doesNotMatch(text, /The CLI refused to write/);
});

// The sentence each answer opens with once a sample is known to be recorded, by how this chat's own recording ended.
const SAID = {
  recorded: "The data card's sample is recorded for the notebook by this chat: development rows drawn at random, target included, and the look at the target is counted once. Its rows are in the notebook, not in this chat.",
  reused: "The data card's sample was recorded meanwhile by another surface and is reused: no second look at the target is counted. Its rows are in the notebook, not in this chat.",
  unknown: "The data card's sample is recorded, by this chat or by another surface (the CLI gave this chat no usable answer), and the look at the target is counted once. Its rows are in the notebook, not in this chat.",
};
type Mode = keyof typeof SAID;
// How the chat's `explore` ends in each mode; in every mode the Study holds a sample afterwards.
const EXPLORE: Record<Mode, Reply> = {
  recorded: { stdout: { ok: true, exploration: { analysis: "data_card", reads_target: true } } },
  reused: { stdout: REFUSED, code: 2 },
  unknown: { stdout: "not json", raw: true },
};
type Seen = { status: number; journey: number };
const NOT_JSON: Reply = { stdout: "not json", raw: true };
const REFUSED_ERROR = JSON.stringify(REFUSED.error);

// A scripted Study at step 1: the chat's `explore` ends as `explored` says, after which the Study holds a sample at Write sequence 7,
// unless `sampled` says otherwise; `fails` replaces any other answer.
function stepOne(t: { mock: { method: Function } }, explored: Reply, fails: (argv: string[], seen: Seen) => Reply | undefined = () => undefined, sampled = true) {
  const seen: Seen = { status: 0, journey: 0 };
  let after = false;
  const started = cli(t, (argv) => {
    if (argv[0] === "status" || argv[0] === "journey") seen[argv[0]] += 1;
    const failed = fails(argv, seen);
    if (failed) return failed;
    if (argv[0] === "status") return { stdout: STATUS };
    if (argv[0] === "journey") return { stdout: after && sampled ? { ...STEP_ONE, write_sequence: 7, sample: { items: [] } } : STEP_ONE };
    if (argv[0] === "explore") {
      after = true;
      return explored;
    }
    return { stdout: { ok: true, report: { out: "notebook.py", receipt: "r" } } };
  });
  return () => started.filter((argv) => argv[0] !== "status" && argv[0] !== "journey").map((argv) => argv[0]);
}

// Every way the write can end once a sample is recorded: the answer opens with what is known of the look, then says what failed.
const READ_AGAIN_FAILS = (reply: Reply) => (argv: string[], seen: Seen) => (argv[0] === "journey" && seen.journey > 2 ? reply : undefined);
const AFTER_RECORDING: [string, Mode[], (argv: string[], seen: Seen) => Reply | undefined, string[], RegExp][] = [
  ["the read after the recording is refused", ["recorded"], READ_AGAIN_FAILS({ stdout: REFUSED, code: 2 }), ["explore"],
    /The Study could not be read again after that recording \(the CLI refused the read, with exit code 2: .*\), so the Study notebook \(Marimo\) is not written\./],
  ["the read after the recording gives no answer", ["recorded"], READ_AGAIN_FAILS(NOT_JSON), ["explore"],
    /The Study could not be read again after that recording \(the CLI gave no usable answer to the read: no_json\), so the Study notebook \(Marimo\) is not written\./],
  ["the run tool's check before the notebook refuses", ["recorded", "reused", "unknown"],
    (argv, seen) => (argv[0] === "status" && seen.status > 1 ? { stdout: REFUSED, code: 2 } : undefined), ["explore"],
    /^[^\n]* The Study notebook \(Marimo\) is not written: Refused \(STATUS_UNREADABLE\): the read of the Study did not succeed \(refusal\), so what the command would touch is not known\.$/],
  ["the notebook's report is refused", ["recorded", "reused", "unknown"], (argv) => (argv[0] === "report" ? { stdout: REFUSED, code: 2 } : undefined),
    ["explore", "report"], /\nThe CLI refused to write the Study notebook \(Marimo\), with exit code 2/],
  ["the notebook's report gives no answer", ["recorded", "reused", "unknown"], (argv) => (argv[0] === "report" ? NOT_JSON : undefined),
    ["explore", "report"], /\nThe CLI gave no usable answer \(no_json\)/],
];

for (const [name, modes, fails, commands, said] of AFTER_RECORDING) {
  for (const mode of modes) {
    test(`once the sample is ${mode}, ${name}: the answer says what is known of the look and what failed`, async (t) => {
      const { studies: [study] } = workspace(t, ["bike"]);
      const started = stepOne(t, EXPLORE[mode], fails);
      const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
      assert.ok(text.startsWith(SAID[mode]), text);
      assert.match(text, said);
      assert.doesNotMatch(text, /is written at /);
      assert.deepEqual(started(), commands);
    });
  }
}

test("a recording the CLI gave no answer to, after which the Study holds a sample, writes the notebook and says who recorded it is not known", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started = stepOne(t, EXPLORE.unknown);
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  assert.deepEqual(started(), ["explore", "report"]);
  assert.ok(text.startsWith("The Study notebook (Marimo) is written at "), text);
  assert.ok(text.includes(` ${SAID.unknown} Open it with Marimo`), text);
});

test("a refused recording whose re-read also fails counts no look by this chat and writes no notebook", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started = stepOne(t, EXPLORE.reused, READ_AGAIN_FAILS({ stdout: REFUSED, code: 2 }));
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  assert.deepEqual(started(), ["explore"]);
  assert.equal(text, "The data card's sample could not be recorded, so the Study notebook (Marimo) is not written. This chat counted no look "
    + `at the target. The Study could not be read again (the CLI refused the read, with exit code 2: ${REFUSED_ERROR}), so whether another `
    + "surface recorded the sample is not known. This tool does not start it again. Read the Study again before any other write. "
    + `The CLI refused it, with exit code 2. Its error, as printed:\n${REFUSED_ERROR}`);
});

test("a recording with no answer whose re-read also fails says the outcome is not known and writes no notebook", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started = stepOne(t, EXPLORE.unknown, READ_AGAIN_FAILS({ stdout: REFUSED, code: 2 }));
  const text = await invokeAlone(DELIVER, { study, deliverable: "notebook", read_sequence: 5 });
  assert.deepEqual(started(), ["explore"]);
  assert.equal(text, "Whether the data card's sample is recorded is not known: the CLI gave no usable answer to its recording (no_json). "
    + `The Study could not be read again (the CLI refused the read, with exit code 2: ${REFUSED_ERROR}), so whether another surface `
    + "recorded the sample is not known. The Study notebook (Marimo) is not written. Read the Study again before trying again.");
});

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
