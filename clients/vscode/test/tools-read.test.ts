import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import contract from "../contract.json";
import { kept, KEPT } from "./kept";
import { exit, lesson, recorder, withEvaluatorEnvironment } from "./recorder";
import { CHECKOUT, FIRST, invoke, jsonOfSecondLine, keptAnswer, NO_ANSWERS, READ_TOOL, workspace, WRITE_INPUT, WRITE_TOOL } from "./tools-harness";

const STATUS_READS = fs
  .readdirSync(KEPT)
  .filter((name) => name.startsWith("status-") && name.endsWith(".out"))
  .map((name) => name.slice(0, -".out".length))
  .filter((name) => JSON.parse(kept(`${name}.out`)).ok === true);

test("the kept status reads whose ok is true are found", () => {
  assert.ok(STATUS_READS.length >= 10, String(STATUS_READS.length));
});

for (const name of STATUS_READS) {
  test(`the explicit read gives exactly the requested fields of ${name} from the checkout root`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    const calls = recorder(t, keptAnswer(name));
    const fields = ["ok", "write_sequence"];
    const text = await invoke(READ_TOOL, { part: "status", fields });
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].args, [...FIRST, ...contract.read_arguments.filter((argument) => !argument.includes("{n}")).map((argument) => argument.replace("{path}", studies[0]))]);
    assert.deepEqual(calls[0].args.slice(FIRST.length), ["status", `--study=${studies[0]}`, "--json"]);
    assert.equal(calls[0].args.includes("decide"), false);
    assert.equal(calls[0].options.cwd, CHECKOUT);
    const status = JSON.parse(kept(`${name}.out`));
    assert.deepEqual(jsonOfSecondLine(text), { ok: status.ok, write_sequence: status.write_sequence });
  });
}

test("the read tool gives a refusal of the CLI with its error object as printed and its exit code, from one start", async (t) => {
  workspace(t, ["bike"]);
  const calls = recorder(t, keptAnswer("status-not-found"));
  const text = await invoke(READ_TOOL, {});
  assert.equal(calls.length, 1);
  assert.deepEqual(jsonOfSecondLine(text), JSON.parse(kept("status-not-found.out")).error);
  assert.ok(text.split("\n")[0].includes(`exit code ${Number(kept("status-not-found.exit"))}`), text);
});

test("the read tool relays the protected ranking refusal and starts no lesson read", async (t) => {
  withEvaluatorEnvironment(t);
  workspace(t, ["ranking"]);
  const error = { code: "RANKING_HELD_OUT_REFUSED", message: "This Study uses the protected ranking Partition." };
  const calls = recorder(t, exit(2, JSON.stringify({ ok: false, error })));
  assert.deepEqual(jsonOfSecondLine(await invoke(READ_TOOL, {})), error);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length], "journey");
  const environment = calls[0].options.env as NodeJS.ProcessEnv;
  assert.equal(environment?.PATH, process.env.PATH);
  assert.equal(environment?.GITHUB_ACTIONS, undefined);
  assert.equal(environment?.GITHUB_WORKFLOW_REF, undefined);
});

for (const [cause, answer] of NO_ANSWERS) {
  test(`the read tool names the cause ${cause} of a read with no answer, from one start`, async (t) => {
    workspace(t, ["bike"]);
    const calls = recorder(t, answer, answer);
    const text = await invoke(READ_TOOL, {});
    assert.equal(calls.length, 1);
    assert.ok(text.includes(cause), text);
  });
}

test("the causes of the read tool's cases are those of contract.json", () => {
  assert.deepEqual(NO_ANSWERS.map(([cause]) => cause), contract.no_answer_causes);
});

// "The Copilot tools make no profile read." (chadlis/hypotrail#262)
test("neither Copilot tool starts the profile read: the read tool on a Bike read and the write tool with its read after it", async (t) => {
  const { studies } = workspace(t, ["bike"]);
  const calls = recorder(t, keptAnswer("status-success"), keptAnswer("decide-success"), keptAnswer("status-decided"));
  await invoke(READ_TOOL, { part: "status", fields: ["write_sequence"] });
  await invoke(WRITE_TOOL, { ...WRITE_INPUT, study: studies[0] });
  assert.ok(calls.length >= 2, String(calls.length));
  assert.deepEqual(calls.map((call) => call.args[FIRST.length]).filter((command) => command === contract.profile_arguments[0]), []);
});

const journeyRead = {
  ok: true,
  write_sequence: 12,
  todo: [{ message: "A step needs attention." }],
  steps: { current: { id: "discover_data" }, recap: "Start with the data." },
  pause: {
    id: "discover_data",
    question: "Which data does the Study use?",
    panel_line: "Now",
    evidence: [{ label: "The data card", key_paths: ["comparisons[].delta.value"] }],
  },
  cards: { steps: [] },
  glossary: { hidden_in_default: "Read this separately." },
};

