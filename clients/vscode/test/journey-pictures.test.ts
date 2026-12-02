// T30: the fourteen pictures of block 1 ("The step in one picture"), drawn by media/components/stepcharts.ts in the built
// document and compared, element by element, with the English twin's fixture of each step's screen.
import { test } from "node:test";
import * as fs from "node:fs";
import * as path from "node:path";
import assert from "node:assert/strict";
import { renderHtml } from "../src/journey/html";
import { CHROME, opened, startChrome } from "./chrome";
import { IDENTITY, compare, region, keptState, renderState, twin, type DomRecord, type Span } from "./parity-harness";

// A picture's own elements in the twin's flat list: the svg.sc-pic record and the SVG records that follow it.
const SVG_TAGS = new Set(["svg", "g", "defs", "pattern", "rect", "line", "circle", "path", "text", "tspan", "polyline", "polygon", "title"]);
const PICTURE: Span = { from: (record) => record.classes.includes("sc-pic"), until: (record) => !SVG_TAGS.has(record.tag) };
// The harness's projection, applied to one drawing instead of the whole #app.
const PROJECT = `((node) => [node, ...node.querySelectorAll("*")].map((element) => {
  const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
  return { tag: element.localName, classes: [...element.classList], data,
    values: Object.fromEntries(${JSON.stringify(IDENTITY)}.filter((name) => data.includes(name)).map((name) => [name, element.getAttribute(name)])),
    text: [...element.childNodes].filter((child) => child.nodeType === Node.TEXT_NODE).map((child) => child.nodeValue).join("") };
}))`;

// The kept completed read supplies the fourteen step cards. The twin's declared counts give the picture comparison
// the same input as the old renderer. A separate panel check below uses the kept read's own counts.
type Picture = { kind: string; data: unknown; illustrative: boolean };
const CARDS: { step: string; picture: Picture }[] = keptState("18-done").cards.steps;
const TWIN_PARTITION_COUNTS = { development: 318, sealed: 80 };
// The old component's outerHTML for each kind (4ef4925), the oracle of geometry and attributes the fixtures do not record.
const GOLDEN: Record<string, string> = JSON.parse(fs.readFileSync(path.join(__dirname, "../../test/parity-pictures.golden.json"), "utf8")).pictures;

// Each picture's step screen. The models step runs without a pause, so no twin screen shows its picture in Now (the screen
// "10-models" shows the next step's): the golden outerHTML is its only reference.
const SCREENS: Record<string, string | null> = {
  row_card: "01-discover_data", moment_timeline: "02-prediction_time", variables_board: "03-feature_availability",
  partition_strip: "04-split", error_gap: "05-error_metric", criterion_bar: "06-success_criterion", quality_checks: "07-structural_eda",
  log_before_after: "08-preprocessing", trend_reading: "09-train_eda", mean_vs_line: null, line_misses_curve: "11-model_variant",
  one_se_rule: "12-model_choice", sealed_once: "13-final_test", dev_vs_final: "14-conclusion",
};

// The pictures drawn from made-up values carry "made-up example" in the twin. The engine flags four more as illustrative,
// schematic ones without values ("scenario assumption", "✎" or no mark), which the twin draws without it.
const MADE_UP = ["error_gap", "log_before_after", "trend_reading", "mean_vs_line", "line_misses_curve", "one_se_rule"];
const SCHEMATIC = ["moment_timeline", "criterion_bar", "quality_checks", "dev_vs_final"];

function expected(screen: string): DomRecord[] {
  const picture = region(twin(screen).current, PICTURE);
  assert.ok(picture.length > 1, `${screen} has a picture`);
  return picture;
}

test("each of the fourteen pictures of block 1 has the DOM and the accessible name of the twin's step screen", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The picture check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the picture check.");
  const evaluate = await opened(t, address, renderHtml(), 420, 700);

  const pictures = CARDS.map(({ picture }) =>
    picture.kind === "partition_strip" || picture.kind === "sealed_once"
      ? { ...picture, data: TWIN_PARTITION_COUNTS }
      : picture);
  const drawn = await evaluate(`(() => {
    const ctx = { format: Hypotrail.format };
    return ${JSON.stringify(pictures)}.map((picture) => {
      const node = Hypotrail.components.stepPicture(ctx, picture);
      document.body.appendChild(node);
      return {
        kind: picture.kind,
        dom: ${PROJECT}(node),
        html: node.outerHTML,
        hidden: node.getAttribute("aria-hidden"),
        role: node.getAttribute("role"),
        label: node.getAttribute("aria-label"),
        madeUp: node.textContent.includes("made-up example"),
      };
    });
  })()`);

  assert.deepEqual(drawn.map((picture: Picture) => picture.kind), Object.keys(SCREENS));
  for (const [index, picture] of drawn.entries()) {
    const screen = SCREENS[picture.kind];
    if (screen) assert.deepEqual(compare(picture.dom, expected(screen)), [], `${screen}: ${picture.kind}`);
    assert.equal(picture.html, GOLDEN[picture.kind], `${picture.kind}: the old component's markup`);
    // Block 1 is decorative beside its caption: hidden from assistive technology, with no role and no name of its own.
    assert.deepEqual([picture.hidden, picture.role, picture.label], ["true", null, null], picture.kind);
    assert.equal(picture.madeUp, MADE_UP.includes(picture.kind), `${picture.kind} and "made-up example"`);
    assert.equal(CARDS[index].picture.illustrative, [...MADE_UP, ...SCHEMATIC].includes(picture.kind), `${picture.kind} is illustrative`);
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

test("the panel pictures use the declared counts in the kept Split and Final test reads", async (t) => {
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the picture check.");
  const cases = [
    { state: "04-split-pause", development: "400 development" },
    { state: "16-final_test-pause", development: "400 · used to choose" },
  ];
  for (const { state, development } of cases) {
    const records = await renderState(t, address, keptState(state));
    const text = region(records, PICTURE).filter((record) => record.tag === "text").map((record) => record.text.join(""));
    assert.ok(text.includes(development), `${state} shows the declared development count`);
    assert.ok(text.includes("40"), `${state} shows the declared sealed count`);
  }
});
