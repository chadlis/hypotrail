import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { assertT29AcceptedDifferences, observeT29Differences, t29PreOpeningViews, type ObservedView } from "./parity-t29-accepted";
import { type DomRecord } from "./parity-harness";

const empty = { differences: [] };
const baseline = JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json"), "utf8"))
  .scopes.now as Record<string, ObservedView>;
const record = (tag: string, text: string, values: Record<string, string> = {}): DomRecord =>
  ({ tag, text, values, classes: [], data: Object.keys(values) });

test("the recorded list rejects a planted difference on a previously matching view", () => {
  const build = [record("p", "One more difference.", { "data-anchor": "now" })];
  const reference = [record("p", "One sentence.", { "data-anchor": "now" })];
  const planted = observeT29Differences("now", build, reference);
  assert.deepEqual(planted.differences, [
    { check: "text", index: 0, buildIndex: 0, anchor: "now", build: "One more difference.", reference: "One sentence." },
  ]);
  assertT29AcceptedDifferences("now", baseline);
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, "02-prediction_time review": planted }));
});

test("the recorded list still rejects a changed or removed exact difference", () => {
  const key = "01-discover_data current";
  const original = baseline[key];
  const [first, ...rest] = original.differences;
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, [key]: empty }));
  const changed = { ...original, differences: [{ ...first, build: "401" }, ...rest] };
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, [key]: changed }));
});

test("reports the changed element and text after the structural mismatch", () => {
  const reference = [record("span", "Old element."), record("p", "Reference text.")];
  const build = [record("div", "New element."), record("p", "Build text.")];
  assert.deepEqual(observeT29Differences("now", build, reference).differences, [
    {
      check: "structure", index: 0, buildIndex: 0, anchor: null,
      reference: "span", build: "div", referenceRecord: reference[0], buildRecord: build[0],
    },
    { check: "text", index: 1, buildIndex: 1, anchor: null, reference: "Reference text.", build: "Build text." },
  ]);
});

test("compares Path and the document tail", () => {
  const before = record("p", "Before.");
  const marker = record("section", "", { "data-block": "path", "data-anchor": "path" });
  const reference = [before, marker, record("p", "Later."), record("footer", "Two limits.")];
  const build = [before, marker, record("p", "Different later."), record("footer", "Three limits.")];
  assert.deepEqual(observeT29Differences("document", build, reference).differences, [
    { check: "text", index: 2, buildIndex: 2, anchor: "path", reference: "Later.", build: "Different later." },
    { check: "text", index: 3, buildIndex: 3, anchor: null, reference: "Two limits.", build: "Three limits." },
  ]);
});

test("aligns surviving records after a deletion and itemizes missing Path and tail records", () => {
  const intro = record("p", "Before.");
  const marker = record("section", "", { "data-block": "path", "data-anchor": "path" });
  const footer = record("footer", "Footer.");
  const reference = [intro, record("aside", "Unavailable."), footer, marker, record("p", "Path text.")];
  const build = [intro, footer];
  assert.deepEqual(observeT29Differences("document", build, reference).differences, [
    {
      check: "structure", index: 1, buildIndex: null, anchor: null,
      reference: "aside", build: null, referenceRecord: reference[1], buildRecord: null,
    },
    {
      check: "structure", index: 3, buildIndex: null, anchor: "path",
      reference: "section[data-block=path][data-anchor=path]", build: null, referenceRecord: reference[3], buildRecord: null,
    },
    {
      check: "structure", index: 4, buildIndex: null, anchor: "path",
      reference: "p", build: null, referenceRecord: reference[4], buildRecord: null,
    },
  ]);
});

test("reports an extra record without shifting the aligned number comparison", () => {
  const intro = record("p", "Before.");
  const reference = [intro, record("p", "Count: 318.")];
  const build = [intro, record("aside", "An extra record."), record("p", "Count: 400.")];
  assert.deepEqual(observeT29Differences("document", build, reference).differences, [
    {
      check: "structure", index: null, buildIndex: 1, anchor: null,
      reference: null, build: "aside", referenceRecord: null, buildRecord: build[1],
    },
    { check: "number", index: 1, buildIndex: 2, anchor: null, numberIndex: 0, reference: "318", build: "400" },
  ]);
});

