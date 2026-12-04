// Regenerate the golden markup of the step drawings from the old panel's own code, out of CI:
//
//   npm run compile && node out/test/parity-golden.js <old checkout at 4ef4925> pictures test/parity-pictures.golden.json
//   npm run compile && node out/test/parity-golden.js <old checkout at 4ef4925> charts test/parity-charts-a.golden.json test/parity-charts-a.json
//   npm run compile && node out/test/parity-golden.js <old checkout at 4ef4925> charts-b test/parity-charts-b.golden.json test/journey-charts
//   npm run compile && node out/test/parity-golden.js <old checkout at 4ef4925> charts-c test/parity-charts-c.golden.json test/journey-charts
//   npm run compile && node out/test/parity-golden.js <old checkout at 4ef4925> charts-d test/parity-charts-d.golden.json test/journey-charts
//
// It runs the companion's media/components/stepcharts.js with its copy/stepcard.js, format.js and the el/svg helpers of core.js
// in Chromium, on the old engine's step cards of tests/fixtures/parity/reference-en/18-done.json (pictures), on the inputs of
// test/parity-charts-a.json (charts), or on the twin's chart states of steps 7 to 9 in test/journey-charts (charts-b, with
// components/values-table.js for the cited numbers) or of steps 10 and 11 (charts-c, with copy/junior.js for the model names
// and the page's naming of the Study's variants, views/figures.js:37-44) or of steps 12 to 14 (charts-d, likewise), and writes
// each drawing's markup with the commit and the SHA-256 of every file it read.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { opened, startChrome } from "./chrome";

const COMMIT = "4ef4925af0568dbf57ec02ed872a1af2b1f00b14";
const MEDIA = "clients/vscode-companion/media";
const DONE = path.join(__dirname, "../../../..", "tests/fixtures/parity/reference-en/18-done.json");

// The old panel's context of a twin chart state (`state`) for the charts of steps 7 to 9, shared with journey-charts-b.test.ts.
export const CHARTS_B_CONTEXT = `const ctx = { format: Hypotrail.format, snapshot: { ...state.snapshot, nextAction: state.nextAction },
  data: (view) => (view === "evidence" ? { model: { values: state.values } } : null), want() {}, components: Hypotrail.components,
  language: () => "en" };`;

// The twin's chart states of steps 10 and 11, shared with journey-charts-c.test.ts.
export const CHARTS_C_STATES = ["10-models", "11-model_variant", "11-model_variant-done"];

// The twin's chart states of steps 12 to 14, shared with journey-charts-d.test.ts.
export const CHARTS_D_STATES = ["12-model_choice", "13-final_test", "14-conclusion"];

// The old residual chart ignores the column an "Other charts" slot names (`diag.regression#<column>`) and draws its question's
// `chartData.column`, else horsepower, in every entry. The port draws the named column. So that the golden still holds the old
// component's own geometry of each column, an entry's column is passed through the old chart's own `chartData.column`.
const CHARTS_C_OTHER = `const CHARTS_C_OTHER = (q, o) => (o.chart === "residual_by_feature" && String(o.slot).includes("#")
  ? { ...q, chartData: { ...(q.chartData || {}), column: String(o.slot).split("#")[1] } } : q);`;

// views/figures.js:37-44 at 4ef4925: the page names the Study's variants (`Hypotrail.studyVariants`) before it draws.
export const CHARTS_C_VARIANTS = `(() => {
  const snap = state.snapshot;
  const parse = (raw) => { if (raw && typeof raw === "object") return raw; try { return JSON.parse(String(raw || "")); } catch (_) { return null; } };
  const d = snap && snap.decisions && snap.decisions.model_variant;
  const open = snap ? (Array.isArray(snap.proposals) ? snap.proposals : []).find((p) => p.decisionId === "model_variant") : null;
  const v = parse(d && d.value) || parse(open && open.value);
  Hypotrail.studyVariants = v && Array.isArray(v.variants) ? v.variants : v && v.kind ? [v] : [];
})();`;

