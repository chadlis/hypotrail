// T36: "Predict before you look" (spec 5.6). The learning layer's local store (the companion's test/localstore.test.js at 4ef4925,
// ported), the host's answer to `learn_set`, the prediction block against the twin's elements, and the leak test: a planted answer
// is found in the extension's globalState and nowhere in the CLI's process arguments or the Study folder.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import type { Outcome } from "../src/bridge";
import { journeyReceiver } from "../src/journey/controller";
import * as store from "../src/journey/localstore";
import type { PanelMessage } from "../src/journey/protocol";
import { openStudyRoute, useLearnMemento } from "../src/panel";
import { CHROME, startChrome } from "./chrome";
import { compare, region, tag, twin, value, any, type DomRecord, type JourneyState } from "./parity-harness";
import { LEARN, learnPage, learningState, project } from "./journey-learn";
import { panelOf, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { updateSetting } from "./vscode-stub";

// The companion's fake Memento (test/fake-vscode.js).
function memento() {
  const values = new Map<string, unknown>();
  const updates: { key: string; value: any }[] = [];
  return {
    updates,
    get: <T>(key: string, fallback: T): T => (values.has(key) ? JSON.parse(JSON.stringify(values.get(key))) : fallback),
    update: async (key: string, value: unknown) => {
      updates.push({ key, value: JSON.parse(JSON.stringify(value === undefined ? null : value)) });
      if (value === undefined) values.delete(key); else values.set(key, JSON.parse(JSON.stringify(value)));
    },
    keys: () => [...values.keys()],
  };
}

const STUDY = '/studies/bank marketing "demo"';
const OTHER = '/studies/auto mpg';

function assertWhitelisted(m: ReturnType<typeof memento>) {
  assert.ok(m.updates.length > 0);
  for (const u of m.updates) {
    assert.ok(store.ALLOWED_KEYS.includes(u.key), `globalState.update(${u.key})`);
    assert.equal(store.invalidReason(u.key, u.value), null, `${u.key}: ${JSON.stringify(u.value)}`);
  }
}

// --- the local store: the companion's tests, ported ---------------------------------------------------------------------

test("the store updates only the three learning keys, with values that pass their schema", async () => {
  const m = memento();
  const s = store.createStore(m, STUDY);
  await s.markSeen("binary:train_eda");
  await s.markSeen("term:base_rate");
  await s.setPrediction("binary.train_eda.rare", "rare");
  await s.setPrefs({ hideCards: true });
  await s.resetPredictions();
  await s.setPrediction("binary.policy.beats_baseline", "not_sure");
  assertWhitelisted(m);
  assert.deepEqual(store.ALLOWED_KEYS, ["hypotrail.learn.prefs", "hypotrail.learn.seen", "hypotrail.learn.predictions"]);
  assert.deepEqual(m.keys().sort(), ["hypotrail.learn.predictions", "hypotrail.learn.prefs", "hypotrail.learn.seen"]);
});

test("no path, word, Write sequence or record id is stored; the study key is a hash prefix", async () => {
  const m = memento();
  const s = store.createStore(m, STUDY);
  await s.markSeen("binary:policy");
  await s.setPrediction("binary.train_eda.rare", "common");
  const dump = JSON.stringify(m.keys().map((k) => m.get(k, null)));
  assert.ok(!dump.includes("studies") && !dump.includes("bank marketing"), dump);
  const key = createHash("sha256").update(STUDY).digest("hex").slice(0, 16);
  assert.equal(store.studyKey(STUDY), key);
  assert.deepEqual(Object.keys(m.get(store.KEYS.predictions, {})), [key]);
  for (const bad of ["p_5", "a".repeat(64), "/studies/x", "binary:Train", "policy", "regression:", "binary:train eda"]) {
    await assert.rejects(s.markSeen(bad), /card id/, bad);
  }
  await assert.rejects(s.setPrediction("binary.train_eda.rare", "Rare <b>"), /choice id/);
  await assert.rejects(s.setPrediction("Q 1", "rare"), /question id/);
  await assert.rejects(s.setPrefs({ hideCards: true, words: "yes" }), /hideCards only/);
  await assert.rejects(s.setPrefs({ hideCards: "yes" }), /boolean/);
  assert.equal(store.invalidReason("hypotrail.learn.words", {}), "hypotrail.learn.words is not a learning-layer key");
  assert.match(store.invalidReason(store.KEYS.seen, { "binary:x": 100 })!, /out of range/);
  assert.match(store.invalidReason(store.KEYS.predictions, { [key]: { q: "rare words here" } })!, /choice id/);
});

test("limits: a count stops at 99, at most 500 card ids, at most 50 studies (oldest removed first)", async () => {
  const m = memento();
  const s = store.createStore(m, STUDY);
  for (let i = 0; i < 105; i += 1) await s.markSeen("binary:train_eda");
  assert.equal(m.get<Record<string, number>>(store.KEYS.seen, {})["binary:train_eda"], 99);
  for (let i = 0; i < 510; i += 1) await s.markSeen(`term:t${i}`);
  const seen = m.get<Record<string, number>>(store.KEYS.seen, {});
  assert.equal(Object.keys(seen).length, 500);
  assert.ok(!("binary:train_eda" in seen) && !("term:t9" in seen) && "term:t10" in seen && "term:t509" in seen, "oldest ids dropped");
  for (let i = 0; i < 55; i += 1) await store.createStore(m, `/studies/s${i}`).setPrediction("binary.train_eda.rare", "rare");
  const all = m.get<Record<string, unknown>>(store.KEYS.predictions, {});
  assert.equal(Object.keys(all).length, 50);
  assert.ok(!(store.studyKey("/studies/s0") in all) && !(store.studyKey("/studies/s4") in all) && store.studyKey("/studies/s5") in all);
  // Answering again moves a study to the most recent end.
  await store.createStore(m, "/studies/s5").setPrediction("binary.policy.beats_baseline", "yes");
  await store.createStore(m, "/studies/new").setPrediction("binary.train_eda.rare", "rare");
  const after = m.get<Record<string, unknown>>(store.KEYS.predictions, {});
  assert.ok(store.studyKey("/studies/s5") in after && !(store.studyKey("/studies/s6") in after));
  assertWhitelisted(m);
});

test("learn_state is per study; a reset clears this study only; a foreign stored value is ignored", async () => {
  const m = memento();
  const a = store.createStore(m, STUDY);
  const b = store.createStore(m, OTHER);
  await a.setPrediction("binary.train_eda.rare", "rare");
  await b.setPrediction("regression.models.sign", "too_low");
  assert.deepEqual(a.state().predictions, { "binary.train_eda.rare": "rare" });
  assert.deepEqual(b.state().predictions, { "regression.models.sign": "too_low" });
  assert.deepEqual(await a.resetPredictions(), { prefs: { hideCards: false }, seen: {}, predictions: {} });
  assert.deepEqual(b.state().predictions, { "regression.models.sign": "too_low" });
  await m.update(store.KEYS.seen, { "/etc/passwd": 1 });
  assert.deepEqual(a.state().seen, {}, "an invalid stored value reads as empty");
  assert.deepEqual(store.createStore(null, STUDY).state(), { prefs: { hideCards: false }, seen: {}, predictions: {} });
});

// --- the host's answer to learn_set ----------------------------------------------------------------------------------------

// A state whose read serves the Track's predictions (learn.json), the reveal not yet filled.
function predicting(name: string, change: (state: JourneyState) => void = () => {}): JourneyState {
  return learningState(name, (state) => {
    state.predictions = LEARN.predictions.map(({ id, step, question, choices }) => ({ id, step, question, choices, reveal: null, available: false }));
    change(state);
  });
}

function host(state: JourneyState, m: ReturnType<typeof memento>, learningLayer = true) {
  const posted: PanelMessage[] = [];
  const outcome: Outcome = { outcome: "success", object: state };
  const receive = journeyReceiver(outcome, async () => outcome, (message) => posted.push(message), { learningLayer, store: store.createStore(m, STUDY) });
  const last = (type: string) => posted.filter((message) => message.type === type).at(-1) as Record<string, any> | undefined;
  return { posted, receive, last };
}

test("the host keeps a prediction, a sighting and the preference in globalState only, and refuses an item the read does not list", async (t) => {
  const warned = t.mock.method(console, "warn", () => {});
  const m = memento();
  const { receive, last, posted } = host(predicting("14-model_choice-pause"), m);
  receive({ v: 2, type: "ready" });
  assert.deepEqual(last("learn_state"), { v: 2, type: "learn_state", prefs: { hideCards: false }, seen: {}, predictions: {} });
  receive({ v: 2, type: "learn_set", key: "prediction", id: "regression.model_choice.beats_mean", value: "not_sure" });
  await settle();
  assert.deepEqual(last("learn_state")!.predictions, { "regression.model_choice.beats_mean": "not_sure" });
  assert.deepEqual([...new Set(m.updates.map((u) => u.key))], [store.KEYS.predictions]);
  // An unknown question or choice, a card of another task or an unknown step or term: nothing is stored.
  const n = m.updates.length;
  for (const message of [
    { key: "prediction", id: "regression.model_choice.beats_mean", value: "maybe" },
    { key: "prediction", id: "regression.unknown", value: "yes" },
    { key: "seen", id: "binary:model_choice" }, { key: "seen", id: "regression:nope" }, { key: "seen", id: "term:nope" },
  ]) receive({ v: 2, type: "learn_set", ...message });
  await settle();
  assert.equal(m.updates.length, n);
  // A refusal shows the person nothing: the host answers with the kept state unchanged and logs the refused key alone.
  assert.ok(!posted.some((message) => message.type === "notice"));
  assert.deepEqual(last("learn_state")!.predictions, { "regression.model_choice.beats_mean": "not_sure" });
  assert.deepEqual(warned.mock.calls.map((call) => call.arguments.join(" ")), [
    "Hypotrail: a learn_set for prediction was refused; nothing was stored.",
    "Hypotrail: a learn_set for prediction was refused; nothing was stored.",
    "Hypotrail: a learn_set for seen was refused; nothing was stored.",
    "Hypotrail: a learn_set for seen was refused; nothing was stored.",
    "Hypotrail: a learn_set for seen was refused; nothing was stored.",
  ]);
  // A card counts once per panel session; the count survives a new panel.
  receive({ v: 2, type: "learn_set", key: "seen", id: "regression:model_choice" });
  receive({ v: 2, type: "learn_set", key: "seen", id: "regression:model_choice" });
  receive({ v: 2, type: "learn_set", key: "seen", id: "term:mae" });
  await settle();
  assert.deepEqual(last("learn_state")!.seen, { "regression:model_choice": 1, "term:mae": 1 });
  const again = host(predicting("14-model_choice-pause"), m);
  again.receive({ v: 2, type: "ready" });
  again.receive({ v: 2, type: "learn_set", key: "seen", id: "regression:model_choice" });
  await settle();
  assert.deepEqual(again.last("learn_state")!.seen, { "regression:model_choice": 2, "term:mae": 1 });
  receive({ v: 2, type: "learn_set", key: "prefs", id: "prefs", value: { hideCards: true } });
  receive({ v: 2, type: "learn_set", key: "reset_predictions", id: "study" });
  await settle();
  assert.deepEqual(last("learn_state")!.prefs, { hideCards: true });
  assert.deepEqual(last("learn_state")!.predictions, {});
  assertWhitelisted(m);
  assert.ok(!posted.some((message) => message.type === "outcome" || message.type === "busy"), "not a write");
  // An id the protocol takes and the store refuses is refused the same way, and nothing is stored.
  const before = m.updates.length;
  const logged = warned.mock.callCount();
  receive({ v: 2, type: "learn_set", key: "seen", id: "regression:model_choice:extra" });
  await settle();
  const odd = host(predicting("14-model_choice-pause", (state) => {
    state.predictions.push({ id: "9.starts_with_a_digit", step: "model_choice", question: "?", choices: [{ id: "yes", label: "Yes" }, { id: "not_sure", label: "Not sure" }] });
  }), m);
  odd.receive({ v: 2, type: "learn_set", key: "prediction", id: "9.starts_with_a_digit", value: "yes" });
  await settle();
  assert.equal(m.updates.length, before);
  assert.ok(!posted.some((message) => message.type === "notice") && !odd.posted.some((message) => message.type === "notice"));
  assert.equal(warned.mock.callCount(), logged + 2);
  assert.deepEqual(odd.last("learn_state")!.predictions, {});
  // One folder written two ways is one Study.
  assert.equal(store.studyKey("/studies/auto mpg/"), store.studyKey("/studies/./auto mpg"));
});

test("with the learning layer off the host sends no learn_state and stores nothing", async () => {
  const m = memento();
  const { receive, posted } = host(predicting("14-model_choice-pause"), m, false);
  receive({ v: 2, type: "ready" });
  receive({ v: 2, type: "learn_set", key: "prediction", id: "regression.model_choice.beats_mean", value: "yes" });
  receive({ v: 2, type: "learn_set", key: "prefs", id: "prefs", value: { hideCards: true } });
  await settle();
  assert.equal(m.updates.length, 0);
  assert.ok(!posted.some((message) => message.type === "learn_state"));
});

test("the panel's kept state and the learning store name a Study written with a trailing slash by one key", () => {
  const posted: PanelMessage[] = [];
  const outcome: Outcome = { outcome: "success", object: predicting("14-model_choice-pause") };
  const receive = journeyReceiver(outcome, async () => outcome, (message) => posted.push(message), { study: `${OTHER}/`, store: store.createStore(memento(), `${OTHER}/`) });
  receive({ v: 2, type: "ready" });
  const init = posted.find((message) => message.type === "init") as Record<string, any>;
  assert.equal(init.study, store.studyKey(OTHER));
  assert.equal(store.createStore(null, `${OTHER}/`).studyKey, store.studyKey(OTHER));
});

// --- the prediction block, against the twin ---------------------------------------------------------------------------------

async function chrome(t: TestContext): Promise<string> {
  assert.ok(fs.existsSync(CHROME), "The prediction check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the prediction check.");
  return address;
}

// The twin's prediction block: from its data-predict-now element to the next block or fold.
const PREDICT = { from: value("data-predict-now"), until: any(value("data-block"), tag("details")) };

async function predictBlock(t: TestContext, address: string, state: JourneyState, step: string, options: { learningLayer?: boolean } = {}) {
  const page = await learnPage(t, address, state, options);
  const mount = () => page.evaluate(`(() => {
    const node = Hypotrail.parts.learn.prediction(window.learnCtx, ${JSON.stringify(step)});
    window.mountLearn = () => document.getElementById("app").replaceChildren(Hypotrail.parts.learn.prediction(window.learnCtx, ${JSON.stringify(step)}) || "");
    window.mountLearn();
    return Boolean(node);
  })()`);
  return { page, mount };
}

test("the prediction block of the model choice equals the twin's elements on screens 12 and 11 (review)", async (t) => {
  const address = await chrome(t);
  for (const [screen, view, state] of [["12-model_choice", "current", "14-model_choice-pause"], ["11-model_variant", "review", "13-model_choice-run"]] as const) {
    const reference = region(twin(screen)[view], PREDICT);
    assert.equal(reference.length, 9, screen);
    const { page, mount } = await predictBlock(t, address, predicting(state), "model_choice");
    assert.equal(await mount(), true);
    const built: DomRecord[] = await page.evaluate(project("#app > *"));
    assert.deepEqual(compare(built, reference), [], `${screen} ${view}`);
  }
  // Each prediction of the Track has two to four choices, one of them "Not sure"; one that has not is not drawn.
  for (const q of LEARN.predictions) {
    assert.ok(q.choices.length >= 2 && q.choices.length <= 4 && q.choices.some((c: { id: string }) => c.id === "not_sure"), q.id);
  }
  const unsure = await predictBlock(t, address, predicting("14-model_choice-pause", (state) => {
    state.predictions = state.predictions.map((q: any) => ({ ...q, choices: q.choices.filter((c: { id: string }) => c.id !== "not_sure") }));
  }), "model_choice");
  assert.equal(await unsure.mount(), false);
  // A step with no prediction, and the learning layer off, draw nothing.
  const none = await predictBlock(t, address, predicting("12-model_variant-pause"), "model_variant");
  assert.equal(await none.mount(), false);
  const off = await predictBlock(t, address, predicting("14-model_choice-pause"), "model_choice", { learningLayer: false });
  assert.equal(await off.mount(), false);
});

test("an answer is sent to the host only; once kept, the answer and What the study shows stand beside each other", async (t) => {
  const address = await chrome(t);
  const filled = "The MAE of the evaluated rows is 2.41 mpg for the linear model and 6.00 mpg for the mean baseline.";
  const { page, mount } = await predictBlock(t, address, predicting("14-model_choice-pause", (state) => {
    state.predictions[1].reveal = [
      { text: "The MAE of the evaluated rows is " },
      { text: "2.41", record_id: "p_fixture", path: "metrics.mae", value: 2.41 },
      { text: " mpg for the linear model and 6.00 mpg for the mean baseline." },
    ];
    state.predictions[1].available = true;
  }), "model_choice");
  await mount();
  await page.evaluate(`document.querySelector('[data-choice="no"]').click()`);
  assert.deepEqual((await page.evaluate("window.posted")).at(-1), { v: 2, type: "learn_set", key: "prediction", id: "regression.model_choice.beats_mean", value: "no" });
  assert.equal(await page.evaluate(`document.querySelectorAll("[data-answer]").length`), 0, "drawn only from the host's answer");
  await page.deliver([{ v: 2, type: "learn_state", prefs: { hideCards: false }, seen: {}, predictions: { "regression.model_choice.beats_mean": "no" } }]);
  await page.evaluate("window.mountLearn()");
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll("[data-prediction] p, [data-reset-predictions]")].map((node) => node.textContent)`), [
    "Optional · before you look",
    "Will the linear model's error be below the mean baseline's?",
    "Your answer: No",
    "What the study shows",
    filled,
    "Kept on this computer only. Never written to the study.",
    "Reset my answers for this study",
  ]);
  assert.equal(await page.evaluate(`document.querySelector("[data-reveal]").getAttribute("data-reveal")`), "shown");
  assert.deepEqual(await page.evaluate(`(() => {
    const cite = document.querySelector('[data-reveal] data');
    return cite && [cite.textContent, cite.dataset.resultId, cite.dataset.path, cite.value];
  })()`), ["2.41", "p_fixture", "metrics.mae", "2.41"]);
  // Not filled yet: the reveal waits.
  const later = await predictBlock(t, address, predicting("14-model_choice-pause"), "model_choice");
  await later.mount();
  await later.page.deliver([{ v: 2, type: "learn_state", prefs: { hideCards: false }, seen: {}, predictions: { "regression.model_choice.beats_mean": "yes" } }]);
  await later.page.evaluate("window.mountLearn()");
  assert.deepEqual(await later.page.evaluate(`[document.querySelector("[data-reveal]").getAttribute("data-reveal"), document.querySelector("[data-reveal] p:last-child").textContent]`),
    ["later", "The answer appears once the engine has computed it."]);
});

test("the webview's kept state names the focused prediction control without the answer", async (t) => {
  const address = await chrome(t);
  const page = await learnPage(t, address, predicting("14-model_choice-pause"), { mount: false });
  const question = "regression.model_choice.beats_mean";
  assert.ok(await page.evaluate(`new Promise((resolve) => { let n = 0; const tick = () => {
    if (document.querySelector('[data-choice="no"]') || ++n > 100) resolve(true); else setTimeout(tick, 20); }; tick(); })`));
  await page.evaluate(`(() => { const button = document.querySelector('[data-prediction="${question}"] [data-choice="no"]'); button.focus(); button.click(); })()`);
  await page.deliver([{ v: 2, type: "learn_state", prefs: { hideCards: false }, seen: {}, predictions: { [question]: "no" } }]);
  const kept: string[] = await page.evaluate("window.kept");
  const focused = kept.map((value) => JSON.parse(value).focus).filter((focus) => typeof focus === "string" && focus.startsWith("predict:"));
  assert.ok(focused.length > 0, "the choice's focus is kept");
  for (const value of kept) {
    assert.ok(!value.includes(`${question}:`), value);
    assert.ok(!/"no"|:no\b/.test(value), value);
  }
});

// --- the leak test of spec 5.6 ----------------------------------------------------------------------------------------------

function filesUnder(folder: string): string[] {
  return fs.readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(folder, entry.name);
    return entry.isDirectory() ? filesUnder(full) : [full];
  });
}

test("a planted answer is kept in globalState and found in no process argument of the CLI and in no file of the Study", async (t) => {
  const planted = { question: "regression.model_choice.zq_planted_question", choice: "zq_planted_answer" };
  const state = predicting("14-model_choice-pause", (s) => {
    s.predictions.push({ id: planted.question, step: "model_choice", question: "A planted question?", reveal: null, available: false,
      choices: [{ id: planted.choice, label: "Planted" }, { id: "not_sure", label: "Not sure" }] });
  });
  const [study] = workspace(t, ["auto_mpg"]);
  const m = memento();
  useLearnMemento(m);
  t.after(() => useLearnMemento(null));
  const calls = recorder(t, success(state), success(state), success(state));
  await openStudyRoute({ study });
  await settle();
  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  panel.send({ v: 2, type: "learn_set", key: "prediction", id: planted.question, value: planted.choice });
  await settle();
  panel.send({ v: 2, type: "refresh" });
  await settle();
  const states = panel.updates.filter((message: any) => message.type === "learn_state") as Record<string, any>[];
  assert.deepEqual(states.at(-1)!.predictions, { [planted.question]: planted.choice });
  assert.deepEqual(m.get(store.KEYS.predictions, {}), { [store.studyKey(study)]: { [planted.question]: planted.choice } });
  assert.ok(calls.length >= 2, "the panel read the Study again");
  for (const call of calls) {
    const argv = [call.program, ...call.args].join(" ");
    assert.ok(!argv.includes("zq_planted"), argv);
  }
  for (const file of filesUnder(study)) assert.ok(!fs.readFileSync(file, "utf8").includes("zq_planted"), file);
  assert.ok(!JSON.stringify(m.updates).includes(study), "no path is stored");
});

test("the page view's Now draws the prediction block of the step that waits, as the twin places it, and none with the layer off", async (t) => {
  const address = await chrome(t);
  const until = (on: { evaluate: (expression: string) => Promise<any> }, expression: string) => on.evaluate(`new Promise((resolve) => {
    let n = 0; const tick = () => { const v = ${expression}; if (v || ++n > 100) resolve(v); else setTimeout(tick, 20); }; tick(); })`);
  const page = await learnPage(t, address, predicting("14-model_choice-pause"), { mount: false });
  assert.equal(await until(page, `document.querySelector("[data-block=now] [data-predict-now]")?.getAttribute("data-predict-now")`), "model_choice");
  const built: DomRecord[] = await page.evaluate(project("[data-block=now] [data-predict-now]"));
  assert.deepEqual(compare(built, region(twin("12-model_choice").current, PREDICT)), []);
  const off = await learnPage(t, address, predicting("14-model_choice-pause"), { mount: false, learningLayer: false });
  assert.ok(await until(off, `document.querySelector("[data-block=now]") !== null`));
  assert.equal(await off.evaluate(`document.querySelectorAll("[data-predict-now]").length`), 0);
});

test("changing the learning setting updates the open panel and restores its saved prediction without reading again", async (t) => {
  const [study] = workspace(t, ["auto_mpg"]);
  const m = memento();
  useLearnMemento(m);
  t.after(() => useLearnMemento(null));
  const calls = recorder(t, success(predicting("14-model_choice-pause")), success(predicting("14-model_choice-pause")));
  await openStudyRoute({ study });
  await settle();
  const panel = panelOf();
  const question = "regression.model_choice.beats_mean";
  const sendAnswer = (value: string) => panel.send({ v: 2, type: "learn_set", key: "prediction", id: question, value });
  panel.send({ v: 2, type: "ready" });
  sendAnswer("no");
  await settle();
  const reads = calls.length;
  const documents = panel.documents.length;
  const newest = (type: string) => panel.updates.filter((message: any) => message.type === type).at(-1) as Record<string, any>;

  updateSetting("hypotrail.learningLayer", false);
  assert.equal(newest("init").learningLayer, false);
  sendAnswer("yes");
  await settle();
  updateSetting("hypotrail.learningLayer", true);
  assert.equal(newest("init").learningLayer, true);
  assert.equal(panel.updates.at(-1), newest("learn_state"));
  assert.deepEqual(newest("learn_state").predictions, { [question]: "no" });
  assert.equal(calls.length, reads);
  assert.equal(panel.documents.length, documents);
});

test("an incoming learning update preserves a lazy fold just opened by the person", async (t) => {
  const address = await chrome(t);
  const page = await learnPage(t, address, predicting("12-model_variant-pause"), { mount: false });
  assert.ok(await page.evaluate(`new Promise((resolve) => { let n = 0; const tick = () => {
    if (document.querySelector("[data-drawer=notions] > summary") || ++n > 100) resolve(true); else setTimeout(tick, 20); }; tick(); })`));
  // The summary click opens the fold natively; the learning message repaints before the fold's toggle event.
  assert.deepEqual(await page.evaluate(`(() => {
    document.querySelector("[data-drawer=notions] > summary").click();
    window.dispatchEvent(new MessageEvent("message", { data: {
      v: 2, type: "learn_state", prefs: { hideCards: true }, seen: {}, predictions: {},
    } }));
    const fold = document.querySelector("[data-drawer=notions]");
    return [fold.open, fold.querySelector("[data-cards-hidden]") !== null];
  })()`), [true, true]);
});

test("an incoming learning update preserves a settled non-lazy fold followed by a close", async (t) => {
  const address = await chrome(t);
  const study = predicting("04-split-pause", (state) => {
    state.since = Array.from({ length: 12 }, (_, index) => ({
      write_sequence: index + 1, kind: "decided", text: `Recorded change ${index + 1}`,
    }));
  });
  const page = await learnPage(t, address, study, { mount: false });
  const opened = await page.evaluate(`(async () => {
    const since = document.querySelector('[data-block=since]');
    const ready = new Promise((resolve) => since.addEventListener('toggle', resolve, { once: true }));
    since.querySelector('summary').click();
    await ready;
    const more = document.querySelector('[data-digest-more]');
    const settled = new Promise((resolve) => more.addEventListener('toggle', resolve, { once: true }));
    more.querySelector('summary').click();
    await settled;
    return more.open;
  })()`);
  assert.equal(opened, true);
  assert.equal(await page.evaluate(`(() => {
    const more = document.querySelector('[data-digest-more]');
    more.querySelector('summary').click();
    window.dispatchEvent(new MessageEvent('message', { data: {
      v: 2, type: 'learn_state', prefs: { hideCards: true }, seen: {}, predictions: {},
    } }));
    return document.querySelector('[data-digest-more]').open;
  })()`), false);
});
