// T27: the sticky header (C-1, spec 5.4): the page model of its pills and progress, the theme choice kept across a reload, and
// High Contrast without charter colour. The header's DOM check on every screen of the twin is in journey-header-parity.test.ts.
// The states are the recorded CLI reads from T19b.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { activate } from "../src/extension";
import { THEME_KEY } from "../src/journey/controller";
import { pageModel } from "../src/journey/models/page";
import { hasChrome, openDocument, startChrome, type Evaluate } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { exit, recorder } from "./recorder";
import { BELOW_AA, THEMES, themed } from "./themes";


test("the page model places the pills and the progress of a read", () => {
  const model = pageModel.toPageModel({ ...keptState("04-split-pause"), study: "/s/study-mpg" }, { stage: "v3" });
  assert.equal(model.header.study, "/s/study-mpg");
  assert.deepEqual(model.header.seal, { kind: "sealed", rows: 40, changedAfter: [], openingTime: null, exposures: 0, demo: false });
  assert.equal(model.header.defensibility.kind, "pending");
  assert.equal(model.header.defensibility.count, 4);
  assert.equal(model.progress.mode, "steps");
  assert.deepEqual([model.progress.index, model.progress.total, model.progress.momentTitle], [4, 14, "Frame the change"]);
  assert.deepEqual(model.progress.groups.map((group: any) => group.segments.length), [6, 3, 3, 2]);
  assert.deepEqual(model.progress.groups[0].segments.map((segment: any) => segment.state), ["done", "done", "done", "current", "todo", "todo"]);
  const end = pageModel.toPageModel(keptState("18-done"));
  assert.equal(end.progress.mode, "done");
  assert.equal(end.header.seal?.kind, "opened");
  const withoutCount = keptState("04-split-pause");
  delete withoutCount.pills.defensible.count;
  assert.equal(pageModel.toPageModel(withoutCount).header.defensibility.count, 4);
  const models = pageModel.toPageModel(keptState("11-models-run"));
  assert.equal(models.current, "models");
  assert.equal(models.progress.index, 9);
});

function memento(): { get(key: string): unknown; update(key: string, value: unknown): Promise<void>; values: Record<string, unknown> } {
  const values: Record<string, unknown> = {};
  return {
    values,
    get: (key) => values[key],
    update: async (key, value) => { if (value === undefined) delete values[key]; else values[key] = value; },
  };
}

test("the theme choice is kept by the extension and survives a reload", async (t) => {
  if (!hasChrome(t, "The theme reload")) return;
  workspace(t, ["study-mpg"]);
  const store = memento();
  activate({ subscriptions: [], globalState: store } as never);
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);

  const first = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(first.evaluate, `document.querySelector('[data-theme-control="auto"]')`);
  await first.evaluate(`document.querySelector('[data-theme-control]').click()`);
  await until(first.evaluate, `document.body.getAttribute("data-theme") === "dark"`);
  await new Promise((resolve) => setTimeout(resolve, 200));
  assert.equal(store.values[THEME_KEY], "dark");
  first.stop();

  // A reload with no webview state: the theme comes back from the extension with `init`.
  const again = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(again.evaluate, `document.querySelector('[data-theme-control="dark"]') && document.body.getAttribute("data-theme") === "dark"`);
  await again.evaluate(`document.querySelector('[data-theme-control]').click()`);
  await until(again.evaluate, `document.body.getAttribute("data-theme") === "light"`);
  await again.evaluate(`document.querySelector('[data-theme-control]').click()`);
  await until(again.evaluate, `document.body.getAttribute("data-theme") === "auto"`);
  await new Promise((resolve) => setTimeout(resolve, 200));
  assert.equal(THEME_KEY in store.values, false);
});


