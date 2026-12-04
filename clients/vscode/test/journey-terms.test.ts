// The glossary hovers and "My notions". The real document receives each of the 18 kept reads of the walk through the real
// host receiver. Some tests mount a view-like part that marks every term of the copy's map and opens the "My notions" drawer.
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

// The map's ids that only a binary (scoring) study's glossary holds: a regression Track leaves them out.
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
const until = (on: { evaluate: (expression: string) => Promise<any> }, expression: string) => on.evaluate(`new Promise((resolve) => { let n = 0; const tick = () => { const v = ${expression}; if (v || ++n > 100) resolve(v); else setTimeout(tick, 20); }; tick(); })`);

test("each marked term of the 18 states has an entry of the state's glossary, and My notions lists the served notions", async (t) => {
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
    // On the real document, with My notions open, every marked term has an entry too.
    const real = await learnPage(t, address, state, { mount: false });
    await until(real, `document.querySelector("[data-drawer=notions] > summary")`);
    await real.evaluate(`document.querySelector("[data-drawer=notions] > summary").click()`);
    assert.ok(await until(real, `document.querySelector("[data-drawer=notions] [data-learning-layer]") !== null`), name);
    for (const id of await real.evaluate(marked)) assert.ok(Object.hasOwn(state.glossary, id), `${name}: ${id} is marked on the page without an entry`);
  }
  assert.ok(all > 0, "some term is marked across the states");
  // A notion names its term first, then its definition; an example the core has not filled is not shown.
  const split = learningState("04-split-pause");
  const page = await learnPage(t, address, split);
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll("[data-notion] > p:first-child")].map((p) => p.textContent)`),
    Object.values(split.glossary).map((entry: any) => `${entry.term}: ${entry.definition}`));
  assert.ok(Object.values(split.glossary).every((entry: any) => entry.cited_example === null));
  assert.equal(await page.evaluate(`document.querySelectorAll("[data-notion] [data-here]").length`), 0);
  // An entry without a term and a definition is neither a notion nor a hover.
  const malformed = await learnPage(t, address, learningState("04-split-pause", (s) => { s.glossary.mae = { term: { text: "MAE" } }; }));
  assert.ok(!(await malformed.evaluate(notions)).includes("mae"));
  assert.ok(!(await malformed.evaluate(marked)).includes("mae"));
});

// The kept reads that serve a filled cited example: the model choice and the conclusion.
const EXAMPLES = ["13-model_choice-run", "14-model_choice-pause", "17-conclusion-pause"];
const shownText = (example: { text: string }[]) => example.map((segment) => segment.text).join("");

test("My notions names each term first, then what it means in this Study, with the Study's cited example", async (t) => {
  const address = await chrome(t);
  let examples = 0;
  for (const name of EXAMPLES) {
    const state = learningState(name);
    const page = await learnPage(t, address, state);
    for (const [id, entry] of Object.entries(state.glossary as Record<string, any>)) {
      const notion = await page.evaluate(`(() => {
        const item = document.querySelector('[data-notion="${id}"]');
        const parts = [...item.children];
        const here = item.querySelector('[data-here]');
        return { first: [parts[0].firstElementChild.localName, parts[0].firstElementChild.textContent, parts[0].textContent],
          order: parts.map((part) => part.hasAttribute('data-here') ? 'here' : 'term'),
          here: here && here.textContent,
          cited: here ? [...here.querySelectorAll('data')].map((data) => [data.textContent, data.dataset.path, data.dataset.resultId]) : [] };
      })()`);
      assert.deepEqual(notion.first, ["dfn", entry.term, `${entry.term}: ${entry.definition}`], `${name} ${id}`);
      if (!entry.cited_example) {
        assert.deepEqual([notion.order, notion.here], [["term"], null], `${name} ${id}`);
        continue;
      }
      examples += 1;
      assert.deepEqual(notion.order, ["term", "here"], `${name} ${id}: the term comes first`);
      assert.equal(notion.here, `In your study: ${shownText(entry.cited_example)}`, `${name} ${id}`);
      assert.deepEqual(notion.cited, entry.cited_example.filter((segment: any) => segment.record_id)
        .map((segment: any) => [segment.text, segment.path, segment.record_id]), `${name} ${id}: each figure keeps its source`);
    }
  }
  assert.ok(examples >= 3, "the kept reads serve filled examples");
});

// No twin source holds the open "My notions" body: the reference's drawers are closed and drawn lazily. This pins the body's
// markup as ported from the companion's views/learn.js, so a change to it is a visible decision.
test("the My notions body keeps its ported markup", async (t) => {
  const address = await chrome(t);
  const page = await learnPage(t, address, learningState("14-model_choice-pause"));
  const list: DomRecord[] = await page.evaluate(project("[data-learning-layer]"));
  const shape = (record: DomRecord) => [record.tag, record.classes.join("."), record.data.join(",")].join(" ");
  assert.deepEqual(list.slice(0, 10).map(shape), [
    "div ht-drawer-body data-learning-layer",
    "p ht-faint ",
    "ol ht-notions-list data-my-notions",
    "li  data-notion",
    "p  ",
    "dfn  ",
    "p ht-here data-here",
    "b  ",
    "data  data-path,data-result-id,data-value",
    "data  data-path,data-result-id,data-value",
  ]);
  assert.equal(await page.evaluate(`document.querySelector("[data-my-notions]").dataset.myNotions`),
    String(Object.keys(learningState("14-model_choice-pause").glossary).length));
  const afterList = list.findIndex((record) => record.tag === "h3");
  assert.deepEqual([list[afterList].text, ...list.slice(3, afterList).map((record) => record.tag).filter((tag) => !["li", "p", "dfn", "b", "data"].includes(tag))],
    ["Concept cards"], "a notion holds only its term, its definition and its example");
});

test("each hypotrail_term of the glossary and of the 18 kept reads is a term of GLOSSARY.md", () => {
  const terms = glossaryTerms();
  assert.ok(terms.includes("Partition") && terms.includes("Exposure"), "GLOSSARY.md's terms are read");
  const named: [string, unknown][] = Object.entries(CATALOG).map(([id, entry]) => [`glossary.json ${id}`, entry.hypotrail_term]);
  for (const name of STATES) {
    for (const [id, entry] of Object.entries(learningState(name).glossary as Record<string, any>)) named.push([`${name} ${id}`, entry.hypotrail_term]);
  }
  const served = named.filter(([, term]) => term !== undefined && term !== null);
  assert.ok(served.length > 0, "some entry names a Hypotrail term");
  for (const [where, term] of served) assert.ok(terms.includes(String(term)), `${where}: ${String(term)}`);
});

test("a hover shows the term, its definition, the Study's filled example and the Hypotrail term, on hover and on focus", async (t) => {
  const address = await chrome(t);
  const state = learningState("05-error_metric-pause", (s) => {
    s.glossary.validation_partition = { ...CATALOG.validation_partition,
      cited_example: [{ text: "Here " }, { text: "80", value: 80, path: "n_rows", record_id: "r", format: "int" }, { text: " rows are held apart." }],
      hypotrail_term: "Partition" };
  });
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
  const citation = await page.evaluate(`(() => {
    const data = document.querySelector('[role=tooltip] data');
    return data && [data.textContent, data.dataset.resultId, data.dataset.path];
  })()`);
  assert.deepEqual(citation, ["80", "r", "n_rows"]);
  await page.evaluate(`document.querySelector('[data-term="validation_partition"]').dispatchEvent(new MouseEvent("mouseleave"))`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[role="tooltip"]').length`), 0);
  assert.deepEqual(await hover("focus", "exposure"), { role: "tooltip", next: true, parts: [
    ["strong", "Data exposure"], ["p", CATALOG.exposure.definition], ["p", "In Hypotrail: Exposure"]] });
  await page.evaluate(`document.querySelector('[data-term="exposure"]').dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }))`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[role="tooltip"]').length`), 0);
  // The marked word is a button that keeps its text; the hover holds no markup from the study.
  assert.deepEqual(await page.evaluate(`(() => { const b = document.querySelector('[data-term="exposure"]'); return [b.localName, b.type, b.className, b.textContent]; })()`),
    ["button", "button", "ht-term", "exposure"]);
});

