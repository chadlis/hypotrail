import * as path from "node:path";
import { COPIED, deliver, labelOf, template, type About } from "./ask";
import { studyKey, type LearnState, type Store } from "./localstore";
import type { AdvanceProgress, Outcome } from "../bridge";
import { protocol, type PanelMessage } from "./protocol";
import { chartEvidence } from "./chart-evidence";
import type { PanelWrite } from "./handlers/writes";

export function servesLegacyPanel(result: Outcome): boolean {
  if (result.outcome !== "refusal" || typeof result.error !== "object" || result.error === null) return false;
  return "code" in result.error && result.error.code === "UNSUPPORTED_CAPABILITY";
}

// The key of a Study in the panel's kept state is the learning store's: one folder written two ways gives one key.
export { studyKey };

// The receiver of the document's messages; `refresh()` reads again, as the watch of the write journal asks.
// Where the panel theme is kept: the extension's global state (spec 5.4), this panel only.
export const THEME_KEY = "hypotrail.panelTheme";
export type ThemeStore = { get(key: string): unknown; update(key: string, value: unknown): Thenable<void> | Promise<void> | void };
type View = "data" | "evidence" | "whatif";
export type JourneyOptions = {
  readView?: (view: View) => Promise<Outcome>;
  study?: string; themes?: ThemeStore; clipboard?: (text: string) => Thenable<void> | Promise<void>;
  openDelivery?: (receipt: string, fileName: string) => Promise<boolean>;
  write?: (operation: PanelWrite, revision: number) => Promise<Outcome | undefined>;
  // Records step 1's counted sample (`explore --analysis=data_card`) at the given Write sequence.
  recordSample?: (revision: number) => Promise<Outcome | undefined>;
  reviewer?: boolean;
  switchStudy?: () => Promise<void>;
  learningLayer?: boolean;
  store?: Store;
};
const THEMES = ["auto", "dark", "light"];
const VIEW_ERRORS: Record<View, string> = {
  data: "The Data preview could not be read.",
  evidence: "The Evidence could not be read.",
  whatif: "The What if? data could not be read.",
};

export type JourneyReceiver = ((message: unknown) => void) & {
  refresh(): Promise<void>; navigate(anchor: string): void; hidden(): void; setLearningLayer(enabled: boolean): void;
  progress(value: AdvanceProgress | null): void;
};


