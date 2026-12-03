import assert from "node:assert/strict";
import { test } from "node:test";
import type { Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import { protocol } from "../src/journey/protocol";

test("the panel opens only a file named by a receipt in its current Study read", async () => {
  const locator = "a".repeat(64);
  const read: Outcome = { outcome: "success", object: { schema_version: "journey/1", write_sequence: 4, deliverables: [
    { locator, files: [{ name: "lesson.html", sha256: "b".repeat(64) }] },
  ] } };
  const calls: string[][] = [];
  const receive = journeyReceiver(read, async () => read, () => {}, {
    openDelivery: async (receipt: string, name: string) => { calls.push([receipt, name]); return true; },
  } as never);

  receive(protocol.envelope("open_delivery", { receipt: "c".repeat(64), fileName: "lesson.html" }));
  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "../lesson.html" }));
  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "other.html" }));
  assert.deepEqual(calls, []);

  receive(protocol.envelope("open_delivery", { receipt: locator, fileName: "lesson.html" }));
  assert.deepEqual(calls, [[locator, "lesson.html"]]);
});
