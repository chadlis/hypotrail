// The chart tests of the journey panel (T32, T33a, T33b) on top of the shared parity harness (`parity-harness.ts`): the
// twin's screens, the chart span and the three-check comparison are the harness's. What this file adds is what the
// harness cannot give yet: a synthetic chart state of the English twin (the old panel's step card and registered values,
// which the harness's journey/1 states leave out, see its contract note, section 4, point 4), and the journey document
// opened in Chrome with a step-card context built from that state, one question's section projected as the harness projects
// a page.
//
// The context keeps the old panel's shape (`snapshot`, `data("evidence").model.values`, `components.cited`, `fold`,
// `format`), because the chart kinds are ported unchanged. Two of its members are not ported in this ticket's files: the
// cited-number element (`values-table.js`, T31), the lazy fold and the page's pass that names focusable elements (`core.js`,
// T26b). The harness carries them, copied from the
// old panel, until those tickets land them in the document.
import type { TestContext } from "node:test";
import * as fs from "node:fs";
import * as path from "node:path";
import { renderHtml } from "../src/journey/html";
import { opened, startChrome, CHROME, type Evaluate } from "./chrome";
import { CHARTS, IDENTITY, compare, region, twin, value, type DomRecord, type Difference } from "./parity-harness";

export type Projected = DomRecord;
export type ChartState = Record<string, any>;

const STATES = path.join(__dirname, "../../test/journey-charts");

export function fixture(screen: string): { current: Projected[]; review: Projected[] } {
  return twin(screen);
}

// The harness's three checks; an empty list is a match.
export function differences(build: Projected[], reference: Projected[]): Difference[] {
  return compare(build, reference);
}

export function state(name: string): ChartState {
  return JSON.parse(fs.readFileSync(path.join(STATES, `${name}.twin.json`), "utf8"));
}

// The elements of one chart, the harness's chart span, at the nth chart of that kind.
export function chartSlice(elements: Projected[], kind: string, nth = 0): Projected[] {
  const starts = elements.flatMap((element, index) => (element.values["data-chart"] === kind ? [index] : []));
  const start = starts[nth];
  if (start === undefined) throw new Error(`The fixture has no chart ${kind} (${nth})`);
  return region(elements.slice(start), { from: value("data-chart", kind), until: CHARTS.until });
}

// Each element of the fixture that matches, with the `count` elements that follow it.
export function matching(elements: Projected[], test: (element: Projected) => boolean, count = 0): Projected[][] {
  return elements.flatMap((element, index) => (test(element) ? [elements.slice(index, index + 1 + count)] : []));
}

