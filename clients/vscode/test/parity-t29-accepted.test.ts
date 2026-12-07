import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { isDeepStrictEqual } from "node:util";
import { assertT29AcceptedDifferences, assertT29FinalScope, observeT29ScopedDifferences, observeT29Differences, t29PreOpeningViews, t29ReplayLoader, type ObservedView } from "./parity-t29-accepted";
import { type DomRecord } from "./parity-harness";

const empty = { differences: [] };
type GapSet = { ticket: number; observations: Record<"now" | "document", Record<string, ObservedView["differences"]>>
  & { path?: Record<string, ObservedView["differences"]>; end?: Record<string, ObservedView["differences"]> } };
const manifest = JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json"), "utf8")) as {
  scopes: Record<"now" | "document", Record<string, ObservedView>> & { path?: Record<string, ObservedView> };
  provisionalProductGaps?: GapSet[];
  ownerAcceptedProductGaps?: (GapSet & { ownerSignature: string })[];
};
// The comparisons accept the records of both lists; only the provisional list keeps the final walk open.
const productGaps: GapSet[] = [...(manifest.ownerAcceptedProductGaps ?? []), ...(manifest.provisionalProductGaps ?? [])];
const baseline = Object.fromEntries(Object.entries(manifest.scopes.now).map(([view, { differences }]) => [view, {
  differences: [...differences, ...productGaps.flatMap(({ observations }) => observations.now[view] ?? [])],
}]));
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

