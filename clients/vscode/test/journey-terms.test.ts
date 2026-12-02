// T35: the glossary hovers and "My notions" (spec 5.5). The real document receives each of the 18 states through the real host
// receiver; a view-like mount marks every term of the copy's map and opens the "My notions" drawer. Acceptance (spec 6.5): each
// marked term of the 18 states has an entry; each `hypotrail_term` is a term of GLOSSARY.md; with the learning layer off no hover
// exists and the DOM outside them is unchanged.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import { openStudyRoute } from "../src/panel";
import { renderHtml } from "../src/journey/html";
import { CHROME, startChrome } from "./chrome";
import { excluding, hasClass, value, type DomRecord } from "./parity-harness";
import { CATALOG, STATES, glossaryTerms, learnPage, learningState, project } from "./journey-learn";
import { keptObject, panelOf, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import * as stub from "./vscode-stub";

// The map's ids that only a binary (scoring) study's glossary holds (spec 5.2: left out of a regression Track, listed here).
const BINARY_ONLY = ["base_rate", "class_imbalance"];

async function chrome(t: TestContext): Promise<string> {
  assert.ok(fs.existsSync(CHROME), "The learning parts' check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the learning parts' check.");
  return address;
}

const marked = `[...document.querySelectorAll("[data-term]")].map((node) => node.getAttribute("data-term"))`;
const plain = `[...document.querySelectorAll("[data-term-text]")].map((node) => node.getAttribute("data-term-text"))`;
const notions = `[...document.querySelectorAll("[data-notion]")].map((node) => node.getAttribute("data-notion"))`;

test("each marked term of the 18 states has an entry of the state's glossary, and My notions lists the notions met so far", async (t) => {
  const address = await chrome(t);
  assert.equal(STATES.length, 18);
  for (const id of Object.keys(CATALOG)) assert.ok(typeof CATALOG[id].term === "string" && typeof CATALOG[id].definition === "string", id);
  const map: string[] = Object.keys(JSON.parse(await (await learnPage(t, address, learningState(STATES[0]))).evaluate("JSON.stringify(Hypotrail.terms.MAP)")));
  assert.deepEqual(map.filter((id) => !(id in CATALOG)), BINARY_ONLY, "every other id of the copy's map is a glossary id of the Track");
  let all = 0;
  for (const name of STATES) {
    const state = learningState(name);
    const page = await learnPage(t, address, state);
    const terms: string[] = await page.evaluate(marked);
    all += terms.length;
    for (const id of terms) assert.ok(Object.hasOwn(state.glossary, id), `${name}: ${id} is marked without an entry`);
    for (const id of await page.evaluate(plain)) assert.ok(!Object.hasOwn(state.glossary, id), `${name}: ${id} has an entry and is not marked`);
    assert.deepEqual(await page.evaluate(notions), Object.keys(state.glossary), name);
    const list: DomRecord[] = await page.evaluate(project("[data-learning-layer]"));
    assert.deepEqual(list.slice(0, 2).map((record) => [record.tag, record.classes, record.text]), [
      ["div", ["ht-drawer-body"], ""],
      ["p", ["ht-faint"], "The notions met so far, with their definition and your study's example. At the end, it is a sheet to keep."],
    ], name);
  }
  assert.ok(all > 0, "some term is marked across the states");
  // A notion names its term first, then its definition; an example the core has not filled is not shown.
  const page = await learnPage(t, address, learningState("04-split-pause"));
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll("[data-notion] > p:first-child")].map((p) => p.textContent)`),
    ["development_rows", "prediction_time", "feature_availability", "cross_validation"].map((id) => `${CATALOG[id].term}: ${CATALOG[id].definition}`));
  assert.equal(await page.evaluate(`document.querySelectorAll("[data-notion] [data-here]").length`), 0);
  // An entry without a term and a definition is neither a notion nor a hover.
  const malformed = await learnPage(t, address, learningState("04-split-pause", (s) => { s.glossary.mae = { term: { text: "MAE" } }; }));
  assert.ok(!(await malformed.evaluate(notions)).includes("mae"));
  assert.ok(!(await malformed.evaluate(marked)).includes("mae"));
});

test("a hover shows the term, its definition, the Study's filled example and the Hypotrail term, on hover and on focus", async (t) => {
  const address = await chrome(t);
  const terms = glossaryTerms();
  assert.ok(terms.includes("Partition") && terms.includes("Exposure"), "GLOSSARY.md's terms are read");
  for (const [id, entry] of Object.entries(CATALOG)) {
    if (entry.hypotrail_term !== undefined) assert.ok(terms.includes(String(entry.hypotrail_term)), `${id}: ${String(entry.hypotrail_term)}`);
  }
  const state = learningState("05-error_metric-pause", (s) => {
    s.glossary.validation_partition = { ...CATALOG.validation_partition,
      cited_example: [{ text: "Here " }, { text: "80", value: 80, path: "n_rows", record_id: "r", format: "int" }, { text: " rows are held apart." }],
      hypotrail_term: "Partition" };
    s.glossary.exposure = CATALOG.exposure;
  });
  assert.ok(terms.includes(state.glossary.validation_partition.hypotrail_term));
  const page = await learnPage(t, address, state);
  const hover = (event: string, id: string) => page.evaluate(`(() => {
    const term = document.querySelector('[data-term="${id}"]');
    ${event === "focus" ? "term.focus();" : `term.dispatchEvent(new MouseEvent("${event}"));`}
    const tip = document.getElementById(term.getAttribute("aria-describedby"));
    return tip && { role: tip.getAttribute("role"), next: term.nextElementSibling === tip,
      parts: [...tip.querySelectorAll("strong, p")].map((node) => [node.localName, node.textContent]) };
  })()`);
  const shown = await hover("mouseenter", "validation_partition");
  assert.deepEqual(shown, { role: "tooltip", next: true, parts: [
    ["strong", "Validation set"],
    ["p", CATALOG.validation_partition.definition],
    ["p", "In your study: Here 80 rows are held apart."],
    ["p", "In Hypotrail: Partition"],
  ] });
  await page.evaluate(`document.querySelector('[data-term="validation_partition"]').dispatchEvent(new MouseEvent("mouseleave"))`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[role="tooltip"]').length`), 0);
  assert.deepEqual(await hover("focus", "exposure"), { role: "tooltip", next: true, parts: [["strong", "Data exposure"], ["p", CATALOG.exposure.definition]] });
  await page.evaluate(`document.querySelector('[data-term="exposure"]').dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }))`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[role="tooltip"]').length`), 0);
  // The marked word is a button that keeps its text; the hover holds no markup from the study.
  assert.deepEqual(await page.evaluate(`(() => { const b = document.querySelector('[data-term="exposure"]'); return [b.localName, b.type, b.className, b.textContent]; })()`),
    ["button", "button", "ht-term", "exposure"]);
});

