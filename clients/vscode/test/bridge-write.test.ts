import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import contract from "../contract.json";
import * as bridge from "../src/bridge";
import { writeChart, writeDelivery } from "../src/journey/handlers/writes";
import { newRequestId, readStudy, recordDecision, type DecisionInput } from "../src/bridge";
import { kept } from "./kept";
import { exit, recorder, type Answer } from "./recorder";

const ROOT = "/checkout";
const STUDY = "/work/runs/bike";
const FIRST = ["run", "--no-sync", "python", "-m", "hypotrail"];

type ArgumentList = { name: string; study: string; decision: DecisionInput; arguments: string[] };
const LISTS: ArgumentList[] = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "test", "decide-arguments.json"), "utf8"));

function keptAnswer(name: string): Answer {
  return exit(Number(kept(`${name}.exit`)), kept(`${name}.out`), kept(`${name}.err`));
}

const DECISION: DecisionInput = LISTS[1].decision;

for (const list of [...LISTS.slice(0, 2), ...LISTS.slice(3)]) {
  test(`a Decision with ${list.name} starts decide with the whole list of arguments, 120 s and no shell key`, async (t) => {
    const calls = recorder(t, keptAnswer("decide-success"));
    await recordDecision(ROOT, list.study, list.decision);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].program, "uv");
    assert.deepEqual(calls[0].args, [...FIRST, ...list.arguments]);
    assert.equal(calls[0].options.cwd, ROOT);
    assert.equal(calls[0].options.timeout, 120000);
    assert.equal(calls[0].options.maxBuffer, 16777216);
    assert.equal("shell" in calls[0].options, false);
  });
}

test("a success of decide gives back the CLI's object, decision and replayed included", async (t) => {
  recorder(t, keptAnswer("decide-success"));
  const outcome = await recordDecision(ROOT, STUDY, DECISION);
  const printed = JSON.parse(kept("decide-success.out"));
  assert.equal(outcome.outcome, "success");
  const object = (outcome as { object: Record<string, unknown> }).object;
  assert.deepEqual(Object.keys(object).sort(), Object.keys(printed).sort());
  for (const key of Object.keys(printed)) assert.deepEqual(object[key], printed[key], key);
});

// Each export of the bridge, marked true when calling it starts a process.
const EXPORTS: Record<string, boolean> = { checkoutRoot: false, readStudy: true, readJourney: true, readJourneyFold: true, readDeliveryFile: true, checkNumbers: true, advanceJourney: true, automaticJourney: true, answerJourney: true, readFigures: true, readProfile: true, readLesson: true, readTrackLesson: true, isLessonTrack: false, recordDecision: true, publishJourneyDelivery: true, recordInterruption: true, newRequestId: false, missingInputs: false };
// The starter of the run tool, which starts the arguments the tool built: its commands are those of the tool's own contract.
const RUN_STARTER = "runCommand";