test("distinguishes an identical numeric difference in two different slots", () => {
  const view = (text: string) => [record("p", text)];
  const reference = view("Samples: 318, 318.");
  const first = observeT29Differences("document", view("Samples: 400, 318."), reference);
  const second = observeT29Differences("document", view("Samples: 318, 400."), reference);
  assert.equal(first.differences[0].check === "number" && first.differences[0].numberIndex, 0);
  assert.equal(second.differences[0].check === "number" && second.differences[0].numberIndex, 1);
});

test("keeps literal number markers distinct from displayed numbers", () => {
  for (const [build, reference] of [["Run 1", "Run #"], ["Pair #, 1", "Pair 1, #"]]) {
    const { differences } = observeT29Differences("document", [record("p", build)], [record("p", reference)]);
    assert.deepEqual(differences, [{ check: "text", index: 0, buildIndex: 0, anchor: null, build, reference }]);
  }
});

test("distinguishes DOM structures that share a display label", () => {
  const withOneClass = { ...record("p", ""), classes: ["a.b"] };
  const withTwoClasses = { ...record("p", ""), classes: ["a", "b"] };
  const withOneAttribute = record("p", "", { "data-chart": "chart][data-slot" });
  const withTwoAttributes = { ...record("p", "", { "data-chart": "chart" }), data: ["data-chart", "data-slot"] };
  for (const [build, reference] of [[withOneClass, withTwoClasses], [withOneAttribute, withTwoAttributes]]) {
    const { differences } = observeT29Differences("document", [build], [reference]);
    assert.equal(differences.length, 1);
    const [difference] = differences;
    assert.equal(difference.check, "structure");
    assert.equal(difference.build, difference.reference);
    assert.deepEqual(difference.buildRecord, build);
    assert.deepEqual(difference.referenceRecord, reference);
  }
});

test("rejects omission of a compared view with no recorded differences", () => {
  const name = "02-prediction_time review";
  const complete: Record<string, ObservedView> = { ...baseline, [name]: empty };
  assertT29AcceptedDifferences("now", complete);
  delete complete[name];
  assert.throws(() => assertT29AcceptedDifferences("now", complete), /02-prediction_time review/);
});

test("aligns the last count with development rows after a reference-only bands count", () => {
  const count = (text: string) => ({ ...record("data", text), data: ["data-path", "data-result-id", "data-value"] });
  const lead = record("span", "The split reading.");
  const bold = record("b", "");
  const tail = record("p", "What we conclude.");
  const build = [lead, bold, count("40"), bold, count("400"), tail];
  const reference = [lead, bold, count("80"), bold, count("5"), bold, count("318"), tail];
  const { differences } = observeT29Differences("document", build, reference);
  assert.deepEqual(differences.filter((difference) => difference.check === "number").map(
    ({ build, reference }) => [build, reference],
  ), [["40", "80"], ["400", "318"]]);
  assert.ok(differences.some((difference) => difference.check === "structure" && difference.referenceRecord?.text === "5"));
});

test("derives coverage from the sealed view states independently of the differences file", () => {
  assert.equal(t29PreOpeningViews.now.length, 25);
  assert.equal(t29PreOpeningViews.document.length, 13);
  assert.ok(t29PreOpeningViews.now.includes("13-final_test current"));
  assert.ok(!t29PreOpeningViews.now.includes("13-final_test review"));
  assert.ok(!t29PreOpeningViews.now.includes("14-conclusion current"));
  assert.ok(!t29PreOpeningViews.document.includes("14-conclusion"));
  for (const name of ["01-discover_data", "12-model_choice"]) {
    assert.ok(t29PreOpeningViews.document.includes(name));
    const document = Object.fromEntries(t29PreOpeningViews.document.filter((key) => key !== name).map((key) => [key, empty]));
    assert.throws(() => assertT29AcceptedDifferences("document", document), new RegExp(name));
  }
});

test("keeps the identical footer strict after different preceding anchors", () => {
  const marker = record("article", "", { "data-anchor": "now" });
  const drawer = record("details", "", { "data-anchor": "tools:how" });
  const footer = record("footer", "");
  const line = record("p", "Panel and engine versions.");
  const reference = [marker, drawer, footer, line];
  const build = [marker, footer, line];
  assert.deepEqual(observeT29Differences("document", build, reference).differences, [{
    index: 1, buildIndex: null, anchor: "tools:how", check: "structure",
    build: null, reference: "details[data-anchor=tools:how]", buildRecord: null, referenceRecord: drawer,
  }]);
  assert.ok(observeT29Differences("document", [...build.slice(0, -1), record("p", "Changed footer.")], reference)
    .differences.some((difference) => difference.check === "text" && difference.build === "Changed footer."));
});
