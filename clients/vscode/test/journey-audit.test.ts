import assert from "node:assert/strict";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, workspace } from "./tools-harness";

const READ = "hypotrail_read_study";
const line = (n: number, words = "I keep it.") => ({
  write_sequence: n, end_sequence: n + 1, recorded_at: null, command: "journey answer", request_id: `r-${n}`, outcome: "completed",
  written: [{ kind: "decision", id: `d-${n}` }],
  decisions: [{ decision_id: `d-${n}`, author: "human", level: "relayed", words: [words], applies: true, automation_review: null }],
});

test("the audit part asks the engine for its audit read and relays every line", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const lines = [line(1), line(3)];
  const calls = recorder(t, exit(0, JSON.stringify({ ok: true, schema_version: "journey/1", write_sequence: 4, audit: lines })));
  const [head, body] = (await invokeAlone(READ, { study, part: "audit" })).split("\n");
  assert.match(head, /^Study audit: one line per write, in write order\./);
  assert.deepEqual(JSON.parse(body), { write_sequence: 4, audit: lines });
  assert.deepEqual(calls.map(({ args }) => args), [[...FIRST, "journey", `--study=${study}`, "--part=audit", "--json"]]);
});

test("a long audit is served in pages that name where the next one starts", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const lines = Array.from({ length: 40 }, (_, index) => line(2 * index + 1, "w".repeat(300)));
  const calls = recorder(t,
    exit(0, JSON.stringify({ ok: true, write_sequence: 80, audit: lines })),
    exit(0, JSON.stringify({ ok: true, write_sequence: 80, audit: lines.slice(10) })),
  );
  const first = JSON.parse((await invokeAlone(READ, { study, part: "audit" })).split("\n")[1]);
  assert.ok(first.audit.length > 0 && first.audit.length < lines.length);
  assert.deepEqual(first.audit, lines.slice(0, first.audit.length));
  assert.equal(first.next_since, first.audit.at(-1).end_sequence);
  await invokeAlone(READ, { study, part: "audit", since: first.next_since });
  assert.deepEqual(calls[1].args, [...FIRST, "journey", `--study=${study}`, "--part=audit", `--since=${first.next_since}`, "--json"]);
});

test("an audit page refuses a since that is not a Write sequence without starting the CLI", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t);
  for (const since of [-1, 2.5]) {
    assert.match(await invokeAlone(READ, { study, part: "audit", since }), /next_since of the previous page/);
  }
  assert.equal(calls.length, 0);
});
