// T29: Now in its four blocks (C-3), with the charts of steps 1 to 11 (T31, T32, T33a) only: block 0 at step 1, "The step in one picture" with its caption and
// "Read more", "What the step must establish" with the chat's question, the options as plain text and the copy button, "To
// answer, look" with each question's frame line, three-part reading and folds, and "What it does not say · Next". On every
// sealed screen of the twin, the Now region and the whole document differ from the reference's only by the accepted list.
// The walk records the read before each scripted answer, including the initial choice at steps 6, 12 and 14.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { activate } from "../src/extension";
import { pageModel } from "../src/journey/models/page";
import * as stub from "./vscode-stub";
import { hasChrome, startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { BRIEF, PREDICT, nowRegion, writeSequence } from "./journey-states";
import { KEPT_READS, SCREENS, compare, excluding, renderScreen, keptState, region, twin } from "./parity-harness";
import { assertT29AcceptedDifferences, observeT29ScopedDifferences, t29PreOpeningViews, t29ReplayLoader, type ObservedView } from "./parity-t29-accepted";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";
import { themed } from "./themes";
import { READ_TOOL } from "./tools-harness";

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
  const read = keptState("17-conclusion-pause");
  const now = pageModel.toPageModel(read, { stage: "v3" }).now;
  assert.equal(now.kind, "choice");
  assert.equal(now.question?.text, read.pause.question);
  assert.deepEqual(now.options.map((option) => option.label), read.pause.options.map((option: { label: string }) => option.label));
});

test("Now shows the proposal of the value the chat picked, with its adoption question, answers and effects", () => {
  for (const state of ["06-success_criterion-pause", "14-model_choice-pause"]) {
    const now = pageModel.toPageModel(keptState(state), { stage: "v3" }).now;
    assert.equal(now.kind, "proposal", state);
    assert.deepEqual(now.question, { text: "Do you adopt this decision?", lang: "en" }, state);
    assert.deepEqual(now.options.map((option: any) => option.label), ["I adopt this decision", "Change something", "Explain first"], state);
    assert.ok(now.effects, state);
  }
});

test("a value the chat picks at the waiting choice reaches the panel's next read, which shows its proposal", async (t) => {
  if (!hasChrome(t, "The picked value")) return;
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const state = "06-success_criterion-pause";
  const status = JSON.parse(fs.readFileSync(path.join(KEPT_READS, `${state}.status.out`), "utf8"));
  const picked = keptState(state);
  // The panel first draws a read with no waiting question, so that the question appears only with the next read.
  const before = keptState("07-structural_eda-run");
  const calls = recorder(t, success(status), success(before), success(picked), success(status), success(picked));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="now"]')`);
  // The second activation registered the read tool again: the chat calls the one the extension holds now.
  const read = stub.state.tools.filter((each) => each.name === READ_TOOL).at(-1)!.tool;
  await read.invoke({ input: { study, part: "pause", value: "0.1" }, toolInvocationToken: undefined }, {});
  await until(page.evaluate, `[...document.querySelectorAll('[data-question] [data-verbatim]')].some((node) => node.textContent === "Do you adopt this decision?")`);
  const journeys = calls.filter((call) => call.args.includes("journey") && call.args.includes("--part=all")).map((call) => call.args.slice(call.args.indexOf("journey")));
  assert.deepEqual(journeys.at(-1), [
    "journey", `--study=${study}`, "--part=all", "--step=current", "--value=0.1", "--opening-history", `--since=${before.write_sequence}`, "--json",
  ]);
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll('[data-options] [data-option]')].map((node) => node.textContent)`),
    ["I adopt this decision", "Change something", "Explain first"]);
});

// The sealed screens before the final test opens, through Path and the end of each capture, against the exact list of
// accepted differences. Charts are passed in: the checker refuses one drawn before its ticket. The picture is compared.
test("on every sealed screen of the twin, Now differs from the reference's only by the accepted list, current and review", async (t) => {
  if (!hasChrome(t, "The Now check")) return;
  const address = await startChrome(t);
  assert.ok(address);
  const views: Record<string, ObservedView> = {};
  for (const screen of SCREENS) {
    for (const view of ["current", "review"] as const) {
      const key = `${screen.id} ${view}`;
      if (!t29PreOpeningViews.now.includes(key)) continue;
      const build = nowRegion(await renderScreen(t, address, screen, view, t29ReplayLoader("now", key)));
      const reference = writeSequence(excluding(nowRegion(twin(screen.id)[view]), [PREDICT]));
      assert.ok(reference.length > 0, key);
      views[key] = observeT29ScopedDifferences("now", key, build, reference);
    }
  }
  assertT29AcceptedDifferences("now", views);
});

test("on every sealed screen, the whole document differs from the twin's only by the accepted list", async (t) => {
  assert.ok(hasChrome(t, "The document check"));
  const chrome = await startChrome(t);
  assert.ok(chrome);
  const views: Record<string, ObservedView> = {};
  for (const screen of SCREENS) {
    if (!t29PreOpeningViews.document.includes(screen.id)) continue;
    const reference = writeSequence(twin(screen.id).current);
    assert.ok(reference.some((record) => record.values["data-block"] === "path"), screen.id);
    const build = await renderScreen(t, chrome, screen, "current", t29ReplayLoader("document", screen.id));
    views[screen.id] = observeT29ScopedDifferences("document", screen.id, build, reference);
  }
  assertT29AcceptedDifferences("document", views);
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