test("the default read gives the pause and its position from one journey call", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, exit(0, JSON.stringify(journeyRead)));
  const text = await invoke(READ_TOOL, {});
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=pause", "--step=current", "--json"],
  ]);
  assert.match(text, /Write sequence 12.*1 to handle/);
  assert.equal(jsonOfSecondLine(text).pause.question, journeyRead.pause.question);
  assert.deepEqual(jsonOfSecondLine(text).steps, journeyRead.steps);
  assert.ok(text.includes("The data card"));
  assert.doesNotMatch(text, /key_paths|comparisons\[\]\.delta\.value|hidden_in_default/);
});

test("the pause projects interrupted run details within its UTF-8 byte limit", async (t) => {
  workspace(t, ["auto-mpg"]);
  const run = {
    execution_id: "synthetic-baseline",
    activity: "fit.baseline",
    state: "suspected",
    recoverable: true,
    text: "The mean baseline stopped before it finished, and its outcome is unknown.",
  };
  const withTodo = (runs: unknown[]) => exit(0, JSON.stringify({
    ...journeyRead,
    todo: [{ kind: "execution", runs }, { kind: "reopened", decisions: ["Omitted content"] }],
  }));
  const calls = recorder(t,
    withTodo([null, { ...run, private_metadata: "Omitted metadata" }]),
    withTodo([{ ...run, text: "☃".repeat(2800) }]),
  );
  const detailed = await invoke(READ_TOOL, {});
  assert.deepEqual(jsonOfSecondLine(detailed).todo, [{ kind: "execution", runs: [run] }]);
  assert.doesNotMatch(detailed, /Omitted/);

  const bounded = await invoke(READ_TOOL, {});
  assert.match(bounded, /Write sequence 12\. 2 to handle\./);
  assert.equal(jsonOfSecondLine(bounded).pause.question, journeyRead.pause.question);
  assert.deepEqual(jsonOfSecondLine(bounded).todo, [{
    kind: "execution", details_truncated: true, total_runs: 1,
    runs: [{ execution_id: run.execution_id, activity: run.activity, state: run.state, recoverable: run.recoverable }],
  }]);
  assert.ok(Buffer.byteLength(bounded) <= 8000);
  assert.equal(calls.length, 2);
});

test("the guide can read the post-opening revision option and claim", async (t) => {
  workspace(t, ["auto-mpg"]);
  const criterion_revision = { note: "criterion revised after the final test was opened", status: "exploratory" };
  const path = { ...journeyRead, steps: { ...journeyRead.steps, current: null }, ledger: [], criterion_revision };
  recorder(t, exit(0, JSON.stringify({ ...journeyRead, revisable_criterion: "mae_reduction:0.1" })),
    exit(0, JSON.stringify(path)));
  const pause = jsonOfSecondLine(await invoke(READ_TOOL, { part: "pause", step: "success_criterion" }));
  assert.equal(pause.revisable_criterion, "mae_reduction:0.1");
  const read = jsonOfSecondLine(await invoke(READ_TOOL, { part: "path" }));
  assert.deepEqual(read.criterion_revision, criterion_revision);
});

test("an explicit status read without fields gives sizes and never gives a value", async (t) => {
  workspace(t, ["bike"]);
  const status = { ok: true, study: { name: "Synthetic instruction" }, write_sequence: 12, attempts: ["Hidden content"] };
  recorder(t, exit(0, JSON.stringify(status)));
  const text = await invoke(READ_TOOL, { part: "status" });
  assert.deepEqual(jsonOfSecondLine(text), Object.fromEntries(
    Object.entries(status).map(([key, value]) => [key, Buffer.byteLength(JSON.stringify(value))]),
  ));
  assert.doesNotMatch(text, /Synthetic instruction|Hidden content/);
});

test("a status read gives just the requested own top-level fields", async (t) => {
  const { studies } = workspace(t, ["bike"]);
  const status = { ok: true, write_sequence: 12, attempts: ["Hidden content"] };
  const calls = recorder(t, exit(0, JSON.stringify(status)));
  const text = await invoke(READ_TOOL, { part: "status", fields: ["write_sequence", "toString", "attempts.0"] });
  assert.deepEqual(jsonOfSecondLine(text), { write_sequence: 12 });
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [["status", `--study=${studies[0]}`, "--json"]]);
});

