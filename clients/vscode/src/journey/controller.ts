import * as path from "node:path";
import { createHash } from "node:crypto";
import { COPIED, deliver, labelOf, template, type About } from "./ask";
import type { LearnState, Store } from "./localstore";
import type { Outcome } from "../bridge";
import { protocol, type PanelMessage } from "./protocol";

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
// `learningLayer` is the setting `hypotrail.learningLayer` (spec 5.5), told to the document in `init`; with it off, the glossary
// hovers, the concept cards and the predictions are absent. `store` is the learning layer's local store of this Study
// (src/journey/localstore.ts), the only place a `learn_set` goes: never the CLI, the chat or the Study (spec 5.6).
export type JourneyOptions = { study?: string; themes?: ThemeStore; clipboard?: (text: string) => Thenable<void> | Promise<void>; learningLayer?: boolean; store?: Store; readView?: (view: "whatif" | "data") => Promise<Outcome> };
const THEMES = ["auto", "dark", "light"];

export type JourneyReceiver = ((message: unknown) => void) & { refresh(): Promise<void>; navigate(anchor: string): void; hidden(): void };

const LEARNING_UNKNOWN = "The learning layer does not know that item. Nothing was stored.";

export function journeyReceiver(
  first: Outcome,
  read: (since?: number) => Promise<Outcome>,
  post: (message: PanelMessage) => void,
  { study, themes, clipboard, learningLayer: layer, store: learnStore, readView }: JourneyOptions = {},
): JourneyReceiver {
  const learningLayer = layer !== false;
  let result = first;
  let ready = false;
  let anchor: string | undefined;
  let navigationSent = false;
  let previousSequence = sequenceOf(first);
  let reading: Promise<void> | null = null;
  let again = false;

  function theme(): string {
    const kept = themes?.get(THEME_KEY);
    return typeof kept === "string" && THEMES.includes(kept) ? kept : "auto";
  }
  // Cards counted in this panel session: a card counts once per session.
  const counted = new Set<string>();

  function send(type: string, fields: Record<string, unknown>): void {
    const message = protocol.validateOutgoing(protocol.envelope(type, fields));
    if (message) post(message);
  }

  function sequenceOf(outcome: Outcome): number | undefined {
    if (outcome.outcome !== "success" || outcome.object.schema_version !== "journey/1") return undefined;
    const sequence = outcome.object.write_sequence;
    return typeof sequence === "number" && Number.isSafeInteger(sequence) && sequence >= 0 ? sequence : undefined;
  }

  function flushNavigation(): void {
    if (!ready || navigationSent || !anchor || sequenceOf(result) === undefined) return;
    navigationSent = true;
    send("navigate", { anchor });
  }

  function navigate(target: string): void {
    if (!protocol.validateOutgoing(protocol.envelope("navigate", { anchor: target }))) return;
    anchor = target;
    navigationSent = false;
    flushNavigation();
  }

  function snapshot(): void {
    if (result.outcome === "success" && result.object.schema_version === "journey/1") {
      // The old message's revision is the counter the person saw; in this Study it is the Write sequence (G-2).
      const sequence = sequenceOf(result) ?? 0;
      // The page names the Study by its folder, as the companion's snapshot did (`study`, its absolute path).
      const model = study === undefined ? result.object : { ...result.object, study };
      send("snapshot", { revision: sequence, model });
      flushNavigation();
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

  function learnState(state: LearnState): void {
    send("learn_state", { prefs: state.prefs, seen: state.seen, predictions: state.predictions });
  }

  /** The journey last read, when it is one: `seen` and `prediction` must name an item of its own lists, never free text. */
  function journey(): Record<string, any> | null {
    return result.outcome === "success" && result.object.schema_version === "journey/1" ? result.object : null;
  }

  function known(key: string, id: string, value: unknown): boolean {
    const read = journey();
    if (!read) return false;
    if (key === "seen") {
      const parts = id.split(":");
      if (parts.length !== 2) return false;
      const [scope, name] = parts;
      if (scope === "term") return Boolean(read.glossary) && Object.hasOwn(read.glossary, name);
      return scope === "regression" && (read.steps?.list ?? []).some((step: any) => step.step === name);
    }
    const question = (Array.isArray(read.predictions) ? read.predictions : []).find((q: any) => q && q.id === id);
    return Boolean(question) && (question.choices ?? []).some((choice: any) => choice && choice.id === value);
  }

  async function learnSet(message: PanelMessage): Promise<void> {
    const store = learnStore;
    if (!learningLayer || !store) return;
    const { key, id, value } = message as PanelMessage & { key: string; id: string; value?: unknown };
    if (key === "reset_predictions") return learnState(await store.resetPredictions());
    if (key === "prefs") return learnState(await store.setPrefs(value));
    if (!known(key, id, value)) {
      send("notice", { politeness: "polite", text: LEARNING_UNKNOWN });
      return;
    }
    if (key === "seen") {
      if (counted.has(id)) return learnState(store.state());
      counted.add(id);
      return learnState(await store.markSeen(id));
    }
    learnState(await store.setPrediction(id, value as string));
  }

  async function loadView(view: "whatif" | "data"): Promise<void> {
    const revision = sequenceOf(result);
    if (revision === undefined || !readView) return;
    const answer = await readView(view);
    if (revision !== sequenceOf(result)) return;
    if (answer.outcome === "success" && answer.object.write_sequence === revision) {
      send("view_data", { view, revision, model: view === "whatif" ? answer.object.whatif ?? {} : answer.object });
    } else {
      send("load_error", { view, message: "The requested view could not be read.", detail: "" });
    }
  }

  const receive = (value: unknown): void => {
    const message = protocol.validateIncoming(value);
    if (message?.type === "ready") {
      ready = true;
      navigationSent = false;
      // The journey is the companion's last stage (spec 8: "v1 is the old v3").
      send("init", { stage: "v3", reviewer: false, learningLayer, chatInsert: false, task: "regression", language: "en", surface: protocol.PANEL_SURFACE,
        study: study === undefined ? undefined : studyKey(study), theme: theme() });
      snapshot();
      if (learningLayer && learnStore) learnState(learnStore.state());
    } else if (message?.type === "navigated") {
      if (message.anchor === anchor) anchor = undefined;
    } else if (message?.type === "learn_set") {
      // The store refuses what its schema or its limits do not take: nothing is stored, and the person is told so.
      learnSet(message).catch(() => send("notice", { politeness: "polite", text: LEARNING_UNKNOWN }));
    } else if (message?.type === "load" && (message.view === "whatif" || message.view === "data")) {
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
  return Object.assign(receive, { refresh, navigate, hidden: () => { ready = false; } });
}