test("rejects omission of a compared view with no listed differences", () => {
  const name = "02-prediction_time review";
  // Its only records are product gaps (#586's copy button, #589's owner changes).
  const gaps = productGaps.flatMap(({ observations }) => observations.now[name] ?? []);
  const complete: Record<string, ObservedView> = { ...baseline, [name]: { differences: gaps } };
  assertT29AcceptedDifferences("now", complete);
  assert.throws(() => assertT29AcceptedDifferences("now", { ...complete, [name]: empty }), /02-prediction_time review/);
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
  assert.deepEqual(t29PreOpeningViews.path, t29PreOpeningViews.now.filter((view) => view.endsWith(" review")));
  assert.equal(t29PreOpeningViews.path.length, 12);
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

test("the owning-slice comparison keeps Path, Since, Now, and the footer strict", () => {
  const name = "12-model_choice";
  const since = record("details", "", { "data-block": "since" });
  const now = record("section", "", { "data-block": "now" });
  const path = record("section", "", { "data-block": "path" });
  const heading = record("h2", "The path");
  const footer = record("footer", "");
  const line = record("p", "Panel and engine versions.");
  const reference = [since, now, path, heading, footer, line];

  assert.deepEqual(observeT29ScopedDifferences("document", name, reference, reference), empty);
  const withoutPath = observeT29ScopedDifferences("document", name, [since, now, footer, line], reference);
  assert.deepEqual(withoutPath.differences.map((difference) => difference.reference), ["section[data-block=path]", "h2"]);
  const changed = observeT29ScopedDifferences(
    "document", name, [now, path, record("h2", "Another path"), footer, record("p", "A different footer.")], reference,
  );
  assert.equal(changed.differences.length, 3);
  assert.ok(changed.differences.some((difference) => difference.reference === "details[data-block=since]"));
  assert.ok(changed.differences.some((difference) => difference.reference === heading.text && difference.index === 3));
  assert.ok(changed.differences.some((difference) => difference.reference === line.text && difference.index === 5));
});

test("the data and deliverables drawers are compared strictly, and unrecognized drawers stay strict", () => {
  const data = record("details", "", { "data-anchor": "tools:data" });
  const dataSummary = record("summary", "The data");
  const known = record("details", "", { "data-anchor": "tools:deliverables" });
  const arrived = record("summary", "Deliverables");
  const unknown = record("details", "", { "data-anchor": "tools:unexpected" });
  const footer = record("footer", "");
  const name = "12-model_choice";
  const reference = [data, dataSummary, known, arrived, unknown, footer];
  assert.deepEqual(observeT29ScopedDifferences("document", name, [data, dataSummary, known, arrived, unknown, footer], reference), empty);
  const observed = observeT29ScopedDifferences("document", name, [footer], reference);
  assert.deepEqual(observed.differences.map((difference) => difference.reference), [
    "details[data-anchor=tools:data]", "summary", "details[data-anchor=tools:deliverables]", "summary",
    "details[data-anchor=tools:unexpected]",
  ]);
  const renamed = observeT29ScopedDifferences("document", name, [data, record("summary", "Data"), known, arrived, unknown, footer], reference);
  assert.deepEqual(renamed.differences, [{ check: "text", index: 1, buildIndex: 1, anchor: "tools:data", build: "Data", reference: "The data" }]);
});

test("scoping refuses post-opening views and the final walk names no region left out of the strict comparison", () => {
  assert.throws(() => observeT29ScopedDifferences("document", "14-conclusion", [], []), /sealed/);
  assert.throws(() => assertT29FinalScope(), (error) => /provisional product observations/.test(String(error))
    && !/Discovery reading|T31|T38|The data|Deliverables/.test(String(error)));
});

test("the step 1 Discovery reading is compared strictly, record by record, on both sides", () => {
  const evidence = { ...record("div", ""), classes: ["card", "sc-ev"] };
  const question = { ...record("span", "Q2"), classes: ["sc-qn"] };
  const heading = record("h4", "Could a split separate a row from its twin?");
  const reading = { ...record("div", ""), classes: ["sc-readx"], data: ["data-reading"] };
  const see = record("span", "Distinct values of car name: 254.");
  const how = { ...record("details", ""), classes: ["sc-f"] };
  const howSummary = record("summary", "How to read it");
  const columns = record("summary", "The 9 columns and their meaning");
  const pending = { ...record("p", "Not computed yet."), classes: ["sc-pending"] };
  const limit = record("section", "", { "data-block": "limit" });
  const reference = [how, columns, evidence, question, heading, reading, see, how, howSummary, limit];
  for (const [scope, name] of [["now", "01-discover_data current"], ["document", "01-discover_data"]] as const) {
    assert.deepEqual(observeT29ScopedDifferences(scope, name, reference, reference), empty, name);
    const changed = observeT29ScopedDifferences(scope, name, reference.map((each) => each === see ? record("span", "Distinct values of car name: 3.") : each), reference);
    assert.deepEqual(changed.differences.map(({ check, build, reference }) => [check, build, reference]), [["number", "3", "254"]], name);
    const unread = observeT29ScopedDifferences(scope, name, [evidence, question, heading, pending, limit], reference);
    assert.deepEqual(unread.differences.map(({ check, build, reference }) => [check, build, reference]), [
      ["structure", null, "details.sc-f"], ["structure", null, "summary"],
      ["structure", "p.sc-pending", "div.sc-readx[data-reading]"], ["structure", null, "span"], ["structure", null, "details.sc-f"],
      ["structure", null, "summary"],
    ], name);
  }
});

test("document 12 uses the matched history and the Now views keep their ordinary input", () => {
  const calls: string[] = [];
  const sources = {
    kept(state: string) {
      calls.push(`kept:${state}`);
      return { pills: { final_test: { state: "sealed" } } };
    },
    matchedSince(state: string) {
      calls.push(`since:${state}`);
      return { pills: { final_test: { state: "sealed" } } };
    },
  };
  t29ReplayLoader("document", "12-model_choice", sources)("14-model_choice-pause");
  t29ReplayLoader("now", "12-model_choice current", sources)("14-model_choice-pause");
  t29ReplayLoader("document", "11-model_variant", sources)("12-model_variant-pause");
  assert.deepEqual(calls, ["since:14-model_choice-pause", "kept:14-model_choice-pause", "kept:12-model_variant-pause"]);
  assert.throws(() => t29ReplayLoader("document", "14-conclusion", sources), /sealed/);
  assert.throws(() => t29ReplayLoader("document", "12-model_choice", sources)("17-conclusion-pause"), /sealed/);
});

test("the model-choice comparison rejects a changed last observation", () => {
  const view = "12-model_choice current";
  const original = baseline[view].differences;
  const [last] = original.slice(-1);
  assertT29AcceptedDifferences("now", baseline);
  assert.throws(() => assertT29AcceptedDifferences("now", {
    ...baseline,
    [view]: { differences: [...original.slice(0, -1), { ...last, reference: "Unexpected model-choice observation." }] },
  }), /12-model_choice current/);
  assert.throws(() => assertT29AcceptedDifferences("now", {
    ...baseline, [view]: { differences: original.slice(0, -1) },
  }), /12-model_choice current/);
});

test("every chart of steps 1 to 14 is compared like any other record, and one outside a numbered Now step is refused", () => {
  const wrapper = { ...record("div", "", { "data-chart": "folds" }), classes: ["sc-chart"] };
  const drawn = { ...record("svg", ""), classes: ["sc-svg"] };
  const reading = { ...record("div", ""), classes: ["sc-readx"], data: ["data-reading"] };
  const line = record("p", "What we see.");
  const heading = (step: number) => ({ ...record("h2", `Now · Step ${step}/14`), classes: ["sc-nowh"] });
  const reference = [wrapper, drawn, reading, line];
  // The charts of steps 1 to 14 have landed (T31, T32, T33a, T33b): a chart of step 4, 9, 11, 12 or 13 is compared like any
  // other record.
  for (const [view, step] of [["13-final_test current", 13], ["12-model_choice review", 12]] as const) {
    const shown = [heading(step), ...reference];
    assert.deepEqual(observeT29ScopedDifferences("now", view, shown, shown), empty);
    assert.deepEqual(observeT29ScopedDifferences("now", view, [heading(step), wrapper, reading, line], shown).differences
      .map(({ check, build, reference }) => ({ check, build, reference })), [{ check: "structure", build: null, reference: "svg.sc-svg" }]);
  }
  const split = [heading(4), ...reference];
  assert.deepEqual(observeT29ScopedDifferences("now", "04-split current", split, split), empty);
  const exploration = [heading(9), ...reference];
  assert.deepEqual(observeT29ScopedDifferences("now", "08-preprocessing review", exploration, exploration), empty);
  assert.deepEqual(observeT29ScopedDifferences("now", "08-preprocessing review", [heading(9), wrapper, reading, line], exploration).differences
    .map(({ check, build, reference }) => ({ check, build, reference })), [{ check: "structure", build: null, reference: "svg.sc-svg" }]);
  const variants = [heading(11), ...reference];
  assert.deepEqual(observeT29ScopedDifferences("now", "11-model_variant current", variants, variants), empty);
  assert.deepEqual(observeT29ScopedDifferences("now", "11-model_variant current", [heading(11), wrapper, reading, line], variants).differences
    .map(({ check, build, reference }) => ({ check, build, reference })), [{ check: "structure", build: null, reference: "svg.sc-svg" }]);
  assert.deepEqual(observeT29ScopedDifferences("now", "04-split current", [heading(4), wrapper, reading, line], split).differences
    .map(({ check, build, reference }) => ({ check, build, reference })), [{ check: "structure", build: null, reference: "svg.sc-svg" }]);
  const document = [heading(12), ...reference];
  assert.deepEqual(observeT29ScopedDifferences("document", "12-model_choice", document, document), empty);
  assert.throws(() => observeT29ScopedDifferences("now", "04-split current", reference, reference), /outside a numbered Now step/);

  // A chart outside a numbered Now step is set apart on both sides: the build may leave its slot empty.
  assert.deepEqual(observeT29ScopedDifferences("now", "04-split current", [wrapper, reading, line], reference), empty);
  const changed = observeT29ScopedDifferences("now", "04-split current", [wrapper, reading, record("p", "Changed.")], reference);
  assert.deepEqual(changed.differences, [
    { check: "text", index: 1, buildIndex: 1, anchor: null, build: "Changed.", reference: "What we see." },
  ]);
});

test("the picture of block 1 is compared with the twin's, record by record", () => {
  const idea = { ...record("div", ""), data: ["data-picture"] };
  const picture = { ...record("svg", ""), classes: ["sc-svg", "sc-pic"] };
  const caption = record("div", "");
  const line = record("p", "What we see.");
  const withPicture = [idea, picture, record("text", "318 development"), caption, line];
  assert.deepEqual(observeT29ScopedDifferences("now", "04-split current", withPicture, withPicture), empty);
  const counted = [idea, picture, record("text", "400 development"), caption, line];
  assert.deepEqual(observeT29ScopedDifferences("now", "04-split current", counted, withPicture).differences, [
    { check: "number", numberIndex: 0, index: 2, buildIndex: 2, anchor: null, build: "400", reference: "318" },
  ]);
  const missing = observeT29ScopedDifferences("now", "04-split current", [idea, caption, line], withPicture).differences;
  assert.deepEqual(missing.map(({ check, build, reference }) => [check, build, reference]), [
    ["structure", null, "svg.sc-svg.sc-pic"],
    ["structure", null, "text"],
  ]);
});

test("a chart on a review view is compared strictly whatever step its Now card shows", () => {
  const heading = (step: number) => ({ ...record("h2", `Now · Step ${step}/14`), classes: ["sc-nowh"] });
  const wrapper = { ...record("div", "", { "data-chart": "residual_by_feature" }), classes: ["sc-chart"] };
  const drawn = { ...record("svg", ""), classes: ["sc-svg"] };
  const reading = { ...record("div", ""), classes: ["sc-readx"], data: ["data-reading"] };
  const review = [heading(11), wrapper, drawn, reading];
  assert.deepEqual(observeT29ScopedDifferences("now", "09-train_eda review", review, review).differences, []);
  // The same screen's chart under a step 12 heading is a chart of steps 12 to 14, compared strictly since T33b.
  const later = [heading(12), wrapper, drawn, reading];
  assert.deepEqual(observeT29ScopedDifferences("now", "09-train_eda review", later, later).differences, []);
  assert.deepEqual(observeT29ScopedDifferences("now", "09-train_eda review", [heading(12), wrapper, reading], later).differences
    .map(({ check, build, reference }) => ({ check, build, reference })), [{ check: "structure", build: null, reference: "svg.sc-svg" }]);
  const current = [heading(9), wrapper, drawn, reading];
  assert.deepEqual(observeT29ScopedDifferences("now", "09-train_eda current", current, current).differences, []);
});

test("the #555 and #561 product gaps stay on their ticket paths and out of the owner-slice list", () => {
  const all = productGaps;
  assert.deepEqual(all.map(({ ticket }) => ticket), [555, 555, 561, 561, 561, 561, 561, 561, 561, 574, 588, 589, 574, 609, 565, 564, 565, 588, 589]);
  // Row G-38: the records of the owner's #589 decisions are their own set, counted apart below.
  const changes = all.filter(({ ticket }) => ticket === 589);
  assert.equal((changes[0] as { ownerDecision?: string }).ownerDecision, "https://github.com/chadlis/hypotrail/issues/589#issuecomment-7441367754");
  const gaps = all.filter(({ ticket }) => ticket !== 589);
  // Every #561 set keeps the provisional decision (D-974) it was recorded under, beside the owner's later signature.
  for (const gap of gaps.filter(({ ticket }) => ticket === 561)) {
    assert.equal((gap as { provisionalDecision?: string }).provisionalDecision, "https://github.com/chadlis/hypotrail/issues/75#issuecomment-7404352586");
  }
  const counts = { now: {} as Record<string, number>, document: {} as Record<string, number>, path: {} as Record<string, number> };
  for (const scope of ["now", "document", "path"] as const) {
    for (const { observations } of gaps.filter(({ ticket }) => ticket < 586)) {
      for (const [view, entries] of Object.entries(observations[scope] ?? {})) {
        counts[scope][view] = (counts[scope][view] ?? 0) + entries.length;
        const listed = manifest.scopes[scope]?.[view]?.differences ?? [];
        for (const entry of entries) assert.ok(!listed.some((other) => isDeepStrictEqual(other, entry)), `${scope} ${view} lists a product-gap record`);
      }
    }
  }
  assert.deepEqual(counts, {
    now: { "03-feature_availability review": 31, "04-split current": 31, "12-model_choice review": 40, "13-final_test current": 30,
      "01-discover_data current": 81, "07-structural_eda review": 27, "08-preprocessing current": 27, "09-train_eda current": 57,
      "09-train_eda review": 5, "10-models current": 5, "10-models review": 5, "11-model_variant current": 5,
      "11-model_variant review": 1, "12-model_choice current": 16 },
    document: { "04-split": 34, "13-final_test": 37, "01-discover_data": 81, "08-preprocessing": 31, "09-train_eda": 61,
      "10-models": 15, "11-model_variant": 10, "12-model_choice": 21, "02-prediction_time": 3, "03-feature_availability": 3,
      "05-error_metric": 3, "06-success_criterion": 3, "07-structural_eda": 3 },
    path: { "01-discover_data review": 5, "02-prediction_time review": 3, "03-feature_availability review": 3, "04-split review": 12,
      "05-error_metric review": 3, "06-success_criterion review": 3, "07-structural_eda review": 14, "08-preprocessing review": 5,
      "09-train_eda review": 15, "10-models review": 10, "11-model_variant review": 8, "12-model_choice review": 11 },
  });
  assert.deepEqual(Object.keys(manifest.scopes).sort(), ["document", "now"]);
  assert.throws(() => assertT29FinalScope(), new RegExp("outstanding exclusions or product gaps: #574: 3 provisional product observations, #609: 30 provisional product observations, "
    + "#565: 152 provisional product observations, #564: 12 provisional product observations, #565: 31 provisional product observations, "
    + "#588: 4 provisional product observations, #589: 15 provisional product observations$"));
  // #586 (the copy button names the pause's question): since G-38 moved the button with "The chat waits for", each
  // sealed view records it in #589's set as a structure pair, its build label naming the copied question.
  const moved = changes[0];
  for (const scope of ["now", "document"] as const) {
    for (const [view, entries] of Object.entries(moved.observations[scope])) {
      type Pair = { check: string; buildRecord?: { classes: string[]; text: string } | null; referenceRecord?: { classes: string[]; text: string } | null };
      const copies = (entries as Pair[]).filter(({ check }) => check === "structure");
      const built = copies.filter(({ buildRecord }) => buildRecord?.classes.includes("ht-copy"));
      const referred = copies.filter(({ referenceRecord }) => referenceRecord?.classes.includes("ht-copy"));
      assert.deepEqual([built.length, referred.length], [1, 1], `${scope} ${view}`);
      assert.match(String(built[0].buildRecord!.text), /^Copy "/);
      assert.match(String(referred[0].referenceRecord!.text), /^Copy "/);
    }
  }
  assert.deepEqual([Object.keys(moved.observations.now).length, Object.keys(moved.observations.document).length], [25, 13]);
  // #588 item 1: only the source line under a reading that cites figures of the Study with no single recorded result.
  const source = gaps.find(({ ticket }) => ticket === 588)!;
  for (const scope of ["now", "document"] as const) {
    for (const entries of Object.values(source.observations[scope])) {
      for (const entry of entries as { check: string; build?: string; reference?: string }[]) {
        assert.deepEqual([entry.check, entry.build, entry.reference],
          ["text", "numbers of the study · hover a cited figure for its source", "made-up example: no number of the study"]);
      }
    }
  }
});

test("a #555 record keeps its order within its own list when merged with the listed records of its view", () => {
  const gaps = productGaps;
  const view = "12-model_choice review";
  // A record the build lacks has no build position: it sorts just after the record before it in its own list.
  const keys = new Map<ObservedView["differences"][number], number>();
  for (const list of [manifest.scopes.now[view].differences, ...gaps.map(({ observations }) => observations.now[view] ?? [])]) {
    let last = -1;
    list.forEach((difference, position) => {
      last = difference.buildIndex ?? last;
      keys.set(difference, difference.buildIndex ?? last + (position + 1) / 1000);
    });
  }
  const key = (difference: ObservedView["differences"][number]) => keys.get(difference) ?? 0;
  const inOrder = [...baseline[view].differences].sort((a, b) => key(a) - key(b));
  assert.notDeepEqual(inOrder, baseline[view].differences);
  assertT29AcceptedDifferences("now", { ...baseline, [view]: { differences: inOrder } });
  const gap = (entry: ObservedView["differences"][number]) => gaps.some(({ observations }) => observations.now[view]?.some((other) => isDeepStrictEqual(other, entry)));
  const at = inOrder.findIndex(gap);
  assert.ok(at >= 0 && gap(inOrder[at + 1]));
  const swapped = [...inOrder];
  [swapped[at], swapped[at + 1]] = [swapped[at + 1], swapped[at]];
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, [view]: { differences: swapped } }), /12-model_choice review/);
});

test("the path scope has no accepted list: each of its differences must be a recorded product gap", () => {
  const gaps = productGaps;
  const recorded = Object.fromEntries(t29PreOpeningViews.path.map((view) => [view, {
    differences: gaps.flatMap(({ observations }) => observations.path?.[view] ?? []),
  }]));
  assertT29AcceptedDifferences("path", recorded);
  const view = "02-prediction_time review";
  const extra = { check: "text" as const, index: 0, buildIndex: 0, anchor: "path", build: "Shown.", reference: "Expected." };
  assert.throws(() => assertT29AcceptedDifferences("path", { ...recorded, [view]: { differences: [...recorded[view].differences, extra] } }),
    new RegExp(view));
  const { [view]: _, ...missing } = recorded;
  assert.throws(() => assertT29AcceptedDifferences("path", missing), new RegExp(view));
});

test("the owner's final review (D-979) accepts every product-gap set it reviewed but the four end parts of #574, and none recorded since", () => {
  const signature = "https://github.com/chadlis/hypotrail/issues/75#issuecomment-7456217411";
  const accepted = manifest.ownerAcceptedProductGaps ?? [];
  assert.deepEqual(accepted.map(({ ticket }) => ticket), [555, 555, 561, 561, 561, 561, 561, 561, 561, 574, 588, 589]);
  for (const set of accepted) assert.equal(set.ownerSignature, signature);
  // The #609 set (the open What if drawer's records) and the step 1 Discovery reading's sets were recorded after that
  // review: none carries a signature.
  const provisional = manifest.provisionalProductGaps ?? [];
  assert.deepEqual(provisional.map(({ ticket }) => ticket), [574, 609, 565, 564, 565, 588, 589]);
  for (const set of provisional) assert.ok(!("ownerSignature" in set), `#${set.ticket}`);
  // Row G-40: of the #574 end parts, only the handoff export's button and its folder sentence are signed.
  const exported = accepted.find(({ ticket }) => ticket === 574)!;
  assert.deepEqual(Object.values(exported.observations.end ?? {}).flat().map((entry) => (entry as { referenceRecord?: { text: string } }).referenceRecord?.text),
    ["Export a handoff pack", "You choose a parent folder; the files written are listed in the Deliverables drawer."]);
});