test("the default read on a Bike Study says no journey and gives a summary without records", async (t) => {
  workspace(t, ["bike"]);
  const unsupported = { ok: false, error: { code: "UNSUPPORTED_CAPABILITY" } };
  const calls = recorder(t, exit(2, JSON.stringify(unsupported)), exit(0, JSON.stringify({
    ok: true, write_sequence: 12, attempts: [{ id: "synthetic-attempt" }],
  })));
  const text = await invoke(READ_TOOL, {});
  assert.match(text, /Track serves no journey\./);
  assert.match(text, /Write sequence 12.*0 to handle/);
  assert.doesNotMatch(text, /synthetic-attempt|attempts/);
  assert.deepEqual(calls.map(({ args }) => args[FIRST.length]), ["journey", "status"]);
});

test("the default read on a Bike Study counts the status read's items to handle", async (t) => {
  workspace(t, ["bike"]);
  const unsupported = { ok: false, error: { code: "UNSUPPORTED_CAPABILITY" } };
  recorder(t, exit(2, JSON.stringify(unsupported)), exit(0, JSON.stringify({
    ok: true, write_sequence: 7, next_step: { kind: "decide", to_handle: [{ id: "a" }, { id: "b" }] },
  })));
  const text = await invoke(READ_TOOL, {});
  assert.match(text, /Track serves no journey\.\nWrite sequence 7\. 2 to handle\.$/);
  assert.doesNotMatch(text, /decide|"a"/);
});

test("the cards read keeps labels and removes raw chart data at every depth", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const cards = { steps: [{ title: "Sample table", questions: [{ chart_data: ["synthetic-row"], title: "Sample values" }] }] };
  const calls = recorder(t, exit(0, JSON.stringify({ ...journeyRead, cards })));
  const text = await invoke(READ_TOOL, { part: "cards", step: "discover_data" });
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=cards", "--step=discover_data", "--json"],
  ]);
  assert.deepEqual(jsonOfSecondLine(text).cards, { steps: [{ title: "Sample table", questions: [{ title: "Sample values" }] }] });
  assert.doesNotMatch(text, /chart_data|synthetic-row|Which data/);
});

test("the read caps UTF-8 bytes and falls back to keys without values", async (t) => {
  workspace(t, ["auto-mpg"]);
  const pause = { question: "☃".repeat(2800) };
  assert.ok(JSON.stringify(pause).length < 8000);
  recorder(t, exit(0, JSON.stringify({ ...journeyRead, pause })));
  const text = await invoke(READ_TOOL, {});
  assert.ok(Buffer.byteLength(text) <= 8000);
  assert.match(text, /Ask for one part, one step or one station\./);
  assert.match(text, /pause/);
  assert.doesNotMatch(text, /☃/);
});

test("both the Study and Track lesson forms list stations or return only lessons at the selected station", async (t) => {
  const { studies } = workspace(t, ["bike"]);
  const stations = Array.from({ length: 8 }, (_, index) => ({
    id: `synthetic-${index}`, title: `Station ${index}`, purpose: "Omitted station guidance",
  }));
  const lessons = [
    { id: "sample-lesson", station: stations[1].id, title: "Selected lesson", key_paths: ["attempts[].artifacts.path"] },
    { id: "other-lesson", station: stations[0].id, title: "Unselected lesson" },
  ];
  const calls = recorder(t, lesson(exit(0, JSON.stringify({ ok: true, stations, lessons, cards: [] }))));
  const expectedList = { stations: stations.map(({ id, title }) => ({ id, title })) };
  assert.deepEqual(jsonOfSecondLine(await invoke(READ_TOOL, { part: "lesson" })), expectedList);
  assert.deepEqual(jsonOfSecondLine(await invoke(READ_TOOL, { track: "temporal_regression" })), expectedList);
  const text = await invoke(READ_TOOL, { track: "temporal_regression", station: stations[1].id });
  assert.deepEqual(jsonOfSecondLine(text), { lessons: [{ id: lessons[0].id, station: stations[1].id, title: lessons[0].title }] });
  assert.doesNotMatch(text, /attempts\[\]|Unselected lesson|Omitted station guidance/);
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["lesson", `--study=${studies[0]}`, "--json"],
    ["lesson", "--track=temporal_regression", "--json"],
    ["lesson", "--track=temporal_regression", "--json"],
  ]);
});

for (const [part, keys] of [
  ["path", ["steps"]],
  ["glossary", ["glossary"]],
] as const) {
  test(`the ${part} read gives only its selected journey section`, async (t) => {
    const { studies } = workspace(t, ["auto-mpg"]);
    const calls = recorder(t, exit(0, JSON.stringify(journeyRead)));
    const result = jsonOfSecondLine(await invoke(READ_TOOL, { part }));
    assert.deepEqual(Object.keys(result), ["write_sequence", ...keys]);
    assert.deepEqual(result[keys[0]], journeyRead[keys[0]]);
    assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
      ["journey", `--study=${studies[0]}`, `--part=${part}`, "--json"],
    ]);
  });
}

