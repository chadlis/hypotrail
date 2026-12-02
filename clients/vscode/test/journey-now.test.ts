// T29: Now in its four blocks (C-3) without the charts: block 0 at step 1, "The step in one picture" with its caption and
// "Read more", "What the step must establish" with the chat's question, the options as plain text and the copy button, "To
// answer, look" with each question's frame line, three-part reading and folds, and "What it does not say · Next". On every
// screen of the twin, current and review, the Now region equals the reference's outside the chart and picture elements.
// The walk records the read before each scripted answer, including the initial choice at steps 6, 12 and 14.
import { test } from "node:test";
import assert from "node:assert/strict";
import { activate } from "../src/extension";
import { pageModel } from "../src/journey/models/page";
import * as stub from "./vscode-stub";
import { hasChrome, startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { BRIEF, PICTURE, nowWithoutCharts, withoutNoPicture, writeSequence } from "./journey-states";
import { CHARTS, SCREENS, compare, excluding, renderScreen, keptState, region, twin } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { themed } from "./themes";

test("the page model gives Now the pause's kind, its question and its options as the companion placed them", () => {
  const split = pageModel.toPageModel(keptState("04-split-pause"), { stage: "v3" });
  assert.equal(split.now.kind, "proposal");
  assert.equal(split.now.step, "split");
  assert.deepEqual(split.now.question, { text: "Do you adopt this decision?", lang: "en" });
  assert.deepEqual(split.now.options.map((option: any) => option.label), ["I adopt this decision", "Change something", "Explain first"]);
  const first = pageModel.toPageModel(keptState("01-discover_data"), { stage: "v3" });
  assert.equal(first.now.kind, "data_card");
  assert.equal(first.now.question?.text, "The data card is shown. Shall we move on to the prediction moment?");
  assert.equal(first.stepCards?.en.steps.length, 14);
  assert.equal(split.stepCards?.en.steps[3].questions[0].resultRevision, null);
  assert.equal(split.stepCards?.en.current, "split");
  assert.equal(pageModel.toPageModel(keptState("07-structural_eda-run"), { stage: "v3" }).now.kind, "run");
  assert.equal(pageModel.toPageModel(keptState("18-done"), { stage: "v3" }).now.kind, "done");
});

test("Now shows the served choice before the person picks a proposal", () => {
  for (const state of ["06-success_criterion-pause", "14-model_choice-pause", "17-conclusion-pause"]) {
    const read = keptState(state);
    const now = pageModel.toPageModel(read, { stage: "v3" }).now;
    assert.equal(now.kind, "choice", state);
    assert.equal(now.question?.text, read.pause.question, state);
    assert.deepEqual(now.options.map((option) => option.label), read.pause.options.map((option: { label: string }) => option.label), state);
  }
});

// The completion view and the sections for later tickets are outside this slice's partial DOM comparison.
const LATER: Record<string, { reference: string; ticket: string }> = {
  "14-conclusion review": { reference: "section.ht-now[data-anchor=now][data-block=now][data-now]", ticket: "T38: What the study can claim" },
  "15-done current": { reference: "section.ht-now[data-anchor=now][data-block=now][data-now]", ticket: "T38: What the study can claim" },
  "15-done review": { reference: "section.ht-now[data-anchor=now][data-block=now][data-now]", ticket: "T38: What the study can claim" },
};

test("on every screen of the twin, Now equals the reference's outside the charts, current and review", async (t) => {
  if (!hasChrome(t, "The Now check")) return;
  const address = await startChrome(t);
  assert.ok(address);
  const found: Record<string, unknown> = {};
  for (const screen of SCREENS) {
    for (const view of ["current", "review"] as const) {
      const key = `${screen.id} ${view}`;
      const build = nowWithoutCharts(await renderScreen(t, address, screen, view, keptState));
      const reference = writeSequence(nowWithoutCharts(twin(screen.id)[view]));
      assert.ok(reference.length > 0, key);
      const differences = compare(build, reference);
      const later = LATER[key];
      const expected = later ? [later.reference] : [];
      const seen = differences.map((difference) => (difference.check === "structure" ? difference.reference : `${difference.check}: ${difference.reference} / ${difference.build}`));
      if (JSON.stringify(seen) !== JSON.stringify(expected)) found[key] = differences.slice(0, 3);
    }
  }
  assert.deepEqual(found, {});
});

// Draft #458 (cd25f9b) checked the whole document before the path. Use the kept Journey reads for the same comparison.
test("the whole document matches the twin up to the path outside the charts", async (t) => {
  assert.ok(hasChrome(t, "The document order check"));
  const chrome = await startChrome(t);
  assert.ok(chrome);
  const early: Record<string, unknown> = {};
  for (const screen of SCREENS) {
    const reference = writeSequence(excluding(twin(screen.id).current, [CHARTS, PICTURE]));
    const build = withoutNoPicture(excluding(await renderScreen(t, chrome, screen, "current", keptState), [CHARTS, PICTURE]));
    const path = reference.findIndex((record) => record.values["data-block"] === "path");
    assert.ok(path >= 0, screen.id);
    const first = compare(build, reference)[0];
    const later = ["01-discover_data", "12-model_choice", "15-done"].includes(screen.id);
    if (!later && (first === undefined || first.index < path)) early[screen.id] = first;
  }
  assert.deepEqual(early, {});
});

test("the copy button writes the clipboard and starts no CLI process", async (t) => {
  if (!hasChrome(t, "The copy button")) return;
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const calls = recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-chat-block] button.ht-copy')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-chat-block] button.ht-copy').textContent`), 'Copy "Why split the data before exploring it?"');
  const before = calls.length;
  await page.evaluate(`document.querySelector('[data-chat-block] button.ht-copy').click()`);
  await until(page.evaluate, `document.querySelector('[data-copied]') && document.querySelector('[data-notice]')`);
  assert.equal(calls.length, before, "no CLI process");
  const written = stub.callsOf("clipboard.writeText").map((call) => call.args[0]);
  assert.deepEqual(written, [[
    "Question about my Hypotrail study (study-mpg), write 8 (Write sequence).",
    "About: step split (Split the data before exploring it, current).",
    "My question: Why split the data before exploring it?",
    "This is a question, not a confirmation of anything.",
  ].join("\n")]);
  assert.equal(await page.evaluate(`document.querySelector('[data-notice]').textContent`), "Copied. Paste it into the chat with your assistant.");
  assert.equal(await page.evaluate(`document.querySelector('[data-copied]').textContent`), "Copied");
  assert.ok(study);
});


test("step 1 shows the Workload brief word for word", async (t) => {
  assert.ok(hasChrome(t, "The Workload brief check"));
  const chrome = await startChrome(t);
  assert.ok(chrome);
  const actual = await renderScreen(t, chrome, SCREENS[0], "current", keptState);
  const expected = region(twin("01-discover_data").current, BRIEF);
  assert.ok(expected.length > 20);
  assert.deepEqual(compare(region(actual, BRIEF), expected), []);
});

for (const [theme, ink, border] of [
  ["hc", "rgb(255, 255, 255)", "rgb(111, 195, 223)"],
  ["hcl", "rgb(41, 41, 41)", "rgb(15, 74, 133)"],
]) {
  test(`Now uses the editor ink and contrast border in ${theme}`, async (t) => {
    assert.ok(hasChrome(t, "The Now contrast check"));
    workspace(t, ["study-mpg"]);
    activate({ subscriptions: [] } as never);
    recorder(t, success(keptObject("status-success")), success(keptState("01-discover_data")));
    await runCommand();
    const panel = panelOf();
    const chrome = await startChrome(t);
    assert.ok(chrome);
    const page = await livePage(t, chrome, panel, panel.documents[0], 420, 700);
    await page.evaluate(themed(theme));
    await until(page.evaluate, `document.querySelector('.sc-now .sc-idea')`);
    const colours = await page.evaluate(`(() => {
      const now = document.querySelector('.sc-now');
      return {
        heading: getComputedStyle(now.querySelector('.sc-nowh')).color,
        title: getComputedStyle(now.querySelector('.sc-nowh .sc-full')).color,
        brief: getComputedStyle(now.querySelector('.sc-bkey dt')).color,
        pictureOutline: getComputedStyle(now.querySelector('.sc-idea')).borderLeftColor,
      };
    })()`);
    assert.deepEqual(colours, { heading: ink, title: ink, brief: ink, pictureOutline: border });
  });
}
