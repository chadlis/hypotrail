import * as path from "node:path";
import { createHash } from "node:crypto";
import { COPIED, deliver, labelOf, template, type About } from "./ask";
import type { Outcome } from "../bridge";
import { protocol, type PanelMessage } from "./protocol";
import { chartEvidence } from "./chart-evidence";

export function servesLegacyPanel(result: Outcome): boolean {
  if (result.outcome !== "refusal" || typeof result.error !== "object" || result.error === null) return false;
  return "code" in result.error && result.error.code === "UNSUPPORTED_CAPABILITY";
}

// The key of a Study in the panel's kept state: the first 16 hexadecimal characters of the SHA-256 of its absolute path.
export function studyKey(study: string): string {
  return createHash("sha256").update(study).digest("hex").slice(0, 16);
}

// The receiver of the document's messages; `refresh()` reads again, as the watch of the write journal asks.
// Where the panel theme is kept: the extension's global state (spec 5.4), this panel only.
export const THEME_KEY = "hypotrail.panelTheme";
export type ThemeStore = { get(key: string): unknown; update(key: string, value: unknown): Thenable<void> | Promise<void> | void };
type View = "data" | "evidence";
export type JourneyOptions = { readView?: (view: View) => Promise<Outcome>; study?: string; themes?: ThemeStore; clipboard?: (text: string) => Thenable<void> | Promise<void> };
const THEMES = ["auto", "dark", "light"];

export type JourneyReceiver = ((message: unknown) => void) & { refresh(): Promise<void> };

export function journeyReceiver(
  first: Outcome,
  read: (since?: number) => Promise<Outcome>,
  post: (message: PanelMessage) => void,
  { study, themes, clipboard, readView }: JourneyOptions = {},
): JourneyReceiver {
  let result = first;
  let previousSequence = sequenceOf(first);
  let reading: Promise<void> | null = null;
  let again = false;

  function theme(): string {
    const kept = themes?.get(THEME_KEY);
    return typeof kept === "string" && THEMES.includes(kept) ? kept : "auto";
  }

  function send(type: string, fields: Record<string, unknown>): void {
    const message = protocol.validateOutgoing(protocol.envelope(type, fields));
    if (message) post(message);
  }

  function sequenceOf(outcome: Outcome): number | undefined {
    if (outcome.outcome !== "success" || outcome.object.schema_version !== "journey/1") return undefined;
    const sequence = outcome.object.write_sequence;
    return typeof sequence === "number" && Number.isSafeInteger(sequence) && sequence >= 0 ? sequence : undefined;
  }

  function snapshot(): void {
    if (result.outcome === "success" && result.object.schema_version === "journey/1") {
      // The old message's revision is the counter the person saw; in this Study it is the Write sequence (G-2).
      const sequence = sequenceOf(result) ?? 0;
      // The page names the Study by its folder, as the companion's snapshot did (`study`, its absolute path).
      const model = study === undefined ? result.object : { ...result.object, study };
      send("snapshot", { revision: sequence, model });
    } else {
      send("load_error", { view: null, message: "The panel could not read the study.", detail: "" });
    }
  }

  // A read from the CLI; a refresh asked while one runs is coalesced into one more read (the companion's controller).
  function refresh(): Promise<void> {
    if (reading) {
      again = true;
      return reading;
    }
    reading = (async () => {
      try {
        do {
          again = false;
          try {
            result = await read(previousSequence);
            previousSequence = sequenceOf(result) ?? previousSequence;
          } catch {
            result = { outcome: "no_answer", cause: "not_started", exit_code: null };
          }
          snapshot();
        } while (again);
      } finally {
        reading = null;
      }
    })();
    return reading;
  }

  async function loadView(view: View): Promise<void> {
    const revision = sequenceOf(result);
    if (revision === undefined || !readView) return;
    let answer: Outcome | undefined;
    try {
      answer = await readView(view);
    } catch {
      // Report a read failure only if this is still the active snapshot.
    }
    if (revision !== sequenceOf(result)) return;
    if (answer?.outcome === "success" && sequenceOf(answer) === revision) {
      const model = view === "evidence" && result.outcome === "success" ? chartEvidence(answer.object, result.object) : answer.object;
      send("view_data", { view, revision, model });
    } else {
      send("load_error", { view, message: view === "data" ? "The Data preview could not be read." : "The Evidence could not be read.", detail: "" });
    }
  }

  const receive = (value: unknown): void => {
    const message = protocol.validateIncoming(value);
    if (message?.type === "ready") {
      // The journey is the companion's last stage (spec 8: "v1 is the old v3").
      send("init", { stage: "v3", reviewer: false, learningLayer: true, chatInsert: false, task: "regression", language: "en", surface: protocol.PANEL_SURFACE,
        study: study === undefined ? undefined : studyKey(study), theme: theme() });
      snapshot();
    } else if (message?.type === "load" && (message.view === "data" || message.view === "evidence")) {
      void loadView(message.view);
    } else if (message?.type === "refresh") {
      void refresh();
    } else if (message?.type === "ask_agent" && message.mode === "copy") {
      const read = result.outcome === "success" ? result.object : {};
      const about = message.about as About;
      const sequence = sequenceOf(result);
      const text = template({ folder: path.basename(study ?? ""), sequence, about, label: labelOf(about, read), question: String(message.question ?? "") });
      void deliver(text, clipboard).then((notice) => {
        if (sequence === sequenceOf(result)) send("notice", {
          text: notice, politeness: "polite", copied: notice === COPIED ? `${about.kind}:${about.id}` : undefined,
        });
      });
    } else if (message?.type === "set_theme") {
      void themes?.update(THEME_KEY, message.theme === "auto" ? undefined : message.theme);
    }
  };
  return Object.assign(receive, { refresh });
}