test("a choice value goes to the CLI as one argument beside its step", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, exit(0, JSON.stringify(journeyRead)));
  await invoke(READ_TOOL, { part: "pause", step: "a-step", value: "--a-value" });
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=pause", "--step=a-step", "--value=--a-value", "--json"],
  ]);
});

test("invalid read selectors do not start any process", async (t) => {
  workspace(t, ["auto-mpg"]);
  const calls = recorder(t, exit(0, JSON.stringify(journeyRead)));
  for (const selectors of [{ part: "all" }, { part: "path", step: "current" }, { part: "status", fields: "decisions" },
    { part: "cards", value: "adopt" }, { part: "pause", station: "intake" }]) {
    const text = await invoke(READ_TOOL, selectors);
    assert.match(text, /^(Choose|Give) /);
    assert.ok(Buffer.byteLength(text) <= 8000);
  }
  assert.deepEqual(calls, []);
});

// The kept reads of the Auto MPG walk (T19b): each state's Now card, as the CLI's cards part serves it, through the tool.
const PARITY_STATES = fs.readdirSync(`${KEPT}/parity-mpg`).filter((name) => name.endsWith(".journey.out")).sort();

test("each kept state's Now card reaches the chat within its bound and without the panel-only parts", async (t) => {
  workspace(t, ["auto-mpg"]);
  for (const name of PARITY_STATES) {
    const read = JSON.parse(fs.readFileSync(`${KEPT}/parity-mpg/${name}`, "utf8"));
    const now = read.cards.steps.filter((step: { n: number }) => step.n === read.cards.current);
    // The kept files shorten record IDs; the real ones are as long as a digest or a UUID.
    const answer = JSON.stringify({ ...read, cards: { ...read.cards, steps: now } })
      .replaceAll("exploration-SHA256", `exploration-${"0".repeat(64)}`).replaceAll("workload-SHORT", "workload-0123456789abcdef");
    recorder(t, exit(0, answer));
    const text = await invoke(READ_TOOL, { part: "cards" });
    assert.ok(Buffer.byteLength(text) <= 8000, name);
    assert.doesNotMatch(text, /Ask for one part/, name);
    assert.doesNotMatch(text, /chart_data|other_charts|"cites"|"source":\{"kind"/, name);
    const cards = jsonOfSecondLine(text).cards;
    const served = JSON.parse(answer).cards.steps;
    assert.equal(cards.steps.length, served.length, name);
    for (const [index, step] of cards.steps.entries()) {
      assert.deepEqual(step.questions.map((question: { reading: unknown }) => question.reading),
        served[index].questions.map((question: { reading: unknown }) => question.reading), name);
    }
  }
});

test("the step card fold is read at its sequence and served as its text, within the read's bound", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const segments = [
    { text: "**Model choice**\n- The linear model: MAE " },
    { text: "7.32", value: 7.323, path: "tabular.models.candidate.mae", record_id: "comparison-a", format: "f2" },
    { text: " mpg." },
  ];
  const title = "The step's card as the engine reads it, figures included (what the panel shows)";
  const calls = recorder(t, exit(0, JSON.stringify({ ok: true, schema_version: "journey-step-card/1", write_sequence: 72, title, segments })));
  const text = await invoke(READ_TOOL, { part: "fold", fold: "step_card", at_sequence: 72 });
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=step-card", "--at-sequence=72", "--json"],
  ]);
  assert.ok(text.startsWith("Study fold: show it under its title, word for word."), text);
  assert.deepEqual(jsonOfSecondLine(text), { write_sequence: 72, title, text: "**Model choice**\n- The linear model: MAE 7.32 mpg." });
});

test("a fold read needs part fold, a declared fold and a sequence together, and otherwise starts nothing", async (t) => {
  workspace(t, ["bike"]);
  const calls = recorder(t);
  for (const input of [
    { part: "fold", fold: "data_card" }, { part: "fold", at_sequence: 3 }, { fold: "data_card", at_sequence: 3 },
    { part: "pause", fold: "data_card", at_sequence: 3 }, { part: "fold", fold: "sample", at_sequence: 3 },
    { part: "fold", fold: "quality_first", at_sequence: -1 }, { part: "fold", fold: "quality_first", at_sequence: "3" },
  ]) {
    assert.match(await invoke(READ_TOOL, input), /^For a fold read, give part fold/, JSON.stringify(input));
  }
  assert.equal(calls.length, 0);
});