async function main(): Promise<void> {
  const [checkout, mode, destination, inputs] = process.argv.slice(2);
  if (!checkout || !["pictures", "charts", "charts-b", "charts-c", "charts-d"].includes(mode) || !destination || (mode !== "pictures" && !inputs)) {
    throw new Error("Usage: parity-golden.js <old checkout> pictures|charts|charts-b|charts-c|charts-d <destination> [chart inputs]");
  }
  const sources: Record<string, string> = {};
  const show = (name: string) => {
    const text = execFileSync("git", ["-C", checkout, "show", `${COMMIT}:${MEDIA}/${name}`], { encoding: "utf8" });
    sources[`${MEDIA}/${name}`] = createHash("sha256").update(text).digest("hex");
    return text;
  };
  const core = show("core.js").split("\n");
  // The DOM helpers of the old core.js: setAttrs, append, el and svg, from "function setAttrs" to the end of "function svg".
  const first = core.findIndex((line) => line.includes("function setAttrs("));
  const svgAt = core.findIndex((line) => line.includes("function svg("));
  const last = svgAt + core.slice(svgAt).findIndex((line) => line === "  }");
  const helpers = core.slice(first, last + 1).join("\n");
  const document = `<!DOCTYPE html><html><body><script>
globalThis.Hypotrail = { copy: {}, components: {} };
(function (HT) {
  const PALETTE = ${JSON.stringify(["accent", "baseline", "muted", "fg", "warn", "error", "done", "experiment", "border", "bg", "surface", "link", "none"])};
  const SVG_NS = "http://www.w3.org/2000/svg";
${helpers}
  HT.el = el; HT.svg = svg;
})(globalThis.Hypotrail);
${show("format.js")}
${show("copy/stepcard.js")}
${mode === "charts-b" ? `Hypotrail.copy.core = {};\n${show("components/values-table.js")}` : ""}
${mode === "charts-c" || mode === "charts-d" ? show("copy/junior.js") : ""}
${show("components/stepcharts.js")}
</script></body></html>`;

  const cleanups: (() => unknown)[] = [];
  const t = { after: (fn: () => unknown) => cleanups.push(fn) } as never;
  try {
    const address = await startChrome(t);
    if (!address) throw new Error("Chromium did not start.");
    const evaluate = await opened(t, address, document, 420, 700);
    let drawn: unknown;
    let read: string;
    if (mode === "pictures") {
      const cards = JSON.parse(fs.readFileSync(DONE, "utf8")).digest.texts.en.step_cards.steps;
      read = "tests/fixtures/parity/reference-en/18-done.json (digest.texts.en.step_cards)";
      drawn = JSON.parse(await evaluate(`JSON.stringify(Object.fromEntries(${JSON.stringify(cards.map((card: { picture: unknown }) => card.picture))}
        .map((picture) => [picture.kind, Hypotrail.components.stepPicture({ format: Hypotrail.format }, picture).outerHTML])))`));
    } else if (mode === "charts-b" || mode === "charts-c" || mode === "charts-d") {
      const listed = mode === "charts-c" ? CHARTS_C_STATES : mode === "charts-d" ? CHARTS_D_STATES : null;
      const names = listed ? listed.map((name) => `${name}.twin.json`)
        : fs.readdirSync(inputs).filter((name) => name.endsWith(".twin.json")
          && ![...CHARTS_C_STATES, ...CHARTS_D_STATES].includes(name.slice(0, -".twin.json".length))).sort();
      const states = Object.fromEntries(names.map((name) => [name.slice(0, -".twin.json".length), JSON.parse(fs.readFileSync(path.join(inputs, name), "utf8"))]));
      read = listed ? `${path.basename(inputs)}/{${listed.join(",")}}.twin.json` : `${path.basename(inputs)}/*.twin.json`;
      drawn = JSON.parse(await evaluate(`JSON.stringify(Object.fromEntries(Object.entries(${JSON.stringify(states)}).flatMap(([name, state]) => {
        ${CHARTS_B_CONTEXT}
        ${mode === "charts-b" ? "" : CHARTS_C_VARIANTS}
        ${mode === "charts-c" ? CHARTS_C_OTHER : ""}
        return state.card.questions.filter((q) => q.status !== "pending").flatMap((q) => [
          [name + "/" + q.id, Hypotrail.components.stepChart(ctx, q, state.card)],
          ...(q.otherCharts || []).map((o) => [name + "/" + q.id + "/" + o.slot, Hypotrail.components.stepChart(ctx, ${mode === "charts-c" ? "CHARTS_C_OTHER(q, o)" : "q"}, state.card, o.chart, o.slot)]),
        ]).map(([key, nodes]) => {
          const node = document.createElement("div");
          for (const child of nodes) node.appendChild(child);
          return [key, node.innerHTML];
        });
      })))`));
    } else {
      const screens = JSON.parse(fs.readFileSync(inputs, "utf8")).screens;
      read = path.basename(inputs);
      drawn = JSON.parse(await evaluate(`JSON.stringify(Object.fromEntries(Object.values(${JSON.stringify(screens)}).flatMap((screen) => {
        const ctx = { format: Hypotrail.format, snapshot: screen.snapshot || null, data: (view) => (view === "data" && screen.data ? { model: screen.data } : null), want() {} };
        return screen.questions.map((q) => {
          const node = document.createElement("div");
          for (const child of Hypotrail.components.stepChart(ctx, q, null)) node.appendChild(child);
          const out = { drawn: node.innerHTML };
          const slider = node.querySelector("[data-timeline-slider]");
          if (slider) {
            slider.value = "0";
            slider.dispatchEvent(new Event("input"));
            out.moved = node.innerHTML;
          }
          if (q.chart === "sample_table") {
            out.folds = Hypotrail.components.stepSampleFolds(ctx, (id, summary, body) => {
              const fold = document.createElement("details");
              fold.setAttribute("data-fold-id", id);
              fold.setAttribute("data-summary", summary);
              fold.appendChild(body());
              return fold;
            }, "sc-now-discover_data-data.row").map((fold) => fold.outerHTML);
          }
          return [q.chart, out];
        });
      })))`));
    }
    const passed = mode === "charts-c" ? " Each residual \"Other charts\" entry's input passes the column its slot names through the"
      + " old chart's own chartData.column; the old panel itself drew its question's column, or horsepower, in every entry." : "";
    const source = `The old panel's own output, regenerated by test/parity-golden.ts from hypotrail/hypotrail ${COMMIT} on ${read}.${passed} Never edited by hand.`;
    fs.writeFileSync(destination, JSON.stringify({ source, commit: COMMIT, sources, [mode.startsWith("charts-") ? "charts" : mode]: drawn }, null, 1) + "\n");
  } finally {
    for (const cleanup of cleanups.reverse()) await cleanup();
  }
}

if (require.main === module) {
  main().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
}