export function journeyReceiver(
  first: Outcome,
  read: (since?: number) => Promise<Outcome>,
  post: (message: PanelMessage) => void,
  { study, themes, clipboard, readView, openDelivery, write, recordSample, reviewer = false, switchStudy, learningLayer: layer, store: learnStore }: JourneyOptions = {},
): JourneyReceiver {
  let learningLayer = layer !== false;
  let ready = false;
  let result = first;
  // The anchor a link names, kept until the document says it reached it: a document made again receives it again.
  let anchor: string | undefined;
  let navigationSent = false;
  let previousSequence = sequenceOf(first);
  let reading: Promise<void> | null = null;
  let again = false;
  let writing = false;
  let sampleAsked = false;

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
          flushNavigation();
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
      let model = answer.object;
      if (view === "evidence" && result.outcome === "success") model = chartEvidence(answer.object, result.object);
      if (view === "whatif") model = answer.object.whatif as Record<string, unknown> ?? {};
      send("view_data", { view, revision, model });
      if (view === "data") void drawSample(answer.object, revision);
    } else {
      send("load_error", { view, message: VIEW_ERRORS[view], detail: "" });
    }
  }

  // Step 1's data card shows eight development rows drawn at random, target included: the old `hypotrail data` counted that
  // look when it showed the card (twin 01-discover_data). The panel records it once, the first time step 1 reads the Data
  // view without a sample; the CLI replays the same request instead of drawing a second time (#563, D23).
  async function drawSample(model: Record<string, unknown>, revision: number): Promise<void> {
    const current = (journey()?.steps as { current?: { step?: unknown } } | undefined)?.current?.step;
    if (sampleAsked || reviewer || !recordSample || model.sample !== null || current !== "discover_data") return;
    sampleAsked = true;
    try {
      const outcome = await recordSample(revision);
      if (outcome?.outcome === "success") await refresh();
    } catch {
      // The card keeps its dictionary without the rows; the chat can still ask for the look.
    }
  }

  async function runWrite(op: PanelWrite, revision: number): Promise<void> {
    if (reviewer) {
      send("outcome", { op, target: op, kind: "refused",
        refusal: { code: "REVIEWER_READ_ONLY", engineMessage: "Reviewer, read-only", human: "", reason: null, details: [] } });
      return;
    }
    const visibleSequence = sequenceOf(result);
    if (!write || writing || result.outcome !== "success" || visibleSequence === undefined || revision > visibleSequence) return;
    // A button from an older snapshot must receive the CLI's actual stale-sequence refusal.
    if (op === "W4" && revision === visibleSequence) {
      const steps = (result.object.steps as { list?: unknown } | undefined)?.list;
      if (!Array.isArray(steps) || !steps.some((step) => step?.step === "split" && step.state === "done")) {
        send("outcome", { op, target: op, kind: "refused",
          refusal: { code: "CHART_BEFORE_SPLIT", reason: null, human: "",
            engineMessage: "Another chart: after the split, on training rows only.", details: [] } });
        return;
      }
    }
    writing = true;
    send("busy", { busy: true, op, target: op });
    try {
      const outcome = await write(op, revision);
      if (outcome === undefined) return;
      if (outcome.outcome === "refusal") {
        const error = outcome.error as { code?: string; message?: string };
        send("outcome", { op, target: op, kind: "refused", exitCode: outcome.exit_code,
          refusal: { code: error.code ?? "", engineMessage: error.message ?? "", human: "", reason: null, details: [] } });
      } else if (outcome.outcome === "success") {
        send("outcome", { op, target: op, kind: "ok" });
        await refresh();
      } else {
        send("outcome", { op, target: op, kind: "failed", message: "The CLI gave no usable answer. Read the Study again." });
      }
    } catch {
      send("outcome", { op, target: op, kind: "failed", message: "The CLI gave no usable answer. Read the Study again." });
    } finally {
      writing = false;
      send("busy", { busy: false, op, target: op });
    }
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

  // A refused learn_set shows the person nothing: the extension host's log names the key alone, never a value, and the
  // panel gets the kept state back unchanged.
  function refused(key: unknown, store: Store): void {
    console.warn(`Hypotrail: a learn_set for ${String(key)} was refused; nothing was stored.`);
    learnState(store.state());
  }

  async function learnSet(message: PanelMessage): Promise<void> {
    const store = learnStore;
    if (!learningLayer || !store) return;
    const { key, id, value } = message as PanelMessage & { key: string; id: string; value?: unknown };
    if (key === "reset_predictions") return learnState(await store.resetPredictions());
    if (key === "prefs") return learnState(await store.setPrefs(value));
    if (!known(key, id, value)) return refused(key, store);
    if (key === "seen") {
      if (counted.has(id)) return learnState(store.state());
      counted.add(id);
      return learnState(await store.markSeen(id));
    }
    learnState(await store.setPrediction(id, value as string));
  }

  function initialize(): void {
    // The journey is the companion's last stage (spec 8: "v1 is the old v3").
    send("init", { stage: "v3", reviewer, learningLayer, chatInsert: false, task: "regression", language: "en", surface: protocol.PANEL_SURFACE,
      study: study === undefined ? undefined : studyKey(study), theme: theme(), canSwitch: switchStudy === undefined ? undefined : true,
      writesAvailable: write && !reviewer ? true : undefined });
  }

  function sendSavedLearningState(): void {
    if (learningLayer && learnStore) learnState(learnStore.state());
  }

  function setLearningLayer(enabled: boolean): void {
    if (learningLayer === enabled) return;
    learningLayer = enabled;
    if (!ready) return;
    initialize();
    sendSavedLearningState();
  }

  const receive = (value: unknown): void => {
    const message = protocol.validateIncoming(value);
    if (message?.type === "ready") {
      ready = true;
      navigationSent = false;
      initialize();
      sendSavedLearningState();
      snapshot();
      flushNavigation();
    } else if (message?.type === "navigated") {
      if (message.anchor === anchor) anchor = undefined;
    } else if (message?.type === "load" && (message.view === "data" || message.view === "evidence" || message.view === "whatif")) {
      void loadView(message.view);
    } else if (message?.type === "learn_set") {
      // The store refuses what its schema or its limits do not take: nothing is stored.
      learnSet(message).catch(() => { if (learnStore) refused(message.key, learnStore); });
    } else if (message?.type === "refresh") {
      void refresh();
    } else if (message?.type === "run_panel_write") {
      void runWrite(message.op as PanelWrite, message.revision as number);
    } else if (message?.type === "switch_study" && !writing) {
      void switchStudy?.();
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
    } else if (message?.type === "open_delivery" && openDelivery && result.outcome === "success") {
      const { receipt, fileName } = message;
      if (typeof receipt !== "string" || typeof fileName !== "string") return;
      const shown = result.object.deliverables;
      if (!Array.isArray(shown) || !shown.some((item) => item?.locator === receipt
          && Array.isArray(item.files) && item.files.some((file: unknown) =>
            typeof file === "object" && file !== null && "name" in file && file.name === fileName))) return;
      const current = result;
      const unavailable = () => {
        if (result === current) send("notice", { text: "The verified delivery file is unavailable.", politeness: "assertive" });
      };
      void openDelivery(receipt, fileName).then((opened) => { if (!opened) unavailable(); }, unavailable);
    } else if (message?.type === "set_theme") {
      void themes?.update(THEME_KEY, message.theme === "auto" ? undefined : message.theme);
    }
  };
  // The chat's planned work as it runs (#589); the read that follows each write draws its result.
  function progress(value: AdvanceProgress | null): void {
    if (value === null) {
      send("progress", { running: false });
      return;
    }
    send("progress", { running: true, index: value.index, total: value.total, stepN: value.stepN, stepsTotal: value.stepsTotal,
      stepName: value.stepName, command: value.command });
  }

  return Object.assign(receive, { refresh, navigate, hidden: () => { ready = false; }, setLearningLayer, progress });
}
