type Fields = Record<string, Field>;

type Field = {
  check?: (value: unknown) => boolean;
  fields?: Fields;
  optional?: true;
  nullable?: true;
};

export type PanelMessage = Record<string, unknown> & { v: 2; type: string };

// Keep the factory self-contained. The host uses its instance directly and the document
// runs the same compiled factory, so an accepted message has one definition in both places.
export function protocolFactory() {
  const VERSION = 2;
  const PANEL_SURFACE = "panel";
  const ANCHOR = /^(now|todo:(execution|deliverables|checks|sources|integrity|reopened)|path|path:[a-z][a-z0-9_]*(\/[^\u0000-\u001f\u007f]+)?|tools:(data|whatif|notions|deliverables|how))$/;
  const VIEWS = ["summary", "decisions", "eda", "evidence", "whatif", "explain", "check", "session_report", "data", "scenario", "trials", "azureml"];
  const WRITE_OPS = ["W4", "W5", "W7", "W8"];
  const NAV_KINDS = ["result", "decision", "proposal", "step", "limit", "execution", "term"];

  const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === "object" && !Array.isArray(value);
  const text = (min = 0, max = Infinity, form?: RegExp): Field => ({
    check: (value) => typeof value === "string" && value.length >= min && value.length <= max && (form === undefined || form.test(value)),
  });
  const integer = (min = -Infinity): Field => ({ check: (value) => typeof value === "number" && Number.isSafeInteger(value) && value >= min });
  const oneOf = (...values: string[]): Field => ({ check: (value) => typeof value === "string" && values.includes(value) });
  const nested = (fields: Fields): Field => ({ fields });
  const list = (fields: Field): Field => ({ check: (value) => Array.isArray(value) && value.every((item) => fieldMatches(fields, item)) });
  const optional = (field: Field): Field => ({ ...field, optional: true });
  const nullable = (field: Field): Field => ({ ...field, nullable: true });
  const boolean: Field = { check: (value) => typeof value === "boolean" };
  const model: Field = { check: object };
  const view = oneOf(...VIEWS);
  const resultId = text(64, 64, /^[0-9a-f]{64}$/);
  const currency = optional(text(1, 64, /^[0-9a-f]+$/));
  const revision = integer(0);

  const schema: Record<"incoming" | "outgoing", Record<string, Fields>> = {
    incoming: {
      ready: {},
      navigated: { anchor: text(1, 200, ANCHOR) },
      refresh: {},
      load: { view, resultId: optional(resultId), since: optional(revision) },
      ask_agent: {
        about: nested({ kind: oneOf(...NAV_KINDS), id: text(1, 100) }),
        question: text(0, 2000),
        mode: oneOf("copy", "insert"),
      },
      open_artifact: {
        artifact: oneOf("report", "notebook", "editable", "workbench"),
        resultId: optional(resultId),
        line: optional(integer(1)),
      },
      open_delivery: { receipt: resultId, fileName: text(1, 255, /^(?!\.{1,2}$)[^/\\\u0000]+$/) },
      run_panel_write: { op: oneOf("W4", "W5", "W7"), revision },
      switch_study: {},
      learn_set: { key: oneOf("seen", "prediction", "prefs", "reset_predictions"), id: text(1, 100, /^[a-z0-9_.:-]+$/), value: optional({}) },
      set_theme: { theme: oneOf("auto", "dark", "light") },
      set_language: { language: oneOf("auto", "en") },
    },
    outgoing: {
      init: {
        stage: oneOf("v0", "v1", "v2", "v3"), reviewer: boolean, learningLayer: boolean, chatInsert: boolean,
        canSwitch: optional(boolean),
        writesAvailable: optional(boolean),
        task: nullable(oneOf("binary", "regression")), study: optional(text(16, 16, /^[0-9a-f]{16}$/)),
        language: optional(oneOf("auto", "en")), panelContract: optional(integer(1)), surface: optional(oneOf(PANEL_SURFACE, "whatif")), theme: optional(oneOf("auto", "dark", "light")),
        marimo: optional(nested({ kernel: nullable(text()), notebook: nullable(text()), editable: optional(nullable(text())), workbench: optional(nullable(text())) })),
      },
      snapshot: { revision, currency, model },
      view_data: { view, revision, currency, model, resultId: optional(resultId) },
      load_error: { view: nullable(view), message: text(), detail: text() },
      busy: { busy: boolean, op: oneOf(...WRITE_OPS, "read"), target: optional(nullable(text())) },
      // The chat's planned work while it runs (#589): command `index` of `total` of the step; `running: false` clears it.
      progress: {
        running: boolean, index: optional(integer(1)), total: optional(integer(1)), stepN: optional(nullable(integer(1))),
        stepsTotal: optional(nullable(integer(1))), stepName: optional(nullable(text())), command: optional(text()),
      },
      outcome: {
        op: oneOf(...WRITE_OPS), kind: oneOf("ok", "ok_with_problems", "not_promoted", "refused", "failed", "invalid", "cancelled"),
        target: optional(nullable(text())), revision: optional(nullable(revision)), exitCode: optional(nullable(integer())), message: optional(text()),
        refusal: optional(nested({ code: text(), reason: nullable(text()), engineMessage: text(), human: text(), details: list(text()) })),
        recorded: optional(nested({
          userWords: optional(nullable(text())), channel: optional(nullable(text())), decisionId: optional(nullable(text())), proposalId: optional(nullable(text())),
          slot: optional(nullable(text())), status: optional(nullable(text())), out: optional(nullable(text())),
          files: optional(list(nested({ path: text(), bytes: revision }))), warnings: optional(list(text())),
        })),
        artifacts: optional(list(nested({ name: text(), status: text(), message: text() }))),
      },
      learn_state: { prefs: model, seen: model, predictions: model },
      navigate: { anchor: text(1, 200, ANCHOR), kind: optional(oneOf(...NAV_KINDS)), id: optional(text(1, 100)) },
      notice: { text: text(), politeness: oneOf("polite", "assertive"), copied: optional(text(1, 120)) },
    },
  };

  function fieldMatches(field: Field, value: unknown): boolean {
    if (value === null) return field.nullable === true;
    if (field.fields !== undefined) return object(value) && fieldsMatch(field.fields, value);
    return field.check?.(value) ?? true;
  }

  function fieldsMatch(fields: Fields, value: Record<string, unknown>): boolean {
    return Object.keys(value).every((key) => Object.hasOwn(fields, key))
      && Object.entries(fields).every(([key, spec]) => {
        const present = Object.hasOwn(value, key) && value[key] !== undefined;
        return present ? fieldMatches(spec, value[key]) : spec.optional === true;
      });
  }

  function validCombination(type: string, value: Record<string, unknown>): boolean {
    if (type === "load") return (value.resultId === undefined || value.view === "evidence") && (value.since === undefined || value.view === "summary");
    if (type === "open_artifact") {
      return (value.resultId === undefined || value.artifact !== "workbench")
        && (value.line === undefined || (value.resultId === undefined && value.artifact !== "report"));
    }
    if (type === "learn_set") {
      if (value.key === "prediction") return fieldMatches(text(1, 40, /^[a-z0-9_]+$/), value.value);
      if (value.key === "prefs") return object(value.value) && fieldsMatch({ hideCards: optional(boolean) }, value.value);
      return value.value === undefined;
    }
    return true;
  }

  function validate(direction: "incoming" | "outgoing", value: unknown): PanelMessage | null {
    if (!object(value) || value.v !== VERSION || typeof value.type !== "string") return null;
    const { v, type, ...fields } = value;
    const table = schema[direction];
    if (!Object.hasOwn(table, type) || !fieldsMatch(table[type], fields) || !validCombination(type, fields)) return null;
    try {
      return JSON.parse(JSON.stringify({ v, type, ...fields })) as PanelMessage;
    } catch {
      return null;
    }
  }

  return {
    VERSION,
    PANEL_SURFACE,
    envelope: (type: string, fields: Record<string, unknown> = {}) => ({ ...fields, v: VERSION, type }),
    validateIncoming: (value: unknown) => validate("incoming", value),
    validateOutgoing: (value: unknown) => validate("outgoing", value),
  };
}

export const protocol = protocolFactory();
