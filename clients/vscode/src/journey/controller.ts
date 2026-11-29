import type { Outcome } from "../bridge";
import { protocol, type PanelMessage } from "./protocol";

export type JourneyRead = (root: string, study: string, part: "pause") => Promise<Outcome>;

export function servesLegacyPanel(result: Outcome): boolean {
  if (result.outcome !== "refusal" || typeof result.error !== "object" || result.error === null) return false;
  return "code" in result.error && result.error.code === "UNSUPPORTED_CAPABILITY";
}

export function journeyReceiver(
  first: Outcome,
  read: () => Promise<Outcome>,
  post: (message: PanelMessage) => void,
): (message: unknown) => void {
  let result = first;
  let reading = false;

  function send(type: string, fields: Record<string, unknown>): void {
    const message = protocol.validateOutgoing(protocol.envelope(type, fields));
    if (message) post(message);
  }

  function snapshot(): void {
    if (result.outcome === "success" && result.object.schema_version === "journey/1") {
      // The journey object supplies its Write sequence. The old message's numeric revision
      // is zero until the reader exposes a revision number.
      send("snapshot", { revision: 0, model: result.object });
    } else {
      send("load_error", { view: null, message: "The panel could not read the study.", detail: "" });
    }
  }

  async function refresh(): Promise<void> {
    if (reading) return;
    reading = true;
    try {
      result = await read();
      snapshot();
    } finally {
      reading = false;
    }
  }

  return (value) => {
    const message = protocol.validateIncoming(value);
    if (message?.type === "ready") {
      send("init", { stage: "v0", reviewer: false, learningLayer: true, chatInsert: false, task: "regression", language: "en", surface: protocol.PANEL_SURFACE });
      snapshot();
    } else if (message?.type === "refresh") {
      void refresh();
    }
  };
}