test("the bridge's exports are the test's list and the run tool's starter, both ways, and its other starters start only their documented commands", async (t) => {
  assert.deepEqual(Object.keys(bridge).sort(), [...Object.keys(EXPORTS), RUN_STARTER].sort());
  const calls = recorder(t, exit(0, kept("status-success.out")));
  const exported = bridge as unknown as Record<string, (...args: unknown[]) => unknown>;
  for (const [name, starts] of Object.entries(EXPORTS)) {
    const before = calls.length;
    if (name === "readTrackLesson") {
      await exported[name](ROOT, "temporal_regression");
      assert.deepEqual(calls[before].args, [...FIRST, "lesson", "--track=temporal_regression", "--json"]);
    } else if (name === "advanceJourney") {
      await exported[name](ROOT, STUDY, 12, "advance-request");
      assert.deepEqual(calls[before].args, [
        ...FIRST, "journey", "advance", `--study=${STUDY}`, "--read-sequence=12", "--request-id=advance-request", "--json",
      ]);
    } else if (name === "automaticJourney") {
      await exported[name](ROOT, STUDY, 12);
      assert.deepEqual(calls[before].args, [
        ...FIRST, "journey", "automatic", `--study=${STUDY}`, "--read-sequence=12", "--json",
      ]);
      assert.equal((calls[before].options.env as NodeJS.ProcessEnv).HYPOTRAIL_RUN_TOOL, "1");
    } else if (name === "publishJourneyDelivery") {
      await exported[name](ROOT, STUDY, "lesson", "/tmp/lesson.html", 8);
      assert.deepEqual(calls[before].args, [
        ...FIRST, "report", `--study=${STUDY}`, "--lesson", "--out=/tmp/lesson.html", "--read-sequence=8", "--json",
      ]);
    } else if (name === "recordInterruption") {
      await exported[name](ROOT, STUDY, "interrupted-fit", 8, ["Record the interruption."]);
      assert.deepEqual(calls[before].args, [
        ...FIRST, "recover", `--study=${STUDY}`, "--attempt=interrupted-fit", "--read-sequence=8", "--words-stdin", "--json",
      ]);
      const env = calls[before].options.env as NodeJS.ProcessEnv;
      assert.equal(env.HYPOTRAIL_RUN_TOOL, "1");
      assert.equal(env.HYPOTRAIL_RUN_TOOL_RECEIPT, "1");
      assert.equal(env.HYPOTRAIL_TABULAR_FINAL_FILE, undefined);
      assert.equal(env.HYPOTRAIL_TABULAR_FINAL_SHA256, undefined);
    } else if (name === "checkNumbers") {
      await exported[name](ROOT, STUDY, "Synthetic draft.");
      assert.deepEqual(calls[before].args, [...FIRST, "numbers", "check", `--study=${STUDY}`, "--text=-", "--json"]);
    } else if (name === "readJourney") {
      await exported[name](ROOT, STUDY, "pause", "current");
      assert.deepEqual(calls[before].args, [...FIRST, "journey", `--study=${STUDY}`, "--part=pause", "--step=current", "--json"]);
    } else if (name === "readDeliveryFile") {
      const receipt = "a".repeat(64);
      await exported[name](ROOT, STUDY, receipt, "lesson\t{path}.html");
      assert.deepEqual(calls[before].args, [
        ...FIRST, "journey", `--study=${STUDY}`, "--part=delivery-file", `--receipt=${receipt}`, "--file-name=lesson\t{path}.html", "--json",
      ]);
    } else if (name === "readJourneyFold") {
      await exported[name](ROOT, STUDY, "data_card", 3);
      await exported[name](ROOT, STUDY, "quality_second", 20);
      await exported[name](ROOT, STUDY, "step_card", 72);
      assert.deepEqual(calls.slice(before).map((call) => call.args), [
        [...FIRST, "journey", `--study=${STUDY}`, "--part=data-card", "--at-sequence=3", "--json"],
        [...FIRST, "journey", `--study=${STUDY}`, "--part=preparation-quality", "--quality-part=second", "--at-sequence=20", "--json"],
        [...FIRST, "journey", `--study=${STUDY}`, "--part=step-card", "--at-sequence=72", "--json"],
      ]);
      continue;
    } else if (name === "answerJourney") {
      await exported[name](ROOT, STUDY, { pauseId: "discover_data", optionId: "continue", requestId: "request", readSequence: 2 });
      assert.deepEqual(calls[before].args, [
        ...FIRST, "journey", "answer", `--study=${STUDY}`, "--pause=discover_data", "--option=continue",
        "--channel=chat_choice", "--request-id=request", "--read-sequence=2", "--json",
      ]);
    } else {
      await exported[name](ROOT, STUDY, DECISION);
    }
    assert.equal(calls.length - before, starts ? 1 : 0, name);
  }
  const before = calls.length;
  await writeChart(ROOT, STUDY, 8);
  await writeDelivery(ROOT, STUDY, "W5", "/tmp/lesson.html", 8);
  await writeDelivery(ROOT, STUDY, "W7", "/tmp/handoff", 8);
  assert.match(calls[before].args.find((arg) => arg.startsWith("--request-id=")) ?? "", /^--request-id=[0-9a-f-]{36}$/);
  assert.deepEqual(calls.slice(before).map((call) => call.args.filter((arg) => !arg.startsWith("--request-id="))), [
    [...FIRST, "explore", `--study=${STUDY}`, "--analysis=target_summary", "--read-sequence=8", "--json"],
    [...FIRST, "report", `--study=${STUDY}`, "--lesson", "--out=/tmp/lesson.html", "--read-sequence=8", "--json"],
    [...FIRST, "report", `--study=${STUDY}`, "--handoff", "--out=/tmp/handoff", "--read-sequence=8", "--json"],
  ]);
  assert.equal((calls[before].options.env as NodeJS.ProcessEnv).HYPOTRAIL_RUN_TOOL, "1");
  for (const call of calls.slice(before + 1)) {
    const env = call.options.env as NodeJS.ProcessEnv;
    assert.equal(env.HYPOTRAIL_RUN_TOOL, undefined);
    assert.equal(env.HYPOTRAIL_RUN_TOOL_RECEIPT, undefined);
    assert.equal(env.HYPOTRAIL_TABULAR_FINAL_FILE, undefined);
    assert.equal(env.HYPOTRAIL_TABULAR_FINAL_SHA256, undefined);
  }
  const commands = new Set(calls.map((call) => call.args[call.args.indexOf("hypotrail") + 1]));
  assert.deepEqual([...commands].sort(), [...contract.reads, ...contract.writes, "journey", "numbers", "recover"].sort());
});

