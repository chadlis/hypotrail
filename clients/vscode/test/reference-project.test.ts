import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { test, type TestContext } from "node:test";
import { hasChrome } from "./chrome";

const script = path.resolve(__dirname, "../../../../scripts/parity/project_reference.cjs");
const sentinel = "synthetic-reference-private-marker";

function shell(options: {
  replace?: boolean; rebuildControls?: boolean; updateAfterReady?: boolean;
  review?: "defaultMode" | "navAlways"; stale?: boolean; staleStep?: boolean;
  reviewNavigation?: "missing" | "prehighlighted" | "replacedTarget";
} = {}): string {
  const screens = [
    { n: 1, step: "data", kind: "step" },
    { n: 2, step: "split", kind: "step",
      ...(options.review === "defaultMode" ? { defaultMode: "review" } : {}),
      ...(options.review === "navAlways" ? { navAlways: true } : {}) },
    { n: 3, kind: "annex" },
  ];
  const initial = `<!doctype html><body class="vscode-dark"><main id="app"><p data-anchor="now" data-now-step="data">stale ${sentinel}</p></main>`;
  const selected = `<!doctype html><body class="vscode-dark"><main id="app" class="z a" data-view="extra" data-block="body"> lead
<section data-question="metric" data-anchor="now" data-frame="chart" data-now-step="${options.review ? "data" : "split"}"> one <b>${options.updateAfterReady ? "intermediate" : "inside"}</b> two\t</section>
<svg data-chart="curve"><clipPath> svg own </clipPath></svg>
<article data-anchor="path:split" class="${options.reviewNavigation === "prehighlighted" ? "ht-highlight" : ""}"><div class="sc-rv">review</div></article> tail </main>`;
  const navigation = options.reviewNavigation ?? (options.review ? "native" : "missing");
  return `<!doctype html><meta charset="utf-8">
<script id="d-main" type="application/json">${JSON.stringify({ screens })}</script>
<div class="seg steps"><button aria-pressed="true">Data</button><button aria-pressed="false">Split</button><button aria-pressed="false">Annex</button></div>
<div id="screen"><iframe></iframe></div>
<script>
const buttons = [...document.querySelectorAll(".seg.steps > button")];
document.querySelector("#screen iframe").srcdoc = ${JSON.stringify(initial)};
buttons[1].onclick = () => {
  buttons[0].setAttribute("aria-pressed", "false");
  buttons[1].setAttribute("aria-pressed", "true");
  ${options.rebuildControls ? 'document.querySelector(".seg.steps").replaceWith(document.querySelector(".seg.steps").cloneNode(true));' : ""}
  ${options.stale ? `throw Error(${JSON.stringify(sentinel)});` : ""}
  setTimeout(() => {
    const previous = document.querySelector("#screen iframe");
    const frame = ${options.replace ? 'document.createElement("iframe")' : "previous"};
    if (frame !== previous) previous.replaceWith(frame);
    frame.addEventListener("load", () => setTimeout(() => {
      const navigation = ${JSON.stringify(navigation)};
      if (navigation === "missing") return;
      const original = frame.contentDocument.querySelector("article");
      let target = original;
      if (navigation !== "prehighlighted") {
        target = original.cloneNode(true);
        original.replaceWith(target);
        target.classList.add("ht-highlight");
      }
      setTimeout(() => {
        if (navigation === "replacedTarget") {
          const replacement = target.cloneNode(true);
          replacement.classList.remove("ht-highlight");
          target.replaceWith(replacement);
        } else {
          target.classList.remove("ht-highlight");
        }
        ${options.updateAfterReady ? 'setTimeout(() => { frame.contentDocument.querySelector("b").textContent = "inside"; }, 70);' : ""}
      }, 180);
    }, 150), { once: true });
    frame.srcdoc = ${JSON.stringify(options.staleStep ? initial : selected)};
  }, 180);
};
</script>`;
}

function run(t: TestContext, html: string, options: { screen?: string; sha?: string; withoutChrome?: boolean } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "hypotrail-reference-project-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const reference = path.join(folder, `${sentinel}.html`);
  const output = path.join(folder, `${sentinel}.json`);
  fs.writeFileSync(reference, html);
  const result = spawnSync(process.execPath, [
    script, "--reference", reference, "--sha256", options.sha ?? createHash("sha256").update(html).digest("hex"),
    "--screen", options.screen ?? "2", "--output", output,
  ], {
    encoding: "utf-8",
    timeout: 35_000,
    env: options.withoutChrome ? { ...process.env, HYPOTRAIL_CHROME: path.join(folder, sentinel) } : process.env,
  });
  assert.equal(result.error, undefined);
  assert.equal(result.stdout.includes(sentinel), false);
  assert.equal(result.stderr.includes(sentinel), false);
  return { result, output };
}

