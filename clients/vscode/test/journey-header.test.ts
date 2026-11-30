// T27: the sticky header (C-1, spec 5.4): the page model of its pills and progress, the theme choice kept across a reload, and
// High Contrast without charter colour. The header's DOM check on every screen of the twin is in parity-dom.test.ts.
// The states are the synthetic ones of tests/fixtures/parity/synthetic/ (D-136: built on them, accepted on T19b's kept reads).
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { activate } from "../src/extension";
import { THEME_KEY } from "../src/journey/controller";
import { pageModel } from "../src/journey/models/page";
import { hasChrome, startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { withDefensibility } from "./journey-states";
import { syntheticState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { THEMES, themed } from "./themes";


test("the page model places the pills and the progress of a read", () => {
  const model = pageModel.toPageModel({ ...withDefensibility("04-split-pause"), study: "/s/study-mpg" }, { stage: "v3" });
  assert.equal(model.header.study, "/s/study-mpg");
  assert.deepEqual(model.header.seal, { kind: "sealed", rows: 80, changedAfter: [], openingTime: null, exposures: 0, demo: false });
  assert.equal(model.header.defensibility.kind, "pending");
  assert.equal(model.header.defensibility.count, 4);
  assert.equal(model.progress.mode, "steps");
  assert.deepEqual([model.progress.index, model.progress.total, model.progress.momentTitle], [4, 14, "Frame the change"]);
  assert.deepEqual(model.progress.groups.map((group: any) => group.segments.length), [6, 3, 3, 2]);
  assert.deepEqual(model.progress.groups[0].segments.map((segment: any) => segment.state), ["done", "done", "done", "current", "todo", "todo"]);
  const end = pageModel.toPageModel(syntheticState("18-done"));
  assert.equal(end.progress.mode, "done");
  assert.equal(end.header.seal?.kind, "opened");
  // Without the core's count, the points still to do are counted.
  assert.equal(pageModel.toPageModel(syntheticState("04-split-pause")).header.defensibility.count, 4);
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
  recorder(t, success(keptObject("status-success")), success(withDefensibility("04-split-pause")));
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

for (const name of ["hc", "hcl"] as const) {
  test(`in ${name === "hc" ? "High Contrast" : "High Contrast Light"} the header draws no charter colour, shadow, glow or ruling`, async (t) => {
    if (!hasChrome(t, "The High Contrast check")) return;
    assert.ok(THEMES[name], name);
    workspace(t, ["study-mpg"]);
    activate({ subscriptions: [] } as never);
    recorder(t, success(keptObject("status-success")), success(withDefensibility("04-split-pause")));
    await runCommand();
    const panel = panelOf();
    const address = await startChrome(t);
    assert.ok(address);
    const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
    await page.evaluate(themed(name));
    await until(page.evaluate, `document.querySelector('[data-block="progress"]')`);
    const found = await page.evaluate(`(() => {
      const charter = new Set(${JSON.stringify(charterColours())});
      const out = [];
      const header = document.querySelector('[data-block="header"]');
      for (const element of [header, ...header.querySelectorAll("*")]) {
        const style = getComputedStyle(element);
        for (const property of ["color", "background-color", "border-top-color", "border-bottom-color", "border-left-color", "border-right-color", "fill", "stroke"]) {
          const value = style.getPropertyValue(property).trim();
          if (charter.has(value)) out.push(element.localName + "." + [...element.classList].join(".") + " " + property + " " + value);
        }
        // A ring drawn as a spread without blur (the current step's mark) is an outline; a blurred shadow, a glow or a ruling is not.
        const blurred = (shadow) => shadow.split(/,(?![^(]*\\))/).some((one) => {
          const lengths = one.replace(/rgba?\\([^)]*\\)/, "").trim().split(/\\s+/).map(parseFloat);
          return (lengths[2] || 0) > 0;
        });
        for (const property of ["box-shadow", "text-shadow", "background-image"]) {
          const value = style.getPropertyValue(property).trim();
          if (value && value !== "none" && (property === "background-image" || blurred(value))) {
            out.push(element.localName + "." + [...element.classList].join(".") + " " + property + " " + value);
          }
        }
      }
      return out;
    })()`);
    assert.deepEqual(found, []);
  });
}