test("the concept card of the step that waits, folded after its second sighting, and Hide concept cards", async (t) => {
  const address = await chrome(t);
  const page = await learnPage(t, address, learningState("02-prediction_time-pause"));
  const card: DomRecord[] = await page.evaluate(project("[data-concept-card]"));
  assert.deepEqual(card.slice(0, 5).map((record) => [record.tag, record.classes.join("."), record.text]), [
    ["article", "card.ht-concept", ""],
    ["p", "ht-tag", "Concept card, not a decision"],
    ["h3", "", ""],
    ["button", "ht-term", "Prediction time"],
    ["p", "ht-concept-definition", CATALOG.prediction_time.definition],
  ]);
  assert.equal(card[5].text, "Step: Define the prediction moment");
  assert.equal(await page.evaluate(`document.querySelector("[data-concept-card]").getAttribute("data-concept-card")`), "regression:prediction_time");

  // A card already seen twice on this computer is a "Show the concept" line; pressed, it opens with "Collapse".
  await page.deliver([{ v: 2, type: "learn_state", prefs: { hideCards: false }, seen: { "regression:prediction_time": 2 }, predictions: {} }]);
  await page.evaluate("window.mountLearn()");
  assert.equal(await page.evaluate(`document.querySelector("[data-concept-card-link] button").textContent`), "Show the concept: Prediction time");
  await page.evaluate(`document.querySelector("[data-concept-card-link] button").click()`);
  assert.equal(await page.evaluate(`[...document.querySelectorAll("[data-concept-card] button.ht-link")].map((b) => b.textContent).join()`), "Collapse");

  // "Hide concept cards" asks the host to keep the preference; the host's answer hides them.
  await page.evaluate(`document.querySelector("[data-hide-cards]").click()`);
  assert.deepEqual((await page.evaluate("window.posted")).at(-1), { v: 2, type: "learn_set", key: "prefs", id: "prefs", value: { hideCards: true } });
  await page.deliver([{ v: 2, type: "learn_state", prefs: { hideCards: true }, seen: {}, predictions: {} }]);
  await page.evaluate("window.mountLearn()");
  assert.equal(await page.evaluate(`document.querySelectorAll("[data-concept-card]").length`), 0);
  assert.deepEqual(await page.evaluate(`[document.querySelector("[data-cards-hidden]").textContent, document.querySelector("[data-hide-cards]").textContent]`),
    ["Concept cards are hidden. They stay hidden on this computer until you show them again.", "Show concept cards"]);

  // At the end no step waits: no card.
  const done = await learnPage(t, address, learningState("18-done"));
  assert.equal(await done.evaluate(`document.querySelectorAll("[data-concept-card]").length`), 0);
});

