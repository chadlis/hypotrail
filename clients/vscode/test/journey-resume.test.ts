import assert from "node:assert/strict";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, toolOf, workspace } from "./tools-harness";

const RECOVER = "hypotrail_recover";
const READ = "hypotrail_read_study";
const attempt = "one-interrupted-development-fit";
const words = ["Record the baseline run as interrupted, please."];
const stopped = "The mean baseline stopped before it finished: its outcome is unknown.";
const preview = exit(0, JSON.stringify({
  ok: true, write_sequence: 8, todo: [{ kind: "execution", runs: [
    { execution_id: attempt, activity: "fit.baseline", recoverable: true, state: "suspected", text: stopped },
  ] }],
}));

test("recovery confirms the person's exact words and starts only the recover writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, preview, preview, exit(0, JSON.stringify({ ok: true, attempt: { attempt_id: attempt, technical_status: "interrupted" } })));
  const input = { study, attempt, words, read_sequence: 8 };
  const prepared = await toolOf(RECOVER).prepareInvocation!({ input }, {}) as { confirmationMessages: { message: string } };
  assert.ok(prepared.confirmationMessages.message.includes(words[0]));
  assert.ok(prepared.confirmationMessages.message.includes(stopped));
  assert.equal(JSON.parse(await invokeAlone(RECOVER, input)).attempt.technical_status, "interrupted");
  assert.equal(calls.length, 3);
  assert.deepEqual(calls[2].args, [...FIRST, "recover", `--study=${study}`, `--attempt=${attempt}`, "--read-sequence=8", "--json"]);
});

test("a resumed read carries the prior Write sequence and returns recap and Since together", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, exit(0, JSON.stringify({
    ok: true, write_sequence: 10, steps: { recap: "The plan, in order.", list: [] }, pause: null,
    since: [{ kind: "run_interrupted", text: stopped }],
  })));
  const answer = await invokeAlone(READ, { study, part: "resume", since: 8 });
  assert.equal(calls.length, 1);
  assert.ok(calls[0].args.includes("--since=8"));
  const result = JSON.parse(answer.split("\n")[1]);
  assert.equal(result.recap, "The plan, in order.");
  assert.deepEqual(result.since, [{ kind: "run_interrupted", text: stopped }]);
});
