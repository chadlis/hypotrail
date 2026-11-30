// What the tests of the learning parts share (T35, T36): the 18 synthetic states with the learning data a read serves, and a page
// of the real document that received a state through the real host receiver, with the learning parts mounted in it.
import type { TestContext } from "node:test";
import * as fs from "node:fs";
import * as path from "node:path";
import type { Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import { renderHtml } from "../src/journey/html";
import type { PanelMessage } from "../src/journey/protocol";
import { openDocument } from "./chrome";
import { syntheticState, type DomRecord, type JourneyState } from "./parity-harness";

const ROOT = path.join(__dirname, "..", "..", "..", "..");
const CONTENT = path.join(ROOT, "src", "hypotrail", "ml", "tabular", "journey");
const SYNTHETIC = path.join(ROOT, "tests", "fixtures", "parity", "synthetic");

const content = (kind: string) => JSON.parse(fs.readFileSync(path.join(CONTENT, `${kind}.json`), "utf8")).data;
// The Track's glossary as the core serves it today (`journey --part=all`): every entry, its cited example unfilled.
export const CATALOG: Record<string, Record<string, unknown>> = content("glossary").terms;
export const LEARN: { predictions: Record<string, any>[] } = content("learn");
const STEPS: Record<string, Record<string, string>> = content("steps").steps;

// The names of the 18 states of the reference (tests/fixtures/parity/synthetic/manifest.json).
export const STATES: string[] = JSON.parse(fs.readFileSync(path.join(SYNTHETIC, "manifest.json"), "utf8")).states.map((entry: { state: string }) => entry.state);

// The terms of GLOSSARY.md, as tests/test_glossary.py reads them.
export function glossaryTerms(): string[] {
  const text = fs.readFileSync(path.join(ROOT, "GLOSSARY.md"), "utf8");
  return [...text.matchAll(/^\*\*(.+?)\*\*:\s*$/gm)].map((match) => match[1]);
}

// A synthetic state with the learning data its read would serve, for building only (the synthetic states carry none): the
// glossary entries of the terms its texts use, here the concept term (steps.json `concept`) of each step done or current, in the
// order of the steps; and, at a pause, `explain` as the core composes it at step 1 (ml/tabular/journey.py): the concept's term and
// definition, then the step's context, method and interpretation. T19b's kept reads replace these.
export function learningState(name: string, change: (state: JourneyState) => void = () => {}): JourneyState {
  const state = structuredClone(syntheticState(name));
  const reached = state.steps.list.filter((step: any) => step.state !== "upcoming").map((step: any) => step.step);
  const glossary: Record<string, unknown> = {};
  for (const step of reached) {
    const id = STEPS[step]?.concept;
    if (id && CATALOG[id]) glossary[id] = CATALOG[id];
  }
  state.glossary = glossary;
  const waiting = state.pause?.position?.step_id;
  const term = waiting && STEPS[waiting]?.concept ? CATALOG[STEPS[waiting].concept] as Record<string, string> : undefined;
  if (state.pause && term) {
    state.pause.explain = [term.term, term.definition, ...["context", "method", "interpretation"].map((key) => STEPS[waiting][key])];
  }
  change(state);
  return state;
}

// The projection T01 applied to the twin (as test/parity-harness.ts), of the subtree under `selector`.
export const project = (selector = "#app") => `(() => {
  const identity = ["data-anchor", "data-block", "data-chart", "data-question", "data-frame"];
  const top = document.querySelector(${JSON.stringify(selector)});
  if (!top) return [];
  return [top, ...top.querySelectorAll("*")].map((element) => {
    const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
    return {
      tag: element.localName,
      classes: [...element.classList],
      data,
      values: Object.fromEntries(identity.filter((name) => data.includes(name)).map((name) => [name, element.getAttribute(name)])),
      text: [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.nodeValue).join(""),
    };
  });
})()`;

export type LearnPage = { evaluate: (expression: string) => Promise<any>; sent: PanelMessage[]; deliver: (messages: unknown[]) => Promise<void> };

// The real document, given a state through the real host receiver (`init`, then `snapshot`), as the harness renders it. The page's
// own posts are kept in `window.posted`; `deliver` sends further host messages. `mountLearn()` in the page draws a part of the
// page as a view would: a "Now" section whose copy marks each term of the map, then "Tools" with the "My notions" drawer, open.
// With `mount: false` the page stays as the document's own views drew it (the page view's Tools block and Now).
export async function learnPage(t: TestContext, address: string, state: JourneyState, options: { learningLayer?: boolean; width?: number; mount?: boolean } = {}): Promise<LearnPage> {
  const page = await openDocument(t, address, renderHtml(), options.width ?? 600, 1000, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({ postMessage: (message) => window.posted.push(message), getState() {}, setState() {} });
  `);
  const evaluate = async (expression: string): Promise<any> => {
    const answer = await page.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (answer.exceptionDetails) throw new Error(`${expression}: ${answer.exceptionDetails.exception?.description ?? answer.exceptionDetails.text}`);
    return answer.result.value;
  };
  const outcome: Outcome = { outcome: "success", object: state };
  const sent: PanelMessage[] = [];
  const receive = journeyReceiver(outcome, async () => outcome, (message) => sent.push(message), { learningLayer: options.learningLayer });
  const deliver = async (messages: unknown[]) => {
    await evaluate(`(${JSON.stringify(messages)}).forEach((data) => window.dispatchEvent(new MessageEvent("message", { data })))`);
  };
  for (const message of await evaluate("window.posted")) receive(message);
  await deliver(sent);
  if (options.mount === false) return { evaluate, sent, deliver };
  await evaluate(`(() => {
    const HT = Hypotrail;
    const ctx = { el: HT.el, atLeast: () => true, send: (message) => { const valid = HT.protocol.validateIncoming(HT.protocol.envelope(message.type, (({ type, ...rest }) => rest)(message))); if (valid) window.posted.push(valid); return Boolean(valid); }, rerender: () => window.mountLearn() };
    window.learnCtx = ctx;
    window.mountLearn = () => {
      const marks = Object.keys(HT.terms.MAP).flatMap((id) => [HT.terms.mark(id.replace(/_/g, " "), id), " · "]);
      document.getElementById("app").replaceChildren(
        HT.el("section", { "data-block": "now" }, [HT.el("h2", { text: "Now" }), HT.el("p", { "data-copy": "marks" }, ["The copy marks ", ...marks, "and goes on."])]),
        HT.el("section", { "data-block": "tools" }, [HT.el("h2", { text: "Tools" }),
          HT.el("details", { open: true, "data-anchor": "tools:notions" }, [HT.el("summary", { text: "My notions" }), HT.parts.learn.notions(ctx)])]),
      );
    };
    window.mountLearn();
  })()`);
  return { evaluate, sent, deliver };
}

export const ids = (records: DomRecord[], name: string) => records.filter((record) => record.data.includes(name));