// The page-side helpers: the projection of capture-dom.js, the context of a chart state, and one question's chart section.
const PAGE = `
window.ChartHarness = (() => {
  const HT = Hypotrail;
  const VALUED = ${JSON.stringify(IDENTITY)};
  // The harness's projection (parity-harness.ts PROJECT), from a given root instead of #app.
  function project(root) {
    return [root, ...root.querySelectorAll("*")].map((element) => {
      const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
      return {
        tag: element.localName,
        classes: Array.from(element.classList),
        data,
        values: Object.fromEntries(data.filter((name) => VALUED.includes(name)).map((name) => [name, element.getAttribute(name)])),
        text: Array.from(element.childNodes).filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.nodeValue).join(""),
      };
    });
  }
  // values-table.js:20-26 at 4ef4925.
  function cited(text, c) {
    const rid = String(c.resultId || "");
    return HT.el("data", { value: c.value === null || c.value === undefined ? "" : String(c.value), "data-result-id": rid,
      "data-path": String(c.path || ""), "data-value": c.value === null || c.value === undefined ? null : String(c.value),
      title: "Source · " + rid.slice(0, 6) + " · " + (c.path || ""), text });
  }
  // core.js:296-305 at 4ef4925, with every fold at its default.
  function fold(open) {
    return (id, { summary, open: dflt = false, className = "", attrs = {}, summaryAttrs = {} }, content) => {
      const opened = open.includes(id) || dflt;
      const node = HT.el("details", { className, "data-fold-id": id, "data-fold-default": dflt ? "open" : "closed",
        "data-lazy": typeof content === "function" ? "true" : null, open: opened ? true : null, ...attrs }, [
        HT.el("summary", { "data-focus-id": "fold:" + id, ...summaryAttrs }, Array.isArray(summary) ? summary : [summary]),
      ]);
      if (opened && typeof content === "function") node.append(content());
      else if (content && typeof content !== "function") node.append(content);
      return node;
    };
  }
  function context(chartState, open = []) {
    return {
      snapshot: { ...chartState.snapshot, nextAction: chartState.nextAction },
      format: HT.format,
      language: () => "en",
      want() {},
      data: (view) => (view === "evidence" ? { model: { values: chartState.values } } : null),
      components: { ...HT.components, cited },
      fold: fold(open),
    };
  }
  // views/stepcard.js:141-163 at 4ef4925, without the head, the reading and the "How to read it" and "Watch out" folds.
  function section(chartState, question, open = []) {
    const ctx = context(chartState, open);
    const card = chartState.card;
    const pending = HT.components.stepStatusLine(ctx, question, { now: { kind: chartState.running ? "run" : "pause" } });
    if (pending) return [pending];
    return [
      HT.el("div", { className: "sc-chart", "data-chart": question.chart || "none" }, HT.components.stepChart(ctx, question, card)),
      HT.components.stepOtherCharts(ctx, question, card, "sc-now-" + card.step + "-" + question.id),
    ].filter(Boolean);
  }
  // core.js:329-338 and 357-365 at 4ef4925: the page's pass over a rendered tree, tables as cards and focus ids.
  function pagePass(node) {
    for (const table of node.querySelectorAll("table")) {
      if (table.closest("[data-scroll-ok]")) continue;
      const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
      table.classList.add("ht-cardable");
      for (const row of table.querySelectorAll("tbody tr")) {
        [...row.children].forEach((cell, i) => { if (heads[i] !== undefined) cell.setAttribute("data-label", heads[i]); });
      }
    }
    const owner = (n) => {
      const a = n.parentElement && n.parentElement.closest("[data-fold-id], [data-anchor], [data-block], [data-drawer]");
      return a ? (a.getAttribute("data-fold-id") || a.getAttribute("data-anchor") || a.getAttribute("data-block") || a.getAttribute("data-drawer")) : "page";
    };
    const ranks = {};
    const FOCUSABLE = 'button, summary, select, input, textarea, [tabindex="0"], [tabindex="-1"][data-anchor]';
    for (const n of node.querySelectorAll(FOCUSABLE)) {
      if (n.hasAttribute("data-focus-id")) continue;
      const key = owner(n) + "~" + n.tagName.toLowerCase();
      ranks[key] = (ranks[key] || 0) + 1;
      n.setAttribute("data-focus-id", key + ranks[key]);
    }
  }
  function render(nodes) {
    const host = document.createElement("div");
    document.body.append(host);
    host.append(...nodes);
    pagePass(host);
    const out = nodes.flatMap((node) => project(node));
    host.remove();
    return out;
  }
  return { project, context, section, render };
})();
`;

// The journey document opened at a width, with the harness installed; undefined when Chrome cannot start.
export async function chartPage(t: TestContext, width = 420): Promise<Evaluate> {
  if (!fs.existsSync(CHROME)) throw new Error("The journey chart checks require Chrome.");
  const address = await startChrome(t);
  if (!address) throw new Error("Chrome must start for the journey chart checks.");
  const evaluate = await opened(t, address, renderHtml(), width, 900);
  await evaluate(PAGE);
  return evaluate;
}

// The projected elements of one question's chart section, rendered from a chart state.
export async function section(evaluate: Evaluate, chartState: ChartState, questionId: string, open: string[] = []): Promise<Projected[]> {
  return evaluate(`(() => {
    const chartState = ${JSON.stringify(chartState)};
    const question = chartState.card.questions.find((q) => q.id === ${JSON.stringify(questionId)});
    return ChartHarness.render(ChartHarness.section(chartState, question, ${JSON.stringify(open)}));
  })()`);
}
