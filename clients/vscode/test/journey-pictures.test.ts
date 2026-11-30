// T30: the fourteen pictures of block 1 ("The step in one picture"), drawn by media/components/stepcharts.ts in the built
// document and compared, element by element, with the English twin's fixture of each step's screen.
import { test } from "node:test";
import * as fs from "node:fs";
import assert from "node:assert/strict";
import { renderHtml } from "../src/journey/html";
import { CHROME, opened, startChrome } from "./chrome";
import { PROJECT, fixture, svgSlice, type Projected } from "./parity-projection";

// Each step's screen, its picture's kind and data as the engine's step card gives them (old step_cards.py PICTURES), with the
// twin's counts: 318 development rows and 80 sealed rows. The models step runs without a pause, so no twin screen shows its
// picture in Now (the screen "10-models" shows the next step's): its expected list is MEAN_VS_LINE below.
const COUNTS = { development: 318, sealed: 80 };
const SCREENS: [string, string, Record<string, number> | null][] = [
  ["01-discover_data", "row_card", null],
  ["02-prediction_time", "moment_timeline", null],
  ["03-feature_availability", "variables_board", null],
  ["04-split", "partition_strip", COUNTS],
  ["05-error_metric", "error_gap", null],
  ["06-success_criterion", "criterion_bar", null],
  ["07-structural_eda", "quality_checks", null],
  ["08-preprocessing", "log_before_after", null],
  ["09-train_eda", "trend_reading", null],
  ["", "mean_vs_line", null],
  ["11-model_variant", "line_misses_curve", null],
  ["12-model_choice", "one_se_rule", null],
  ["13-final_test", "sealed_once", COUNTS],
  ["14-conclusion", "dev_vs_final", null],
];

// The pictures drawn from made-up values carry "made-up example" in the twin; the schematic ones (no values) do not.
const MADE_UP = ["error_gap", "log_before_after", "trend_reading", "mean_vs_line", "line_misses_curve", "one_se_rule"];

// The models step's picture, in the fixtures' projection: the old component's output, which the new one reproduces byte for
// byte (outerHTML compared out of CI against 4ef4925's stepcharts.js for all fourteen kinds).
const MEAN_VS_LINE: [string, string, string][] = [
  ["svg", "sc-svg sc-pic", ""], ["line", "sc-s-faint", ""], ["line", "sc-s-faint", ""],
  ...Array.from({ length: 10 }, (): [string, string, string] => ["circle", "sc-f-ink", ""]),
  ["line", "sc-s-faint", ""], ["text", "sc-f-faint", "mean"], ["line", "sc-s-now", ""], ["text", "sc-f-now", "line"],
  ["text", "sc-f-faint", "made-up example"],
];

function expected(screen: string): Projected[] {
  if (!screen) return MEAN_VS_LINE.map(([tag, classes, text]) => ({ tag, classes: classes.split(" "), data: [], values: {}, text }));
  const { current } = fixture(screen);
  const start = current.findIndex((element) => element.classes.includes("sc-pic"));
  assert.ok(start > 0, `${screen} has a picture`);
  return svgSlice(current, start);
}

test("each of the fourteen pictures of block 1 has the DOM and the accessible name of the twin's step screen", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The picture check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the picture check.");
  const evaluate = await opened(t, address, renderHtml(), 420, 700);

  const drawn = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format };
    const screens = ${JSON.stringify(SCREENS)};
    return screens.map(([, kind, data]) => {
      const node = Hypotrail.components.stepPicture(ctx, { kind, data, caption: "", more: "", illustrative: true });
      document.body.appendChild(node);
      return {
        kind,
        dom: ${PROJECT}(node),
        hidden: node.getAttribute("aria-hidden"),
        role: node.getAttribute("role"),
        label: node.getAttribute("aria-label"),
        viewBox: node.getAttribute("viewBox"),
        madeUp: node.textContent.includes("made-up example"),
      };
    });
  })()`);

  assert.equal(drawn.length, 14);
  for (const [index, [screen, kind]] of SCREENS.entries()) {
    const picture = drawn[index];
    assert.deepEqual(picture.dom, expected(screen), `${screen || "no screen"}: ${kind}`);
    // Block 1 is decorative beside its caption: hidden from assistive technology, with no role and no name of its own.
    assert.deepEqual([picture.hidden, picture.role, picture.label, picture.viewBox], ["true", null, null, "0 0 130 90"], kind);
    assert.equal(picture.madeUp, MADE_UP.includes(kind), `${kind} and "made-up example"`);
  }
});

test("a picture kind the panel does not draw gives no drawing, and missing counts are drawn as an ellipsis", async (t) => {
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the picture check.");
  const evaluate = await opened(t, address, renderHtml(), 420, 700);
  const result = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format };
    const strip = Hypotrail.components.stepPicture(ctx, { kind: "partition_strip", data: null });
    const once = Hypotrail.components.stepPicture(ctx, { kind: "sealed_once", data: { development: "318", sealed: NaN } });
    return {
      unknown: Hypotrail.components.stepPicture(ctx, { kind: "rate_bar", data: null }),
      none: Hypotrail.components.stepPicture(ctx, null),
      strip: [...strip.querySelectorAll("text")].map((node) => node.textContent),
      once: [...once.querySelectorAll("text")].map((node) => node.textContent),
    };
  })()`);
  assert.equal(result.unknown, null);
  assert.equal(result.none, null);
  assert.deepEqual(result.strip, ["… development", "…", "sealed", "counts only"]);
  assert.deepEqual(result.once, ["… · used to choose", "…", "read once", "sealed"]);
});
