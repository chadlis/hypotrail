import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import * as fs from "node:fs";
import { Writable } from "node:stream";
import { test, type TestContext } from "node:test";
import { FIRST, invokeAlone, toolOf, workspace } from "./tools-harness";

const TOOL = "hypotrail_check_text";
const DRAFT = "  The MAE is 9,876 mpg.\r\n--not-a-flag 🔢";
const WORDS = "  My limit is 6,123 mpg.\r\n--not-an-argument 🚲";
const FINDINGS = [{ code: "untraceable_number", number: "9,876", message: "That number is untraceable." }];

function record(t: TestContext, error?: string) {
  const calls: { args: string[]; text?: Buffer; env?: NodeJS.ProcessEnv }[] = [];
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], options: { env?: NodeJS.ProcessEnv },
    callback: (fault: unknown, stdout: string, stderr: string) => void) => {
    const call: (typeof calls)[number] = { args, env: options.env };
    calls.push(call);
    const chunks: Buffer[] = [];
    const stdin = new Writable({
      write(chunk: Buffer, _encoding, done) {
        chunks.push(chunk);
        done();
      },
    });
    stdin.once("finish", () => {
      call.text = Buffer.concat(chunks);
      if (error) {
        stdin.emit("error", Object.assign(new Error("pipe closed"), { code: "EPIPE" }));
        callback(Object.assign(new Error("refused"), { code: 2 }), JSON.stringify({ ok: false, error: { code: error, message: DRAFT } }), "");
      } else {
        callback(null, JSON.stringify({ ok: true, clean: false, findings: FINDINGS, debug: WORDS }), "");
      }
    });
    return { stdin };
  });
  return calls;
}

test("checks exactly one command with the whole draft on standard input and needs no confirmation", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = record(t);
  assert.equal(toolOf(TOOL).prepareInvocation, undefined);
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, { study, text: DRAFT, arguments: ["--live"], command: "report" })), { findings: FINDINGS });
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].args, [...FIRST, "numbers", "check", `--study=${study}`, "--text=-", "--json"]);
  assert.deepEqual(calls[0].text, Buffer.from(DRAFT));
});

for (const refusal of [undefined, "RANKING_HELD_OUT_REFUSED"]) {
  test(`the exact draft and person's words go only through standard input on ${refusal ? "refusal" : "success"}`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = record(t, refusal);
    const result = await invokeAlone(TOOL, { study, text: DRAFT, user_text: WORDS });
    assert.equal(calls.length, 1);
    const call = calls[0];
    assert.deepEqual(call.args, [...FIRST, "numbers", "check", `--study=${study}`, "--text=-", "--user-text-stdin", "--json"]);
    assert.deepEqual(JSON.parse(call.text?.toString("utf8") ?? ""), { text: DRAFT, user_text: WORDS });
    assert.ok(Object.values(call.env ?? {}).every((value) => !value?.includes(DRAFT) && !value?.includes(WORDS)));
    assert.deepEqual(fs.readdirSync(study), ["study.json"]);
    assert.equal(result.includes(DRAFT), false);
    assert.equal(result.includes(WORDS), false);
    if (refusal) assert.match(result, new RegExp(refusal));
    else assert.deepEqual(JSON.parse(result), { findings: FINDINGS });
  });
}

test("validation refuses a missing Study or mistyped text before starting the CLI", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = record(t);
  assert.match(await invokeAlone(TOOL, { study: "outside", text: DRAFT }), /STUDY_NOT_FOUND/);
  assert.match(await invokeAlone(TOOL, { study, text: 12 }), /ARGUMENTS_NOT_VALID/);
  assert.match(await invokeAlone(TOOL, { study, text: DRAFT, user_text: true }), /ARGUMENTS_NOT_VALID/);
  assert.equal(calls.length, 0);
});
