import assert from "node:assert/strict";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, workspace } from "./tools-harness";

const READ = "hypotrail_read_study";
// `journey answer` journals its write as `decide`, as the engine's audit shows it.
const line = (n: number, words = "I keep it.") => ({
  write_sequence: n, end_sequence: n + 1, recorded_at: null, command: "decide", request_id: `r-${n}`, outcome: "completed",
  written: [{ kind: "decision", id: `d-${n}` }],
  decisions: [{ decision_id: `d-${n}`, author: "human", level: "relayed", words: [words], applies: true, automation_review: null }],
});

test("the audit part asks the engine for its audit read and relays the automation mode and every line", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const lines = [line(1), line(3)];
  const calls = recorder(t, exit(0, JSON.stringify({
    ok: true, schema_version: "journey/1", write_sequence: 4, automation_mode: "until_final_test", audit: lines,
  })));
  const [head, body] = (await invokeAlone(READ, { study, part: "audit" })).split("\n");
  assert.match(head, /^Study audit: one line per write, in write order\./);
  assert.match(head, /Each Decision's provenance \(its authority, guidance, rationale and agent\) is declared, not authenticated\./);
  assert.deepEqual(JSON.parse(body), { write_sequence: 4, automation_mode: "until_final_test", audit: lines });
  assert.deepEqual(calls.map(({ args }) => args), [[...FIRST, "journey", `--study=${study}`, "--part=audit", "--json"]]);
});

test("a long audit is served in pages within the read's bound that cover every line once", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const lines = Array.from({ length: 40 }, (_, index) => line(2 * index + 1, "w".repeat(300)));
  // The engine answers each `--since=N` with the lines of the writes that ended after N, as `journey --part audit` does.
  const after = (since: number) => lines.filter((row) => row.end_sequence > since);
  const served: unknown[] = [];
  let since: number | undefined;
  let pages = 0;
  for (let done = false; !done;) {
    await t.test(`page ${pages + 1}`, async (page) => {
      const calls = recorder(page, exit(0, JSON.stringify({ ok: true, write_sequence: 80, automation_mode: null, audit: after(since ?? 0) })));
      const text = await invokeAlone(READ, since === undefined ? { study, part: "audit" } : { study, part: "audit", since });
      assert.deepEqual(calls[0].args.slice(-2, -1), since === undefined ? ["--part=audit"] : [`--since=${since}`]);
      assert.ok(Buffer.byteLength(text) <= 8_000, `${Buffer.byteLength(text)} bytes`);
      const read = JSON.parse(text.split("\n")[1]);
      assert.ok(read.audit.length > 0);
      served.push(...read.audit);
      pages += 1;
      if (read.next_since === undefined) done = true;
      else {
        assert.equal(read.next_since, read.audit.at(-1).end_sequence);
        since = read.next_since;
      }
    });
  }
  assert.ok(pages > 1);
  assert.deepEqual(served, lines);  // every line once, in order: no gap and no overlap between pages
});

test("an audit page refuses a since that is not a Write sequence without starting the CLI", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t);
  for (const since of [-1, 2.5]) {
    assert.match(await invokeAlone(READ, { study, part: "audit", since }), /next_since of the previous page/);
  }
  assert.equal(calls.length, 0);
});

test("the audit read relays the decision authority and the guidance depth in force, with no line after the given since", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  recorder(t, exit(0, JSON.stringify({
    ok: true, schema_version: "journey/1", write_sequence: 4, automation_mode: null, decision_authority: "accompanied", guidance_depth: null, audit: [],
  })));
  const [, body] = (await invokeAlone(READ, { study, part: "audit", since: 4 })).split("\n");
  assert.deepEqual(JSON.parse(body), { write_sequence: 4, automation_mode: null, decision_authority: "accompanied", guidance_depth: null, audit: [] });
});