test("the run tool's starter starts the arguments it is given whole, after the first ones, with the write's limits, no shell, and once", async (t) => {
  const calls = recorder(t, { error: { code: null, killed: true, signal: "SIGTERM" } });
  const args = ["run", "ml", `--study=${STUDY}`, "--config=seasonal_7; rm -rf ~", "--json"];
  const outcome = await bridge.runCommand(ROOT, args);
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].args, [...FIRST, ...args]);
  assert.equal(calls[0].options.cwd, ROOT);
  assert.equal(calls[0].options.timeout, 120000);
  assert.equal(calls[0].options.maxBuffer, 16777216);
  assert.equal("shell" in calls[0].options, false);
  assert.deepEqual(outcome, { outcome: "no_answer", cause: "timeout", exit_code: null, note: "outcome unknown" });
});

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

test("newRequestId gives a new UUID at each call", () => {
  const first = newRequestId();
  const second = newRequestId();
  assert.match(first, UUID);
  assert.match(second, UUID);
  assert.notEqual(first, second);
});

test("a write that gets no answer is not repeated by the bridge", async (t) => {
  const calls = recorder(t, { error: { code: null, killed: true, signal: "SIGTERM" } });
  const outcome = await recordDecision(ROOT, STUDY, DECISION);
  assert.equal(outcome.outcome, "no_answer");
  assert.equal(calls.length, 1);
});

test("a repeat with the same id reaches the CLI with the same --request-id and gives back replayed as the CLI says", async (t) => {
  const calls = recorder(t, keptAnswer("decide-success"), keptAnswer("decide-replay"));
  const decision = { ...DECISION, request_id: "panel-1", read_sequence: 12 };
  await recordDecision(ROOT, STUDY, decision);
  const repeat = await recordDecision(ROOT, STUDY, decision);
  assert.equal(calls.length, 2);
  const ids = calls.map((call) => call.args.filter((argument) => argument.startsWith("--request-id=")));
  assert.deepEqual(ids, [["--request-id=panel-1"], ["--request-id=panel-1"]]);
  assert.equal(repeat.outcome, "success");
  assert.equal((repeat as { object: Record<string, unknown> }).object.replayed, true);
});