const projected = [
  { tag: "main", classes: ["z", "a"], data: ["data-block", "data-view"], values: { "data-block": "body" }, text: " lead\n\n\n tail " },
  { tag: "section", classes: [], data: ["data-anchor", "data-frame", "data-now-step", "data-question"],
    values: { "data-anchor": "now", "data-frame": "chart", "data-question": "metric" }, text: " one  two\t" },
  { tag: "b", classes: [], data: [], values: {}, text: "inside" },
  { tag: "svg", classes: [], data: ["data-chart"], values: { "data-chart": "curve" }, text: "" },
  { tag: "clipPath", classes: [], data: [], values: {}, text: " svg own " },
  { tag: "article", classes: [], data: ["data-anchor"], values: { "data-anchor": "path:split" }, text: "" },
  { tag: "div", classes: ["sc-rv"], data: [], values: {}, text: "review" },
];

for (const [review, replace] of [["defaultMode", false], ["navAlways", true]] as const) {
  test(`reference projection waits for the newly selected native ${review} screen`, (t) => {
    if (!hasChrome(t, "reference projection")) return;
    const { result, output } = run(t, shell({ replace, review, rebuildControls: replace, updateAfterReady: !replace }));
    assert.deepEqual([result.status, result.stdout, result.stderr], [0, "REFERENCE_PROJECTED 7\n", ""]);
    assert.deepEqual(JSON.parse(fs.readFileSync(output, "utf-8")), projected);
    assert.equal(fs.statSync(output).mode & 0o077, 0);
  });
}

test("reference projection binds a newly selected native current screen to its Now step", (t) => {
  if (!hasChrome(t, "reference projection")) return;
  const { result, output } = run(t, shell({ replace: true }));
  assert.deepEqual([result.status, result.stdout, result.stderr], [0, "REFERENCE_PROJECTED 7\n", ""]);
  assert.deepEqual(JSON.parse(fs.readFileSync(output, "utf-8")), projected);
});

test("reference projection refuses a recreated iframe showing the previous Now step", (t) => {
  if (!hasChrome(t, "reference projection")) return;
  const { result, output } = run(t, shell({ replace: true, staleStep: true }));
  assert.deepEqual([result.status, result.stdout, result.stderr], [1, "REFERENCE_SCREEN_NOT_READY\n", ""]);
  assert.equal(fs.existsSync(output), false);
});

for (const reviewNavigation of ["missing", "prehighlighted", "replacedTarget"] as const) {
  test(`reference projection requires navigation on the selected review target (${reviewNavigation})`, (t) => {
    if (!hasChrome(t, "reference projection")) return;
    const { result, output } = run(t, shell({ replace: true, review: "navAlways", reviewNavigation }));
    assert.deepEqual([result.status, result.stdout, result.stderr], [1, "REFERENCE_SCREEN_NOT_READY\n", ""]);
    assert.equal(fs.existsSync(output), false);
  });
}

test("reference projection checks the full pin before starting Chrome", (t) => {
  const { result, output } = run(t, shell(), { sha: "0".repeat(64), withoutChrome: true });
  assert.deepEqual([result.status, result.stdout, result.stderr], [1, "REFERENCE_PIN_MISMATCH\n", ""]);
  assert.equal(fs.existsSync(output), false);
});

test("reference projection refuses a malformed pin before starting Chrome", (t) => {
  const { result, output } = run(t, shell(), { sha: sentinel, withoutChrome: true });
  assert.deepEqual([result.status, result.stdout, result.stderr], [2, "INVALID_ARGUMENTS\n", ""]);
  assert.equal(fs.existsSync(output), false);
});

for (const [label, html, screen] of [
  ["missing native controls", `<p>${sentinel}</p>`, "2"],
  ["malformed screen data", shell().replace("application/json\">", `application/json\">${sentinel}`), "2"],
  ["Annex selection", shell(), "3"],
] as const) {
  test(`reference projection refuses ${label} with a fixed diagnostic`, (t) => {
    if (!hasChrome(t, "reference projection")) return;
    const { result, output } = run(t, html, { screen });
    assert.deepEqual([result.status, result.stdout, result.stderr], [1, "REFERENCE_CONTROLS_INVALID\n", ""]);
    assert.equal(fs.existsSync(output), false);
  });
}

test("reference projection refuses a stale iframe after native selection", (t) => {
  if (!hasChrome(t, "reference projection")) return;
  const { result, output } = run(t, shell({ stale: true }));
  assert.deepEqual([result.status, result.stdout, result.stderr], [1, "REFERENCE_SCREEN_NOT_READY\n", ""]);
  assert.equal(fs.existsSync(output), false);
});
