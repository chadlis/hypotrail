import { newRequestId, publishJourneyDelivery, runCommand, type Outcome } from "../../bridge";

export type PanelWrite = "W4" | "W5" | "W7";

export function writeChart(root: string, study: string, sequence: number): Promise<Outcome> {
  return runCommand(root, [
    "explore", `--study=${study}`, "--analysis=target_summary", `--request-id=${newRequestId()}`,
    `--read-sequence=${sequence}`, "--json",
  ]);
}

// Step 1's sample: one request ID per Study and Write sequence, so a second panel replays the first one's look.
export function writeSample(root: string, study: string, sequence: number): Promise<Outcome> {
  return runCommand(root, [
    "explore", `--study=${study}`, "--analysis=data_card", `--request-id=panel-data-card-${sequence}`,
    `--read-sequence=${sequence}`, "--json",
  ]);
}

export function writeDelivery(root: string, study: string, op: "W5" | "W7", out: string, sequence: number): Promise<Outcome> {
  return publishJourneyDelivery(root, study, op === "W5" ? "lesson" : "handoff", out, sequence);
}