test("with the learning layer off no hover exists and the DOM outside them is unchanged", async (t) => {
  const address = await chrome(t);
  const marks = { from: (record: DomRecord) => hasClass("ht-term")(record) || record.data.includes("data-term-text"), until: () => true };
  const layer = { from: value("data-learning-layer"), until: () => false };
  for (const name of ["01-discover_data", "09-train_eda-run", "18-done"]) {
    const state = learningState(name);
    const on = await learnPage(t, address, state);
    const off = await learnPage(t, address, state, { learningLayer: false });
    assert.equal(off.sent.find((message) => message.type === "init")!.learningLayer, false);
    assert.equal(await off.evaluate(`document.querySelectorAll(".ht-term, [data-term], [role='tooltip'], [aria-describedby], [data-learning-layer], [data-concept-card]").length`), 0, name);
    await off.evaluate(`[...document.querySelectorAll("[data-term-text]")].forEach((node) => { node.dispatchEvent(new MouseEvent("mouseenter")); node.focus(); })`);
    assert.equal(await off.evaluate(`document.querySelectorAll("[role='tooltip']").length`), 0, name);
    const outside = async (page: typeof on) => excluding(await page.evaluate(project()), [marks, layer]);
    assert.deepEqual(await outside(off), await outside(on), name);
  }
});

test("the setting hypotrail.learningLayer reaches the document's init, and the document carries the learning scripts in order", async (t) => {
  const document = renderHtml("a".repeat(32));
  // The companion's order (lib/html.js): the copy, then terms, then the views.
  const order = ["/* copy/learn.js */", "/* terms.js */", "/* views/learn.js */", "/* learn.css */"].map((name) => document.indexOf(name));
  assert.ok(order.every((index) => index > 0));
  assert.ok(document.indexOf("/* core.js */") < order[0] && order[0] < order[1] && order[1] < order[2]);
  for (const [setting, expected] of [[undefined, true], [false, false], [true, true]] as const) {
    const [study] = workspace(t, ["auto_mpg"]);
    if (setting !== undefined) stub.state.settings["hypotrail.learningLayer"] = setting;
    recorder(t, success(keptObject("status-success")), success(learningState("01-discover_data")));
    await openStudyRoute({ study });
    await settle();
    const panel = panelOf();
    panel.send({ v: 2, type: "ready" });
    assert.equal((panel.updates[0] as { type: string; learningLayer: boolean }).learningLayer, expected, String(setting));
  }
});

test("the page view's Tools block holds My notions, which lists the notions met so far once opened, and is absent with the layer off", async (t) => {
  const address = await chrome(t);
  const state = learningState("04-split-pause");
  const page = await learnPage(t, address, state, { mount: false });
  const until = (on: { evaluate: (expression: string) => Promise<any> }, expression: string) => on.evaluate(`new Promise((resolve) => { let n = 0; const tick = () => { const v = ${expression}; if (v || ++n > 100) resolve(v); else setTimeout(tick, 20); }; tick(); })`);
  assert.equal(await until(page, `document.querySelector("[data-block=tools] [data-drawer=notions] > summary")?.textContent`), "My notions");
  assert.deepEqual(await page.evaluate(notions), [], "a closed drawer reads nothing");
  await page.evaluate(`document.querySelector("[data-drawer=notions] > summary").click()`);
  assert.ok(await until(page, `document.querySelectorAll("[data-drawer=notions] [data-notion]").length > 0`));
  assert.deepEqual(await page.evaluate(notions), Object.keys(state.glossary));
  const off = await learnPage(t, address, state, { mount: false, learningLayer: false });
  assert.ok(await until(off, `document.querySelector("[data-block=tools]") !== null`));
  assert.equal(await off.evaluate(`document.querySelectorAll("[data-drawer=notions]").length`), 0);
});
