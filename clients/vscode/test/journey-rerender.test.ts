// Spec 5.3: the document is built once, a new read re-renders it in place, and the folds, the scroll and the focus are kept,
// across a write to the Study and across a reload. The real CLI walk of this acceptance is tests/test_journey_rerender.py,
// which runs test/journey-rerender-e2e.ts on a real Study; here the CLI is the recorder and the write is a journal entry.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { activate } from "../src/extension";
import { journeyReceiver, studyKey } from "../src/journey/controller";
import { watchStudy, DEBOUNCE_MS } from "../src/journey/watch";
import { startChrome, hasChrome } from "./chrome";
import { KEPT_VIEW, PROBE_VIEW, arrange, livePage, until } from "./journey-live";
import { keptObject, panelOf, runCommand, settle, success, workspace } from "./panel-harness";
import { exit, heldRecorder, recorder } from "./recorder";

const read = (sequence: number, step: string | null) => ({
  ok: true, schema_version: "journey/1", language: "en", write_sequence: sequence,
  steps: { total: 14, current: step === null ? null : { step, n: 1 }, moments: [], list: [] },
});

// Each read of the journey panel reads the Study's status first (T26a), then the journey.
const STATUS = () => success(keptObject("status-success"));

const fixture = path.join(__dirname, "../../../..", "tests/fixtures/parity/reference-en/01-discover_data.dom.json");

function journal(t: { after(fn: () => void): void }): string {
  const study = fs.mkdtempSync(path.join(os.tmpdir(), "hypotrail-watch-"));
  t.after(() => fs.rmSync(study, { recursive: true, force: true }));
  return study;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

test("one burst of journal entries is one change, and a temporary or foreign name is none", async (t) => {
  const study = journal(t);
  fs.mkdirSync(path.join(study, "write_journal"));
  let changes = 0;
  const watch = watchStudy(study, () => { changes += 1; }, { debounceMs: 50 });
  t.after(() => watch.dispose());

  fs.writeFileSync(path.join(study, "write_journal", ".000001.json.tmp"), "{}");
  fs.writeFileSync(path.join(study, "write_journal", "notes.txt"), "x");
  await wait(300);
  assert.equal(changes, 0);

  for (const name of ["000001.json", "000002.json", "000003.json"]) fs.writeFileSync(path.join(study, "write_journal", name), "{}");
  await wait(300);
  assert.equal(changes, 1);

  watch.dispose();
  fs.writeFileSync(path.join(study, "write_journal", "000004.json"), "{}");
  await wait(300);
  assert.equal(changes, 1);
});

test("a Study without a journal yet is watched until its first entry", async (t) => {
  const study = journal(t);
  let changes = 0;
  const watch = watchStudy(study, () => { changes += 1; }, { debounceMs: 50 });
  t.after(() => watch.dispose());
  fs.mkdirSync(path.join(study, "write_journal"));
  fs.writeFileSync(path.join(study, "write_journal", "000001.json"), "{}");
  await wait(400);
  assert.ok(changes >= 1);
  const before = changes;
  fs.writeFileSync(path.join(study, "write_journal", "000002.json"), "{}");
  await wait(400);
  assert.equal(changes, before + 1);
  assert.ok(DEBOUNCE_MS <= 250);
});

test("a write keeps three folds, the scroll and the focus, and shows the new step within two seconds", async (t) => {
  if (!hasChrome(t, "The re-render acceptance")) return;
  const [study] = workspace(t, ["auto_mpg"]);
  fs.mkdirSync(path.join(study, "write_journal"));
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, STATUS(), success(read(2, "discover_data")), STATUS(), success(read(4, "prediction_time")));
  await runCommand();
  const panel = panelOf();
  assert.equal(panel.documents.length, 1);

  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the re-render acceptance.");
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  const { evaluate } = page;
  await evaluate(PROBE_VIEW);
  await until(evaluate, `document.querySelector('[data-probe-step="discover_data"]')`);
  await arrange(evaluate, 1200);
  const before = await evaluate(KEPT_VIEW);
  assert.deepEqual(before, { open: ["probe-a", "probe-b", "probe-c"], scroll: 1200, focus: "probe-c~button1" });

  // The write: the CLI appends its journal entries; the panel's watch reads again.
  const started = Date.now();
  fs.writeFileSync(path.join(study, "write_journal", "000003.json"), "{}");
  fs.writeFileSync(path.join(study, "write_journal", "000004.json"), "{}");
  await until(evaluate, `document.querySelector('[data-probe-step="prediction_time"]')`, 2000);
  assert.ok(Date.now() - started <= 2000);
  assert.deepEqual(await evaluate(KEPT_VIEW), before);
  assert.equal(panel.documents.length, 1, "a read never replaces the document");
  const commands = calls.map((call) => call.args.find((argument) => argument === "status" || argument === "journey"));
  assert.deepEqual(commands, ["status", "journey", "status", "journey"]);

  // The frame's own elements: the mount and the live region at its foot, as the reference draws them.
  const { current } = JSON.parse(fs.readFileSync(fixture, "utf8"));
  const frame = await evaluate(`(() => {
    const project = (element) => ({ tag: element.localName, classes: [...element.classList],
      data: element.getAttributeNames().filter((key) => key.startsWith("data-")).sort(), values: {}, text: "" });
    const app = document.getElementById("app");
    return [project(app), project(app.lastElementChild)];
  })()`);
  assert.deepEqual(frame, [current[0], current[current.length - 1]]);
});