test("the concept card of the step that waits reads the pause's explanation, folded after its second sighting, and Hide concept cards", async (t) => {
  const address = await chrome(t);
  const state = learningState("02-prediction_time-pause");
  const page = await learnPage(t, address, state);
  const card: DomRecord[] = await page.evaluate(project("[data-concept-card]"));
  assert.deepEqual(card.slice(0, 5).map((record) => [record.tag, record.classes.join("."), record.text]), [
    ["article", "card.ht-concept", ""],
    ["p", "ht-tag", "Concept card, not a decision"],
    ["h3", "", ""],
    ["button", "ht-term", "Prediction time"],
    ["p", "ht-concept-definition", CATALOG.prediction_time.definition],
  ]);
  assert.equal(card[5].text, "Step: Define the prediction moment");
  // The step's own texts follow, each part of the explanation as the core wrote it.
  const texts = state.pause.explain.map((segment: { text: string }) => segment.text).join("").split("\n\n").slice(1);
  assert.equal(texts.length, 4);
  assert.deepEqual(card.slice(6, 10).map((record) => [record.tag, record.text]), texts.map((text: string) => ["p", text]));
  assert.equal(await page.evaluate(`document.querySelector("[data-concept-card]").getAttribute("data-concept-card")`), "regression:prediction_time");
  // At the split the term is the glossary's own spelling of cross_validation.
  const split = await learnPage(t, address, learningState("04-split-pause"));
  assert.deepEqual(await split.evaluate(`[...document.querySelectorAll("[data-concept-card] h3 [data-term]")].map((b) => [b.dataset.term, b.textContent])`),
    [["cross_validation", CATALOG.cross_validation.term]]);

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

test("the page view's Tools block holds My notions, which lists the notions once opened, and is absent with the layer off", async (t) => {
  const address = await chrome(t);
  const state = learningState("04-split-pause");
  const page = await learnPage(t, address, state, { mount: false });
  assert.equal(await until(page, `document.querySelector("[data-block=tools] [data-drawer=notions] > summary")?.textContent`), "My notions");
  assert.deepEqual(await page.evaluate(notions), [], "a closed drawer reads nothing");
  await page.evaluate(`document.querySelector("[data-drawer=notions] > summary").click()`);
  assert.ok(await until(page, `document.querySelectorAll("[data-drawer=notions] [data-notion]").length > 0`));
  assert.deepEqual(await page.evaluate(notions), Object.keys(state.glossary));
  const off = await learnPage(t, address, state, { mount: false, learningLayer: false });
  assert.ok(await until(off, `document.querySelector("[data-block=tools]") !== null`));
  assert.equal(await off.evaluate(`document.querySelectorAll("[data-drawer=notions]").length`), 0);
});

test("the real My notions drawer lists the read's notions in their order and hides its concept card for the current panel", async (t) => {
  const address = await chrome(t);
  const state = learningState("04-split-pause", (study) => {
    study.notions = [
      { id: "development_rows", ...CATALOG.development_rows },
      { id: "final_test", ...CATALOG.final_test },
    ];
  });
  const page = await learnPage(t, address, state, { mount: false });
  await page.evaluate(`(async () => {
    const drawer = document.querySelector('[data-drawer="notions"]');
    const opened = new Promise((resolve) => drawer.addEventListener('toggle', resolve, { once: true }));
    drawer.querySelector('summary').click();
    await opened;
  })()`);
  assert.deepEqual(await page.evaluate(notions), ["development_rows", "final_test"]);
  assert.equal(await page.evaluate(`Boolean(document.querySelector('[data-concept-card]'))`), true);
  await page.evaluate(`document.querySelector('[data-hide-cards]').click()`);
  assert.equal(await page.evaluate(`document.querySelector('[data-concept-card]') === null`), true);
  assert.equal(await page.evaluate(`document.querySelector('[data-hide-cards]').textContent`), "Show concept cards");
});
