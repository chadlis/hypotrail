// What the tests of the learning parts share: the 18 kept reads of the walk, and a page of the real document that received a
// state through the real host receiver, with the learning parts mounted in it.
import type { TestContext } from "node:test";
import * as fs from "node:fs";
import * as path from "node:path";
import type { Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import { renderHtml } from "../src/journey/html";
import type { PanelMessage } from "../src/journey/protocol";
import { openDocument } from "./chrome";
import { KEPT_READS, keptState, type JourneyState } from "./parity-harness";

const ROOT = path.join(__dirname, "..", "..", "..", "..");
const CONTENT = path.join(ROOT, "src", "hypotrail", "ml", "tabular", "journey");

// The Track's whole glossary, each entry's cited example unfilled.
export const CATALOG: Record<string, Record<string, any>> = JSON.parse(fs.readFileSync(path.join(CONTENT, "glossary.json"), "utf8")).data.terms;
// The Track's predictions (learn.json), each reveal a template the core fills.
export const LEARN: { predictions: Record<string, any>[] } = JSON.parse(fs.readFileSync(path.join(CONTENT, "learn.json"), "utf8")).data;

// The names of the 18 kept states of the walk, in their order.
export const STATES: string[] = fs.readdirSync(KEPT_READS).filter((name) => name.endsWith(".journey.out"))
  .map((name) => name.slice(0, -".journey.out".length)).sort();

// The terms of GLOSSARY.md, as tests/test_glossary.py reads them.
export function glossaryTerms(): string[] {
  const text = fs.readFileSync(path.join(ROOT, "GLOSSARY.md"), "utf8");
  return [...text.matchAll(/^\*\*(.+?)\*\*:\s*$/gm)].map((match) => match[1]);
}

// A kept read of the walk, with an optional change made for one test.
export function learningState(name: string, change: (state: JourneyState) => void = () => {}): JourneyState {
  const state = structuredClone(keptState(name));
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
// own posts are kept in `window.posted`, each webview state it keeps in `window.kept`; `deliver` sends further host messages. `mountLearn()` in the page draws a part of the
// page as a view would: a "Now" section whose copy marks each term of the map, then "Tools" with the "My notions" drawer, open.
// With `mount: false` the page stays as the document's own views drew it (the page view's Tools block and Now).
export async function learnPage(t: TestContext, address: string, state: JourneyState, options: { learningLayer?: boolean; width?: number; mount?: boolean } = {}): Promise<LearnPage> {
  const page = await openDocument(t, address, renderHtml(), options.width ?? 600, 1000, `
    window.posted = [];
    window.kept = [];
    window.acquireVsCodeApi = () => ({ postMessage: (message) => window.posted.push(message), getState() {}, setState(value) { window.kept.push(JSON.stringify(value)); } });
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