test("hovered More actions keep AA text contrast on the whiteboard", async (t) => {
  if (!hasChrome(t, "The More hover contrast check")) return;
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await openDocument(t, address, panel.documents[0], 420, 700);
  const evaluate: Evaluate = async (expression) => {
    const result = await page.send("Runtime.evaluate", { expression, returnByValue: true });
    assert.equal(result.exceptionDetails, undefined, expression);
    return result.result.value;
  };
  panel.send({ v: 2, type: "ready" });
  await evaluate(themed("light"));
  await evaluate(`(${JSON.stringify(panel.updates)}).forEach((data) => dispatchEvent(new MessageEvent("message", { data })))`);
  const menu = `document.querySelector('[data-popover="more"]')`;
  await evaluate(`document.querySelector('[data-popover-opener="more"]').click()`);
  await until(evaluate, menu);
  for (const [action, label] of [["refresh", "Refresh"], ["how", "How this panel works"]]) {
    const button = `${menu}.querySelector('[data-${action}]')`;
    const { x, y } = await evaluate(`(() => { const r = ${button}.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
    await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
    await until(evaluate, `${button}.matches(':hover')`);
    const below: string[] = await evaluate(BELOW_AA);
    assert.deepEqual(below.filter((entry) => entry.startsWith(`${label} `)), []);
  }
});

// The colours of the charter, from the blackboard and whiteboard blocks of tokens.css, as the browser computes them.
function charterColours(): string[] {
  const tokens = fs.readFileSync(path.join(__dirname, "..", "..", "media", "css", "tokens.css"), "utf8");
  const boards = tokens.slice(tokens.indexOf("/* --- 1. charter tokens"), tokens.indexOf("body.vscode-high-contrast:not(.vscode-high-contrast-light) {"));
  // Pure white and black are High Contrast's own foreground and background, not the charter's.
  const own = ["#FFFFFF", "#000000"];
  return [...new Set(boards.match(/#[0-9A-Fa-f]{6}\b/g) ?? [])].filter((hex) => !own.includes(hex.toUpperCase())).map((hex) => {
    const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));
    return `rgb(${r}, ${g}, ${b})`;
  });
}

// What the header draws in a High Contrast theme that the charter would colour, shadow, glow or rule.
const CHARTER_LEAKS = (charter: string[]) => `(() => {
  const charter = new Set(${JSON.stringify(charter)});
  const out = [];
  const header = document.querySelector('[data-block="header"]');
  for (const element of [header, ...header.querySelectorAll("*")]) {
    const style = getComputedStyle(element);
    const name = element.localName + "." + [...element.classList].join(".");
    for (const property of ["color", "background-color", "border-top-color", "border-bottom-color", "border-left-color", "border-right-color", "fill", "stroke"]) {
      const value = style.getPropertyValue(property).trim();
      if (charter.has(value)) out.push(name + " " + property + " " + value);
    }
    for (const property of ["box-shadow", "text-shadow", "background-image"]) {
      const value = style.getPropertyValue(property).trim();
      if (value && value !== "none") out.push(name + " " + property + " " + value);
    }
  }
  return out;
})()`;

for (const name of ["hc", "hcl"] as const) {
  test(`in ${name === "hc" ? "High Contrast" : "High Contrast Light"} the header draws no charter colour, shadow, glow or ruling, whatever the panel theme`, async (t) => {
    if (!hasChrome(t, "The High Contrast check")) return;
    assert.ok(THEMES[name], name);
    const address = await startChrome(t);
    assert.ok(address);
    for (const theme of ["auto", "dark", "light"]) {
      workspace(t, ["study-mpg"]);
      const store = memento();
      if (theme !== "auto") await store.update(THEME_KEY, theme);
      activate({ subscriptions: [], globalState: store } as never);
      recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
      await runCommand();
      const panel = panelOf();
      const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
      await page.evaluate(themed(name));
      await until(page.evaluate, `document.querySelector('[data-block="progress"]') && document.body.getAttribute("data-theme") === "${theme}"`);
      assert.deepEqual(await page.evaluate(CHARTER_LEAKS(charterColours())), [], `${theme}, popovers closed`);
      const nameInk = await page.evaluate(`getComputedStyle(document.querySelector('.ht-studyname')).color`);
      assert.equal(nameInk, name === "hcl" ? "rgb(41, 41, 41)" : "rgb(255, 255, 255)");
      for (const opener of ["more", "def"]) {
        await page.evaluate(`document.querySelector('[data-popover-opener="${opener}"]').click()`);
        await until(page.evaluate, `document.querySelector('[data-popover="${opener}"]')`);
        assert.deepEqual(await page.evaluate(CHARTER_LEAKS(charterColours())), [], `${theme}, ${opener} open`);
        await page.evaluate(`document.querySelector('[data-popover-opener="${opener}"]').click()`);
        await until(page.evaluate, `!document.querySelector('[data-popover]')`);
      }
      page.stop();
    }
  });
}

test("the opened final-test pill's hover adds the Exposures of the write journal (G-7)", async (t) => {
  if (!hasChrome(t, "The final-test pill")) return;
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), success({ ...keptState("18-done"), pills: { ...keptState("18-done").pills, final_test: { state: "opened", rows: 80, exposures: 3 } } }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-seal="opened"]')`);
  const [text, hover] = await page.evaluate(`[document.querySelector('[data-seal]').textContent, document.querySelector('[data-seal]').title]`);
  assert.equal(text, "Final test opened · once");
  assert.equal(hover, 'Opened once; every figure computed after it is marked "after the final test". 3 Exposures recorded (write journal)');
});

test("the changed final-test pill shows both the first opening time and the later changes (G-19)", async (t) => {
  assert.ok(hasChrome(t, "The final-test opening history"));
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const kept = keptState("18-done");
  const openedAt = "2026-02-01T10:12:34+00:00";
  recorder(t, success(keptObject("status-success")), success({
    ...kept, pills: { ...kept.pills, final_test: {
      state: "changed", rows: 80, exposures: 3, opened_at: openedAt, changed_after: ["fit.linear", "fit.variant:2"],
    } },
  }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-seal="changed"]')`);
  const [hover, when] = await page.evaluate(`[
    document.querySelector('[data-seal]').title, new Date(${JSON.stringify(openedAt)}).toLocaleString()
  ]`);
  assert.equal(hover, `Opened once, ${when}; every figure computed after it is marked "after the final test".\nOpened once; changed after the opening: the linear model, the second variant. 3 Exposures recorded (write journal)`);
});

test("the More menu and a failed refresh use the last read's Write sequence (G-2)", async (t) => {
  assert.ok(hasChrome(t, "The Write sequence check"));
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")), exit(6, JSON.stringify({
    ok: false, error: { code: "STUDY_CHANGED" },
  })));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="progress"]')`);
  await page.evaluate(`document.querySelector('[data-more]').click()`);
  const refresh = `document.querySelector('[data-refresh]')`;
  await until(page.evaluate, refresh);
  assert.equal(await page.evaluate(`${refresh}.textContent`), "Refresh · read just now, write 10 (Write sequence)");
  await page.evaluate(`${refresh}.click()`);
  const lastRead = `document.querySelector('[data-last-read]')`;
  await until(page.evaluate, lastRead);
  assert.equal(await page.evaluate(`${lastRead}.textContent`), "Last read at write 10 (Write sequence); the study could not be read now.");
});

