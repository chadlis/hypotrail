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

const qualityRead = {
  schema_version: "journey-preparation-quality/1",
  write_sequence: 12,
  part: "first",
  title: "What the quality check found, column by column",
  segments: [
    { text: "cylinders: " },
    { text: "2", value: 2, path: "values.missing.0.n_missing", record_id: "exploration-synthetic", format: "int" },
  ],
};

test("the Quality read starts only the selected part at the exact pause sequence and relays cited segments", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const second = { ...qualityRead, part: "second" };
  const calls = recorder(t, exit(0, JSON.stringify({
    ok: true,
    ...second,
    segments: second.segments.map((segment) => ({ ...segment, rows: ["synthetic-row"], chart_data: ["synthetic-chart"] })),
    rows: ["synthetic-row"],
  })));
  const text = await invoke(READ_TOOL, { study: studies[0], part: "preparation-quality", quality_part: "second", at_sequence: 12 });
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=preparation-quality", "--quality-part=second", "--at-sequence=12", "--json"],
  ]);
  assert.deepEqual(jsonOfSecondLine(text), second);
  assert.doesNotMatch(text, /synthetic-row|synthetic-chart|chart_data/);
});

test("invalid Quality selectors and mixed read options never start the CLI", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, exit(0, JSON.stringify(qualityRead)));
  const input = { study: studies[0], part: "preparation-quality", quality_part: "first", at_sequence: 12 };
  for (const invalid of [
    { quality_part: undefined }, { quality_part: "all" }, { at_sequence: undefined }, { at_sequence: "12" },
    { at_sequence: -1 }, { at_sequence: 1.5 }, { at_sequence: 2 ** 53 },
    { track: "temporal_regression" }, { step: "current" }, { value: "draft" },
    { since: 0 }, { station: "intro" }, { fields: ["write_sequence"] }, { part: "pause" },
  ]) {
    const text = await invoke(READ_TOOL, { ...input, ...invalid });
    assert.match(text, /^(Choose|Give) /);
  }
  assert.deepEqual(calls, []);
});

test("the Quality read relays a stale pause sequence refusal without another call", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const error = { code: "STUDY_CHANGED", details: { read_sequence: 12, write_sequence: 14 } };
  const calls = recorder(t, exit(6, JSON.stringify({ ok: false, error })));
  const text = await invoke(READ_TOOL, { study: studies[0], part: "preparation-quality", quality_part: "first", at_sequence: 12 });
  assert.match(text, /exit code 6/);
  assert.deepEqual(jsonOfSecondLine(text), error);
  assert.equal(calls.length, 1);
});

test("the Quality read rejects a mismatched sequence or invalid cited segment", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t,
    exit(0, JSON.stringify({ ok: true, ...qualityRead, write_sequence: 14 })),
    exit(0, JSON.stringify({ ok: true, ...qualityRead, segments: [{ text: "synthetic-value", value: "4" }] })),
  );
  const input = { study: studies[0], part: "preparation-quality", quality_part: "first", at_sequence: 12 };
  for (const _ of [0, 1]) {
    const text = await invoke(READ_TOOL, input);
    assert.match(text, /inconsistent/);
    assert.doesNotMatch(text, /synthetic-value|cylinders/);
  }
  assert.equal(calls.length, 2);
});

test("the Quality read uses the UTF-8 cap on the relayed tool text", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const large = { ok: true, ...qualityRead, segments: [{ text: "☃".repeat(2800) }] };
  assert.ok(JSON.stringify(large).length < 8000);
  recorder(t, exit(0, JSON.stringify(large)));
  const text = await invoke(READ_TOOL, { study: studies[0], part: "preparation-quality", quality_part: "first", at_sequence: 12 });
  assert.ok(Buffer.byteLength(text) <= 8000);
  assert.match(text, /Ask for one part, one step or one station\./);
  assert.match(text, /segments/);
  assert.doesNotMatch(text, /☃/);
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