const FIELDS = ["question", "option", "author", "cited_ids", "source", "request_id", "read_sequence"];

const REFUSED: [string, Record<string, unknown>, string[]][] = [
  ["question undefined", { question: undefined }, ["question"]],
  ["question empty", { question: "" }, ["question"]],
  ["question a number", { question: 1 }, ["question"]],
  ["option undefined", { option: undefined }, ["option"]],
  ["option empty", { option: "" }, ["option"]],
  ["author undefined", { author: undefined }, ["author"]],
  ["author a number", { author: 1 }, ["author"]],
  ["cited_ids undefined", { cited_ids: undefined }, ["cited_ids"]],
  ["cited_ids a string", { cited_ids: "817d7c96" }, ["cited_ids"]],
  ["cited_ids holds an empty string", { cited_ids: ["a", ""] }, ["cited_ids"]],
  ["cited_ids holds undefined", { cited_ids: ["a", undefined] }, ["cited_ids"]],
  ["source null", { source: null }, ["source"]],
  ["source a number", { source: 1 }, ["source"]],
  ["request_id undefined", { request_id: undefined }, ["request_id"]],
  ["request_id empty", { request_id: "" }, ["request_id"]],
  ["request_id a number", { request_id: 42 }, ["request_id"]],
  ["read_sequence undefined", { read_sequence: undefined }, ["read_sequence"]],
  ["read_sequence -1", { read_sequence: -1 }, ["read_sequence"]],
  ["read_sequence 1.5", { read_sequence: 1.5 }, ["read_sequence"]],
  ["read_sequence the string 12", { read_sequence: "12" }, ["read_sequence"]],
  ["read_sequence NaN", { read_sequence: NaN }, ["read_sequence"]],
  ["read_sequence 2 to the power 53", { read_sequence: 2 ** 53 }, ["read_sequence"]],
  ["all seven", { question: "", option: undefined, author: 1, cited_ids: "a", source: null, request_id: "", read_sequence: -1 }, FIELDS],
];

for (const [name, change, missing] of REFUSED) {
  test(`a write whose ${name} starts no process and is a client_refusal`, async (t) => {
    const calls = recorder(t, keptAnswer("decide-success"));
    const outcome = await recordDecision(ROOT, STUDY, { ...DECISION, source: "a source", ...change } as unknown as DecisionInput);
    assert.equal(calls.length, 0);
    assert.deepEqual(outcome, { outcome: "client_refusal", missing });
  });
}

test("the fields of a client_refusal are those of contract.json, in its order", async (t) => {
  recorder(t);
  const none = { question: 0, option: 0, author: 0, cited_ids: 0, source: 0, question_id: 0, option_id: 0, words: 0, channel: 0, by: 0, request_id: 0, read_sequence: "x" };
  assert.deepEqual(await recordDecision(ROOT, STUDY, none as unknown as DecisionInput), { outcome: "client_refusal", missing: contract.client_refusal_fields });
});

test("a write with no id after a write that had one is still a client_refusal: the bridge holds no id", async (t) => {
  const calls = recorder(t, keptAnswer("decide-success"));
  await recordDecision(ROOT, STUDY, { ...DECISION, request_id: "panel-1" });
  const { request_id, ...withoutId } = { ...DECISION, request_id: "panel-1" };
  void request_id;
  assert.deepEqual(await recordDecision(ROOT, STUDY, withoutId as DecisionInput), { outcome: "client_refusal", missing: ["request_id"] });
  assert.equal(calls.length, 1);
});

