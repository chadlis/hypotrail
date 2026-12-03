import assert from "node:assert/strict";
import * as path from "node:path";
import { checkoutRoot, readJourney, type Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import { writeChart, writeDelivery, type PanelWrite } from "../src/journey/handlers/writes";
import { type PanelMessage } from "../src/journey/protocol";

const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));
const [, , study, destination, deliveryOnly] = process.argv;

async function dispatch(first: Outcome, op: PanelWrite, revision: number, out: string): Promise<PanelMessage> {
  const read = () => readJourney(ROOT, study, "all");
  return new Promise((resolve, reject) => {
    let result: PanelMessage | undefined;
    const timer = setTimeout(() => reject(new Error(`No outcome from ${op}`)), 150_000);
    const receiver = journeyReceiver(first, read, (message) => {
      if (message.type === "outcome") result = message;
      if (message.type === "busy" && message.busy === false) {
        clearTimeout(timer);
        if (result === undefined) reject(new Error(`No result for ${op}`));
        else resolve(result);
      }
    }, {
      study,
      write: (operation, sequence) => operation === "W4"
        ? writeChart(ROOT, study, sequence)
        : writeDelivery(ROOT, study, operation, out, sequence),
    });
    receiver({ v: 2, type: "run_panel_write", op, revision });
  });
}

async function main(): Promise<void> {
  const results = [];
  for (const [op, fileName] of [["W4", "unused"], ["W5", "lesson.html"], ["W7", "handoff"]] as const) {
    if (deliveryOnly === "delivery-only" && op === "W4") continue;
    const before = await readJourney(ROOT, study, "all");
    assert.equal(before.outcome, "success");
    const sequence = Number(before.object.write_sequence);
    const success = await dispatch(before, op, sequence, path.join(destination, fileName));
    const refusal = await dispatch(before, op, sequence, path.join(destination, `stale-${fileName}`));
    results.push({ sequence, success, refusal });
  }
  process.stdout.write(JSON.stringify(results));
}

void main().catch((error: unknown) => {
  process.stderr.write(String(error));
  process.exitCode = 1;
});
