import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { answerJourney, recordDecision } from "../src/bridge";
import { exit, recorder } from "./recorder";

// The checkout that holds this extension's folder, as `checkoutRoot` gives it: the tests run from `clients/vscode/out/test/`.
const CHECKOUT = path.resolve(__dirname, "..", "..", "..", "..");
const EXTENSION = path.join(CHECKOUT, "clients", "vscode");

const env = (call: { options: Record<string, unknown> }) => call.options.env as NodeJS.ProcessEnv;

test("each command the extension starts declares its client, its version and its guide's digest, and passes on no model name", async (t) => {
  process.env.HYPOTRAIL_AGENT_MODEL = "a model name the environment held";
  t.after(() => { delete process.env.HYPOTRAIL_AGENT_MODEL; });
  const calls = recorder(t, exit(0, "{}"), exit(0, "{}"));
  await answerJourney(CHECKOUT, "/work/study", { pauseId: "discover_data", optionId: "continue", requestId: "r", readSequence: 2 });
  await recordDecision(CHECKOUT, "/work/study", {
    question: "Q?", option: "o", author: "human", cited_ids: ["a"], request_id: "r-2", read_sequence: 2,
  });
  const version = JSON.parse(fs.readFileSync(path.join(EXTENSION, "package.json"), "utf8")).version;
  const digest = createHash("sha256").update(fs.readFileSync(path.join(EXTENSION, "hypotrail-guide.agent.md"))).digest("hex");
  assert.equal(calls.length, 2);
  for (const call of calls) {
    assert.equal(env(call).HYPOTRAIL_AGENT_CLIENT, "vscode");
    assert.equal(env(call).HYPOTRAIL_AGENT_VERSION, version);
    assert.equal(env(call).HYPOTRAIL_AGENT_GUIDE_SHA256, digest);
    assert.equal(env(call).HYPOTRAIL_AGENT_MODEL, undefined);
  }
});

test("a version or a guide the extension cannot read is not declared, never made up", async (t) => {
  const calls = recorder(t, exit(0, "{}"));
  await answerJourney("/no/such/checkout", "/work/study", { pauseId: "discover_data", optionId: "continue", requestId: "r", readSequence: 2 });
  assert.equal(env(calls[0]).HYPOTRAIL_AGENT_CLIENT, "vscode");
  assert.equal(env(calls[0]).HYPOTRAIL_AGENT_VERSION, undefined);
  assert.equal(env(calls[0]).HYPOTRAIL_AGENT_GUIDE_SHA256, undefined);
});