const STARTED: [string, Record<string, unknown>, Answer | undefined, (args: string[], outcome: Record<string, unknown>) => void][] = [
  ["the question one space", { question: " " }, undefined, (args) => assert.ok(args.includes("--question= "))],
  ["the author nobody", { author: "nobody" }, keptAnswer("decide-invalid-arguments"), (_, outcome) => assert.equal(outcome.outcome, "refusal")],
  ["an empty list of cited ids", { cited_ids: [] }, keptAnswer("decide-invalid-arguments"), (args, outcome) => {
    assert.equal(args.some((argument) => argument.startsWith("--artifact")), false);
    assert.equal(outcome.outcome, "refusal");
  }],
  ["no source", { source: undefined }, undefined, (args) => assert.equal(args.some((argument) => argument.startsWith("--source")), false)],
  ["the source empty", { source: "" }, undefined, (args) => assert.ok(args.includes("--source="))],
  ["the id a and the Write sequence 0", { request_id: "a", read_sequence: 0 }, undefined, (args) => {
    assert.ok(args.includes("--request-id=a"));
    assert.ok(args.includes("--read-sequence=0"));
  }],
];

for (const [name, change, answer, check] of STARTED) {
  test(`a write with ${name} starts one process`, async (t) => {
    const calls = recorder(t, answer ?? keptAnswer("decide-success"));
    const outcome = await recordDecision(ROOT, STUDY, { ...DECISION, ...change } as DecisionInput);
    assert.equal(calls.length, 1);
    check(calls[0].args, outcome as unknown as Record<string, unknown>);
  });
}

test("the Write sequence a write passes is the one the caller read", async (t) => {
  const status = JSON.parse(kept("status-success.out"));
  assert.equal(status.write_sequence, 12);
  const calls = recorder(t, exit(0, kept("status-success.out")), keptAnswer("decide-success"));
  const read = await readStudy(ROOT, STUDY);
  const writeSequence = (read as unknown as { object: { write_sequence: number } }).object.write_sequence;
  await recordDecision(ROOT, STUDY, { ...DECISION, read_sequence: writeSequence });
  assert.equal(calls.length, 2);
  assert.ok(calls[1].args.includes("--read-sequence=12"));
});

const REFUSALS = ["decide-study-changed", "decide-write-sequence-ahead", "decide-request-conflict", "decide-invalid-arguments", "decide-study-not-found"];

for (const name of REFUSALS) {
  test(`the refusal ${name} is given back as the CLI printed it`, async (t) => {
    recorder(t, keptAnswer(name));
    const outcome = await recordDecision(ROOT, STUDY, DECISION);
    const printed = JSON.parse(kept(`${name}.out`)).error;
    assert.equal(outcome.outcome, "refusal");
    const error = (outcome as { error: Record<string, unknown> }).error;
    assert.equal(error.code, printed.code);
    assert.equal(error.message, printed.message);
    assert.deepEqual(Object.keys(error).sort(), Object.keys(printed).sort());
    for (const key of Object.keys(printed)) assert.deepEqual(error[key], printed[key], key);
  });
}

const NO_ANSWERS: [string, Answer][] = [
  ["not_started", { error: { code: "ENOENT" } }],
  ["timeout", { error: { code: null, killed: true, signal: "SIGTERM" } }],
  ["too_large", { error: { code: "ERR_CHILD_PROCESS_STDIO_MAXBUFFER", killed: true, signal: "SIGTERM" } }],
  ["no_json", exit(0, "")],
  ["inconsistent", exit(0, kept("decide-study-changed.out"))],
];

for (const [cause, answer] of NO_ANSWERS) {
  test(`a write with no answer (${cause}) is worded outcome unknown, and a read is not`, async (t) => {
    recorder(t, answer, answer);
    const write = await recordDecision(ROOT, STUDY, DECISION);
    const read = await readStudy(ROOT, STUDY);
    assert.equal(write.outcome, "no_answer");
    assert.equal((write as { cause: string }).cause, cause);
    assert.ok(JSON.stringify(write).includes("outcome unknown"));
    assert.equal(contract.write_no_answer_words, "outcome unknown");
    assert.equal(read.outcome, "no_answer");
    assert.equal(JSON.stringify(read).includes("outcome unknown"), false);
  });
}

