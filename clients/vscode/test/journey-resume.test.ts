import assert from "node:assert/strict";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, toolOf, workspace } from "./tools-harness";

const RUN = "hypotrail_run";
const READ = "hypotrail_read_study";
const attempt = "one-interrupted-development-fit";
const words = ["Record the baseline fit as interrupted, please.", "Keep public_check sealed."];
const stopped = "The mean baseline stopped before it finished: its outcome is unknown.";
const preview = exit(0, JSON.stringify({
  ok: true, write_sequence: 8, todo: [{ kind: "execution", runs: [
    { execution_id: attempt, activity: "fit.baseline", recoverable: true, state: "suspected", text: stopped },
  ] }],
}));

test("recovery confirms the person's exact words and starts only the recover writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, preview, preview, exit(0, JSON.stringify({ ok: true, attempt: { attempt_id: attempt, technical_status: "interrupted" } })));
  const input = { study, command: "recover", arguments: [`--attempt=${attempt}`, `--words=${JSON.stringify(words)}`], read_sequence: 8 };
  const prepared = await toolOf(RUN).prepareInvocation!({ input }, {}) as { confirmationMessages: { message: string } };
  assert.ok(prepared.confirmationMessages.message.includes(words[0]));
  assert.ok(prepared.confirmationMessages.message.includes(stopped));
  assert.equal(JSON.parse((await invokeAlone(RUN, input)).split("\n").at(-1)!).attempt.technical_status, "interrupted");
  assert.equal(calls.length, 3);
  assert.deepEqual(calls[2].args, [...FIRST, "recover", `--study=${study}`, `--attempt=${attempt}`, "--read-sequence=8", "--words-stdin", "--json"]);
});

test("recovery keeps the live and held-out refusals on the Attempt identifier", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t);
  for (const [id, code] of [["hold-public_check", "PUBLIC_CHECK_REFUSED"], ["external-llm_live", "LIVE_MODE_REFUSED"]]) {
    const text = await invokeAlone(RUN, {
      study, command: "recover", arguments: [`--attempt=${id}`, `--words=${JSON.stringify(words)}`], read_sequence: 8,
    });
    assert.ok(text.startsWith(`Refused (${code}):`), text);
  }
  assert.equal(calls.length, 0);
});

test("recovery refuses a stale confirmation before starting the writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, preview);
  const input = {
    study, command: "recover",
    arguments: [`--attempt=${attempt}`, `--words=${JSON.stringify(words)}`],
    read_sequence: 7,
  };
  assert.match(await invokeAlone(RUN, input), /^Refused \(STUDY_CHANGED\)/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length], "journey");
});

test("a resumed chat asks the engine for the recap and changes after its earlier read", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const steps = { recap: "The plan, in order.", list: [] };
  const recent = { write_sequence: 10, kind: "run_interrupted", engine_text: stopped };
  const calls = recorder(t,
    exit(0, JSON.stringify({ ok: true, write_sequence: 8, steps, pause: null })),
    exit(0, JSON.stringify({ ok: true, write_sequence: 10, steps, since: [recent] })),
  );
  const earlier = JSON.parse((await invokeAlone(READ, { study })).split("\n")[1]);
  const response = await invokeAlone(READ, { study, part: "resume", since: earlier.write_sequence });
  const resume = JSON.parse(response.split("\n")[1]);
  assert.deepEqual(resume, { write_sequence: 10, recap: steps.recap, since: [recent] });
  assert.equal(earlier.resume_available, undefined);
  assert.deepEqual(calls.map(({ args }) => args), [
    [...FIRST, "journey", `--study=${study}`, "--part=pause", "--step=current", "--json"],
    [...FIRST, "journey", `--study=${study}`, "--part=path", "--since=8", "--json"],
  ]);
});

test("a resumed read requires the Study and its previous Write sequence", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t);
  for (const input of [{ part: "resume", since: 8 }, { study, part: "resume" }, { study, since: 8 },
    { study, part: "resume", since: -1 }, { study, part: "resume", since: 8.5 }]) {
    assert.match(await invokeAlone(READ, input), /last Write sequence from this conversation/);
  }
  assert.equal(calls.length, 0);
});

test("a refused resume keeps its explicit boundary available for a later read", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const input = { study, part: "resume", since: 8 };
  const calls = recorder(t,
    exit(2, JSON.stringify({ ok: false, error: { code: "STUDY_CHANGED" } })),
    exit(0, JSON.stringify({ ok: true, write_sequence: 8, steps: { recap: "The plan, in order." }, since: [] })),
  );
  assert.match(await invokeAlone(READ, input), /STUDY_CHANGED/);
  assert.deepEqual(JSON.parse((await invokeAlone(READ, input)).split("\n")[1]), {
    write_sequence: 8, recap: "The plan, in order.", since: [],
  });
  assert.equal(calls.length, 2);
  assert.ok(calls.every(({ args }) => args.includes("--since=8")));
});

test("a long resumed digest keeps the recap and offers continuation within the chat byte bound", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const steps = { recap: "The plan, in order." };
  const changes = Array.from({ length: 40 }, (_, index) => ({
    write_sequence: 9 + index, kind: "requested", engine_text: `Écart ${index}. ${"é".repeat(130)}`, text: "Summary. ".repeat(30),
  }));
  const calls = recorder(t, exit(0, JSON.stringify({ ok: true, write_sequence: 48, steps, since: changes })));
  const answer = await invokeAlone(READ, { study, part: "resume", since: 8 });
  assert.ok(Buffer.byteLength(answer) <= 8_000);
  const page = JSON.parse(answer.split("\n")[1]);
  assert.equal(page.recap, steps.recap);
  assert.ok(page.since.length > 0 && page.since.length < changes.length);
  assert.deepEqual(page.since, changes.slice(0, page.since.length).map(({ write_sequence, kind, engine_text }) => ({ write_sequence, kind, engine_text })));
  assert.equal(page.next_since, page.since.at(-1).write_sequence);
  assert.equal(calls.length, 1);
});