test("the initial panel read keeps the defensibility checklist and the core's limit words", async (t) => {
  assert.ok(hasChrome(t, "The defensibility contents check"));
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  const opener = `document.querySelector('[data-popover-opener="def"]')`;
  await until(page.evaluate, opener);
  await page.evaluate(`${opener}.click()`);
  await until(page.evaluate, `document.querySelector('[data-popover="def"]')`);
  assert.equal(await page.evaluate(`document.querySelectorAll('[data-defensibility-checklist] li').length`), 5);
  const checklistLabel = `document.querySelector('[data-check="framing_in_your_words"]').lastChild`;
  assert.equal(await page.evaluate(`${checklistLabel}.textContent`), "The framing decisions, taken in your words");
  assert.equal(await page.evaluate(`document.querySelector('[data-def-limits-lead]').textContent`), "The study is defensible, with these limits:");
  const limit = `document.querySelector('[data-item="no_causality"] > span:first-child')`;
  assert.equal(await page.evaluate(`${limit}.textContent`), "Associations in observational data do not show that acting on a variable would change the outcome.");
  assert.deepEqual(calls[1].args.slice(-5), ["journey", `--study=${study}`, "--part=all", "--opening-history", "--json"]);
});

test("the claim table labels the recorded conclusion after a criterion revision", async (t) => {
  if (!hasChrome(t, "The claim table")) return;
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const study = keptState("18-done");
  study.criterion_revision = { note: "criterion revised after the final test was opened", status: "exploratory" };
  study.claims.conclusion = { ...study.claims.conclusion, status: "exploratory" };
  recorder(t, success(keptObject("status-success")), success(study));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="progress"]')`);
  assert.equal(await page.evaluate(`document.querySelector('table[data-block="criterion-revision"] caption')?.textContent`), "What the study can claim");
  assert.deepEqual(await page.evaluate(`Array.from(document.querySelectorAll('table[data-block="criterion-revision"] td'), cell => cell.textContent)`),
    ["exploratory", "criterion revised after the final test was opened"]);
  page.stop();
});