const TEXTS = ["a b", 'a "b"', "a;b", "a$(b)", "a\nb", "-x", "--study"];

for (const field of ["question", "option", "source"] as const) {
  for (const text of TEXTS) {
    test(`the ${field} ${JSON.stringify(text)} reaches the CLI inside its one argument, unchanged`, async (t) => {
      const calls = recorder(t, keptAnswer("decide-success"));
      await recordDecision(ROOT, STUDY, { ...DECISION, [field]: text });
      assert.equal(calls.length, 1);
      const given = calls[0].args.filter((argument) => argument.startsWith(`--${field}=`));
      assert.deepEqual(given, [`--${field}=${text}`]);
    });
  }
}

test("the options decide is given are those of contract.json, in its order, the optional one only when given", async (t) => {
  const calls = recorder(t, keptAnswer("decide-success"), keptAnswer("decide-success"), keptAnswer("decide-success"));
  await recordDecision(ROOT, STUDY, LISTS[0].decision);
  await recordDecision(ROOT, STUDY, LISTS[1].decision);
  await recordDecision(ROOT, STUDY, { ...LISTS[3].decision, source: "the owner, in chat" });
  const names = (args: string[]) => [...new Set(args.slice(FIRST.length + 1).map((argument) => argument.split("=")[0]))];
  const without = (absent: string[]) => contract.decide_options.filter((option) => !absent.includes(option));
  assert.deepEqual(names(calls[0].args), without(contract.decide_optional_options.filter((option) => option !== "--source")));
  assert.deepEqual(names(calls[1].args), without(contract.decide_optional_options));
  assert.deepEqual(names(calls[2].args), contract.decide_options);
  assert.equal(calls[0].args[FIRST.length], contract.writes[0]);
  assert.equal(calls[0].options.timeout, contract.write_timeout_ms);
});

// Each input of the words, the ids and the label that the bridge refuses, with the field the refusal names: no process starts.
const LIMIT = contract.words_limit_characters;
const WORDS_REFUSED: [string, Partial<Record<keyof DecisionInput, unknown>>, string][] = [
  ["words that is a text, not a list", { words: "keep it" }, "words"],
  ["words that is an empty list", { words: [] }, "words"],
  ["words that holds an empty text", { words: ["keep it", ""] }, "words"],
  ["words that holds a number", { words: ["keep it", 3] }, "words"],
  [`words of ${LIMIT + 1} characters in total, in two texts`, { words: ["a".repeat(LIMIT), "b"] }, "words"],
  [`words of ${LIMIT + 1} characters in total, counted as code points`, { words: ["\u00e9".repeat(LIMIT - 1), "\u{1F600}\u{1F600}"] }, "words"],
  ["a question_id that is not a text", { question_id: 1 }, "question_id"],
  ["an option_id that is not a text", { option_id: ["keep_control"] }, "option_id"],
  ["a channel that is not a text", { channel: true }, "channel"],
  ["a by that is not a text", { by: { name: "owner" } }, "by"],
];

for (const [name, change, field] of WORDS_REFUSED) {
  test(`${name} is a client_refusal that names ${field}, and no process starts`, async (t) => {
    const calls = recorder(t, keptAnswer("decide-success"));
    const outcome = await recordDecision(ROOT, STUDY, { ...LISTS[3].decision, ...change } as DecisionInput);
    assert.deepEqual(outcome, { outcome: "client_refusal", missing: [field] });
    assert.equal(calls.length, 0);
  });
}

test(`words of exactly ${LIMIT} characters in total start decide, with one --words= per text`, async (t) => {
  const calls = recorder(t, keptAnswer("decide-success"));
  const words = ["\u00e9".repeat(LIMIT - 2), "\u{1F600}\u{1F600}"];
  await recordDecision(ROOT, STUDY, { ...LISTS[3].decision, words });
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].args.filter((argument) => argument.startsWith("--words=")), words.map((text) => `--words=${text}`));
});