test("a reload puts the folds, the scroll and the focus back from the kept state", async (t) => {
  if (!hasChrome(t, "The reload acceptance")) return;
  const [study] = workspace(t, ["auto_mpg"]);
  fs.mkdirSync(path.join(study, "write_journal"));
  activate({ subscriptions: [] } as never);
  recorder(t, STATUS(), success(read(4, "prediction_time")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);

  const first = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await first.evaluate(PROBE_VIEW);
  await until(first.evaluate, `document.querySelector('[data-probe-step]')`);
  await arrange(first.evaluate, 900);
  await first.evaluate(`(() => { const area = document.querySelector("[data-probe-draft]"); area.value = "Why five folds?"; area.dispatchEvent(new Event("input")); })()`);
  await until(first.evaluate, `window.__kept.askDraft === "Why five folds?"`);
  const kept = await first.evaluate("window.__kept");
  const shown = await first.evaluate(KEPT_VIEW);
  first.stop();
  assert.equal(kept.scroll, 900);
  assert.deepEqual(Object.keys(kept).sort(), ["askDraft", "focus", "folds", "scroll", "study"]);

  const again = await livePage(t, address, panel, panel.documents[0], 420, 700, kept, `
    document.addEventListener("DOMContentLoaded", () => { ${PROBE_VIEW} });
  `);
  // The document's ready reaches the host again, which answers with the read it holds.
  await until(again.evaluate, `document.querySelector('[data-probe-step]')`);
  await until(again.evaluate, "Math.round(window.scrollY) === 900");
  assert.deepEqual(await again.evaluate(KEPT_VIEW), shown);
  assert.equal(await again.evaluate(`document.querySelector("[data-probe-draft]").value`), "Why five folds?");
});

test("the kept state holds only its keys and drops another Study's folds", async (t) => {
  if (!hasChrome(t, "The kept state check")) return;
  workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, STATUS(), success(read(2, "discover_data")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const planted = { folds: { "probe-a": true }, scroll: 10, focus: "x", study: "0000000000000000", tab: "overview", askDraft: 3, whatif: { a: 1 } };
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700, planted);
  await until(page.evaluate, `window.__kept && window.__kept.study && window.__kept.study !== "0000000000000000"`);
  const kept = await page.evaluate("window.__kept");
  assert.deepEqual(Object.keys(kept), ["study"]);
  assert.match(kept.study, /^[0-9a-f]{16}$/);
});

test("the kept sliders of \"What if?\" are numbers by name, and other values are dropped", async (t) => {
  if (!hasChrome(t, "The kept sliders check")) return;
  workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, STATUS(), success(read(2, "discover_data")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  panel.send({ v: 2, type: "ready" });
  const { study } = panel.updates[0] as { study: string };
  for (const [whatif, kept] of [[{ threshold: 0.5, rows: 3 }, true], [{ threshold: "0.5" }, false], [[1, 2], false]] as const) {
    const page = await livePage(t, address, panel, panel.documents[0], 420, 700, { study, whatif });
    await until(page.evaluate, "window.__kept !== null");
    assert.deepEqual(await page.evaluate("window.__kept.whatif"), kept ? whatif : undefined, JSON.stringify(whatif));
    page.stop();
  }
});

test("a read that throws is shown as a load error, not left unhandled", async () => {
  const sent: { type: string }[] = [];
  const receive = journeyReceiver({ outcome: "success", object: read(2, "discover_data") }, async () => { throw new Error("gone"); }, (message: { type: string }) => sent.push(message));
  await receive.refresh();
  assert.deepEqual(sent.map((message) => message.type), ["load_error"]);
});

test("a write during the first Journey read is replayed after the panel opens", async (t) => {
  const [study] = workspace(t, ["auto_mpg"]);
  const folder = path.join(study, "write_journal");
  fs.mkdirSync(folder);
  activate({ subscriptions: [] } as never);
  const cli = heldRecorder(t);
  const opening = runCommand();

  await until(async () => cli.calls.length === 1, "the initial status call");
  cli.answer(STATUS());
  await until(async () => cli.calls.length === 2, "the delayed Journey call");
  fs.writeFileSync(path.join(folder, "000003.json"), "{}");
  fs.writeFileSync(path.join(folder, "000004.json"), "{}");
  await wait(DEBOUNCE_MS + 100);
  cli.answer(success(read(2, "discover_data")));
  await opening;
  await settle();

  assert.equal(cli.calls.length, 3, "the deferred journal change starts a fresh status read");
  cli.answer(STATUS());
  await settle();
  cli.answer(success(read(4, "prediction_time")));
  await settle();

  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  const latest = panel.updates.at(-1) as { model: { write_sequence: number; steps: { current: { step: string } } } };
  assert.equal(latest.model.write_sequence, 4);
  assert.equal(latest.model.steps.current.step, "prediction_time");
  assert.equal(panel.documents.length, 1);
});

test("a failed refresh leaves the shell's load-error message visible", async (t) => {
  if (!hasChrome(t, "The shell load-error check")) return;
  workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, STATUS(), success(read(2, "discover_data")), exit(6, JSON.stringify({
    ok: false, error: { code: "STUDY_CHANGED" },
  })));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  panel.send({ v: 2, type: "refresh" });
  const alert = `document.querySelector('main [role="alert"][data-load-error]')`;
  await until(page.evaluate, `${alert}?.querySelector(".title").checkVisibility()`, 2_000);
  assert.equal(await page.evaluate(`${alert}.querySelector(".title").textContent`), "The panel could not read the study.");
  assert.equal(await page.evaluate(`${alert}.querySelector('button[data-retry]').textContent`), "Retry");
  assert.equal(panel.documents.length, 1);
});

test("the shell recovers on a journal change after a refused initial status", async (t) => {
  const [study] = workspace(t, ["auto_mpg"]);
  const folder = path.join(study, "write_journal");
  fs.mkdirSync(folder);
  activate({ subscriptions: [] } as never);
  const refused = exit(6, JSON.stringify({ ok: false, error: { code: "STUDY_CHANGED" } }));
  const calls = recorder(t, refused, STATUS(), success(read(4, "prediction_time")));
  await runCommand();
  const panel = panelOf();
  panel.send({ v: 2, type: "ready" });
  assert.equal((panel.updates.at(-1) as { type: string }).type, "load_error");
  assert.equal(calls.length, 1, "the initial refusal starts no Journey read");

  fs.writeFileSync(path.join(folder, "000004.json"), "{}");
  await until(async () => (panel.updates.at(-1) as { type: string }).type === "snapshot", "recovered Journey snapshot", 2_000);
  assert.equal((panel.updates.at(-1) as { model: { write_sequence: number } }).model.write_sequence, 4);
  const commands = calls.map((call) => call.args.find((argument) => argument === "status" || argument === "journey"));
  assert.deepEqual(commands, ["status", "status", "journey"]);
  assert.equal(panel.documents.length, 1);
});

test("find the first journal if it appears while the root watch is registered", async (t) => {
  const study = journal(t);
  const folder = path.join(study, "write_journal");
  const calls: string[] = [];
  const closed: string[] = [];
  let changes = 0;
  const watch = watchStudy(study, () => { changes += 1; }, {
    debounceMs: 1,
    watch(watched) {
      calls.push(watched);
      if (watched === study) fs.mkdirSync(folder);
      return { close: () => { closed.push(watched); } };
    },
  });
  t.after(() => watch.dispose());

  assert.deepEqual(calls, [study, folder]);
  assert.deepEqual(closed, [study]);
  await until(async () => changes === 1, "the first journal change");
});

test("a reload restores kept scroll and focus on the first successful snapshot after a read error", async (t) => {
  if (!hasChrome(t, "The reload recovery check")) return;
  const [study] = workspace(t, ["auto_mpg"]);
  activate({ subscriptions: [] } as never);
  const refused = exit(6, JSON.stringify({ ok: false, error: { code: "STUDY_CHANGED" } }));
  recorder(t, refused, STATUS(), success(read(4, "prediction_time")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const kept = {
    study: studyKey(study), scroll: 900, focus: "probe-c~button1",
    folds: { "probe-a": true, "probe-b": true, "probe-c": true },
  };
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700, kept, `
    document.addEventListener("DOMContentLoaded", () => { ${PROBE_VIEW} });
  `);
  await until(async () => panel.updates.some((message) => (message as { type: string }).type === "load_error"), "the initial read error");
  panel.send({ v: 2, type: "refresh" });
  await until(page.evaluate, `document.querySelector('[data-probe-step="prediction_time"]')`);
  assert.deepEqual(await page.evaluate(KEPT_VIEW), {
    open: ["probe-a", "probe-b", "probe-c"], scroll: 900, focus: "probe-c~button1",
  });
});
