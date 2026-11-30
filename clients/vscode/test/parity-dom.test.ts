import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { renderHtml } from "../src/journey/html";
import { CHROME, opened, startChrome } from "./chrome";
import { BRIEF, PICTURE, PREDICT, withDefensibility, withNow, withoutNoPicture, withoutSampleFolds, writeSequence } from "./journey-states";
import { BLOCKS, CHARTS, SCREENS, compare, excluding, region, renderScreen, syntheticState, twin } from "./parity-harness";

const fixture = path.join(__dirname, "../../../..", "tests/fixtures/parity/reference-en/01-discover_data.dom.json");
const { current, review } = JSON.parse(fs.readFileSync(fixture, "utf8"));

test("the journey document mounts like the reference and runs the guarded DOM helpers", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The journey DOM check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the journey DOM check.");
  const evaluate = await opened(t, address, renderHtml(), 420, 700, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({ postMessage: (message) => window.posted.push(message) });
  `);

  const mount = await evaluate(`(() => {
    const element = document.getElementById("app");
    return {
      tag: element.localName,
      classes: [...element.classList],
      data: element.getAttributeNames().filter((key) => key.startsWith("data-")),
      values: {},
      text: [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.nodeValue).join(""),
    };
  })()`);
  // T26a provides the shared mount. The header and subsequent views add their own projections.
  assert.deepEqual(mount, current[0]);
  assert.deepEqual(mount, review[0]);
  assert.deepEqual(await evaluate("window.posted"), [{ v: 2, type: "ready" }]);

  const result = await evaluate(`(() => {
    const unsafe = [{ style: "color:red" }, { innerHTML: "<i>Markup</i>" }, { ONCLICK: "alert(1)" }];
    const rejected = unsafe.map((attrs) => {
      try { Hypotrail.el("button", attrs); return false; } catch { return true; }
    });
    let clicks = 0;
    const button = Hypotrail.el("button", { onclick: () => clicks++, css: { width: "11px" } }, ["<i>Text</i>"]);
    button.click();
    const marker = Hypotrail.svg("circle", { fill: "accent" });
    window.dispatchEvent(new MessageEvent("message", { data: { v: 2, type: "load_error", view: null, message: "Bad input", detail: "" } }));
    return {
      rejected,
      clicks,
      width: button.style.width,
      text: button.textContent,
      descendants: button.childElementCount,
      marker: [...marker.classList],
      mount: [document.querySelector("[data-load-error] .title").textContent, document.querySelector("[data-error-message]").textContent],
      numeric: Hypotrail.format.number(2.5, "int"),
    };
  })()`);
  assert.deepEqual(result, {
    rejected: [true, true, true],
    clicks: 1,
    width: "11px",
    text: "<i>Text</i>",
    descendants: 0,
    marker: ["ht-fill-accent"],
    mount: ["The panel could not read the study.", "Bad input"],
    numeric: "2",
  });
});

// T27: the sticky header of every screen, current and review, equals the twin's: element by element, word for word, and each
// number as displayed. The states are synthetic until T19b keeps the walk's reads (D-136). The defensibility count is the
// core's (T19c): the synthetic states lack it, so the pill's number is set apart here and checked below on states that carry
// the old engine's count.
test("on every screen of the twin, the header equals the reference's, current and review", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The journey DOM check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the header's DOM check.");
  for (const screen of SCREENS) {
    const reference = twin(screen.id);
    for (const view of ["current", "review"] as const) {
      const build = region(await renderScreen(t, address, screen, view, syntheticState), BLOCKS.header);
      const expected = region(reference[view], BLOCKS.header);
      assert.ok(expected.length > 20, `${screen.id} ${view}`);
      const pill = expected.findIndex((record) => record.data.includes("data-defensibility"));
      const differences = compare(build, expected).filter((difference) => !(difference.check === "number" && difference.index === pill));
      assert.deepEqual(differences, [], `${screen.id} ${view}`);
    }
  }
});

test("pending T19c: with the core's defensibility count, the header's numbers equal the reference's too", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The journey DOM check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address);
  for (const screen of SCREENS) {
    for (const view of ["current", "review"] as const) {
      const build = region(await renderScreen(t, address, screen, view, withDefensibility), BLOCKS.header);
      assert.deepEqual(compare(build, region(twin(screen.id)[view], BLOCKS.header)), [], `${screen.id} ${view}`);
    }
  }
});

// T29: the whole document of every screen, outside the charts, the picture, the brief and "Predict before you look", matches the
// twin's up to the path: the header, To handle, Since and Now. The first difference comes at or after the path (T34), or at
// the end's Now (T38).
test("on every screen, the whole document matches the twin's up to the path, outside the charts", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The journey DOM check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address);
  const early: Record<string, unknown> = {};
  for (const screen of SCREENS) {
    const spans = [CHARTS, PICTURE, BRIEF, PREDICT];
    const reference = writeSequence(withoutSampleFolds(excluding(twin(screen.id).current, spans)));
    const build = withoutNoPicture(excluding(await renderScreen(t, address, screen, "current", withNow), spans));
    const stop = screen.id === "15-done" ? reference.findIndex((record) => record.values["data-block"] === "now")
      : reference.findIndex((record) => record.values["data-block"] === "path");
    const first = compare(build, reference)[0];
    if (first !== undefined && first.index < stop) early[screen.id] = first;
  }
  assert.deepEqual(early, {});
});
