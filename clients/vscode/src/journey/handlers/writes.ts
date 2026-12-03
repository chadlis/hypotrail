import { newRequestId, runCommand, type Outcome } from "../../bridge";

export type PanelWrite = "W4" | "W5" | "W7";

export function writeChart(root: string, study: string, sequence: number): Promise<Outcome> {
  return runCommand(root, [
    "explore", `--study=${study}`, "--analysis=target_summary", `--request-id=${newRequestId()}`,
    `--read-sequence=${sequence}`, "--json",
  ]);
}

export function writeDelivery(root: string, study: string, op: "W5" | "W7", out: string, sequence: number): Promise<Outcome> {
  return runCommand(root, [
    "report", `--study=${study}`, op === "W5" ? "--lesson" : "--handoff", `--out=${out}`,
    `--read-sequence=${sequence}`, "--json",
  ]);
}
