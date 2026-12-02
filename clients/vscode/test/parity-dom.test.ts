import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { renderHtml } from "../src/journey/html";
import { CHROME, opened, startChrome } from "./chrome";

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
      text: element.textContent,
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
    window.dispatchEvent(new MessageEvent("message", { data: { v: 2, type: "load_error", message: "Bad input" } }));
    return {
      rejected,
      clicks,
      width: button.style.width,
      text: button.textContent,
      descendants: button.childElementCount,
      marker: [...marker.classList],
      mount: document.getElementById("app").textContent,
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
    mount: "",
    numeric: "2",
  });
});
