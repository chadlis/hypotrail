import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";
import { journeyReceiver, type JourneyOptions } from "../src/journey/controller";
import { type PanelMessage } from "../src/journey/protocol";
import { type Outcome } from "../src/bridge";

const study: Outcome = {
  outcome: "success",
  object: { ok: true, schema_version: "journey/1", write_sequence: 8, steps: { list: [{ step: "split", state: "done" }] } },
};

for (const op of ["W4", "W5", "W7"]) {
  test(`the panel routes ${op} with the shown Write sequence and relays the CLI refusal unchanged`, async () => {
    const calls: unknown[] = [];
    const messages: PanelMessage[] = [];
    const text = "the Study was written to after the write sequence read (7): it is at 8; nothing was written (read it again)";
    const options = {
      study: "/workspace/study",
      write: async (operation: string, revision: number): Promise<Outcome> => {
        calls.push([operation, revision]);
        return { outcome: "refusal", exit_code: 6, error: { code: "STUDY_CHANGED", message: text, stage: "sequence", details: {} } };
      },
    } as JourneyOptions;
    const receiver = journeyReceiver(study, async () => study, (message) => messages.push(message), options);
    receiver({ v: 2, type: "run_panel_write", op, revision: 7 });
    await setImmediate();
    assert.deepEqual(calls, [[op, 7]]);
    const outcome = messages.find((message) => message.type === "outcome");
    assert.equal(outcome?.op, op);
    assert.equal(outcome?.kind, "refused");
    assert.equal((outcome?.refusal as { engineMessage?: string } | undefined)?.engineMessage, text);
  });
}
