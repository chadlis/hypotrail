// The three language-model tools Copilot chat calls: a read of the Study, with no side effect, the write of a Decision, and
// the run tool, which starts one command of its contract (`run-tool.contract.md`) and may write records, never an act.
// Each starts its processes through the bridge. The read serves one part of the Study.
// It takes the Study the walk finds, or the folder given as `study` when the walk finds it; the write and the run tool take only
// the folder given as `study`, when the walk finds it. Otherwise they refuse and start nothing.
import * as vscode from "vscode";
import * as path from "node:path";
import contract from "../contract.json";
import { checkoutRoot, isLessonTrack, missingInputs, newRequestId, readJourney, readJourneyFold, readLesson, readStudy, readTrackLesson, recordDecision, recordInterruption, runCommand, type Outcome } from "./bridge";
import { keepPick } from "./journey/picked";
import { decisionLevel, decisionUnconfirmed, levelLine, PERSON_ONLY_STEPS, PR_LEVEL, recordedInModal, UNDECLARED_LEVEL } from "./person-only";
import { findStudies, workspaceFolders } from "./studies";

type ReadInput = {
  study?: unknown;
  track?: unknown;
  part?: unknown;
  step?: unknown;
  value?: unknown;
  station?: unknown;
  fields?: unknown;
  fold?: unknown;
  at_sequence?: unknown;
  since?: unknown;
  delegation?: unknown;
};

type DecideInput = {
  question?: unknown;
  option?: unknown;
  author?: unknown;
  cited_ids?: unknown;
  source?: unknown;
  read_sequence?: unknown;
  study?: unknown;
  words?: unknown;
  question_id?: unknown;
  option_id?: unknown;
  by?: unknown;
};

// The channel the tool declares for the words it is given: Copilot relays them from the chat. The tool has no input for it.
const CHANNEL = "chat_relayed";

// The checkout that holds this extension: its compiled sources sit in `out/src/` of the extension's folder.
const ROOT = checkoutRoot(path.resolve(__dirname, "..", ".."));

const READ = "hypotrail_read_study";
const DECIDE = "hypotrail_decide";
const NOTHING_STARTED = "Nothing was started.";
const READ_AGAIN = `Read the Study again with ${READ} before any other write.`;

const json = (value: unknown): string => JSON.stringify(value) ?? "null";

function answer(text: string): vscode.LanguageModelToolResult {
  return new vscode.LanguageModelToolResult([new vscode.LanguageModelTextPart(text)]);
}

// The refusal of a call that names no Study when the walk finds none.
function noStudy(tool: string): string {
  return `${contract.no_study_message} ${NOTHING_STARTED} Ask the user to open the folder that holds the Study in this workspace, then call ${tool} again.`;
}

// The Study a call of `tool` takes, or the text of its refusal. A given folder is compared, once resolved, with the
// folders the walk finds; a folder that is not absolute is never one of them. Its branches for an absent `study` serve
// only the read, because the write refuses an absent `study` before it calls this. The read keeps the narrower meaning
// of an absent `study` on purpose: there a `study` given as "" or null is a folder given, and is refused as not found.
async function studyOf(given: unknown, tool: string): Promise<{ study: string } | { refusal: string }> {
  const found = await findStudies(workspaceFolders());
  if (given !== undefined) {
    const folder = typeof given === "string" && path.isAbsolute(given) ? path.resolve(given) : undefined;
    if (folder !== undefined && found.includes(folder)) return { study: folder };
    return { refusal: `The folder ${json(given)} is not one of the Hypotrail Studies found in this workspace: study must be the absolute path of one of them. ${NOTHING_STARTED} Call ${tool} again with study set to one of the Studies found: ${json(found)}.` };
  }
  if (found.length === 1) return { study: found[0] };
  if (found.length === 0) return { refusal: noStudy(tool) };
  return { refusal: `This workspace holds several Hypotrail Studies. ${NOTHING_STARTED} Call ${tool} again with study set to the absolute path of one of the Studies found: ${json(found)}.` };
}

// The write's refusal of a call with no `study`, whatever else its input lacks. It covers any `study` that is not a
// non-empty string.
async function noStudyGiven(): Promise<string> {
  const found = await findStudies(workspaceFolders());
  if (found.length === 0) return noStudy(DECIDE);
  return `${DECIDE} needs study, the absolute path of the folder of the Study to write to. ${NOTHING_STARTED} Call ${DECIDE} again with study set to one of the Studies found: ${json(found)}.`;
}

// The request id is made by the extension, so a refusal never names it.
function notSent(tool: string, missing: string[]): string {
  const given = missing.filter((field) => field !== "request_id");
  return `Nothing was sent to the CLI: these inputs are missing or not valid: ${given.join(", ")}. Call ${tool} again with them corrected.`;
}

function writeAnswer(study: string, outcome: Outcome): string {
  switch (outcome.outcome) {
    case "success":
      return `The Decision was recorded in the Study ${json(study)}. The CLI printed:\n${json(outcome.object)}`;
    case "refusal":
      return `The CLI refused the Decision, with exit code ${outcome.exit_code}. This tool does not send it again. ${READ_AGAIN} Its error, as printed:\n${json(outcome.error)}`;
    case "no_answer":
      return `The CLI gave no usable answer to the Decision (${outcome.cause}): ${contract.write_no_answer_words}. The Decision may have been recorded, and this tool does not send it again. ${READ_AGAIN} It shows whether the Study holds the Decision. What the bridge holds of the call:\n${json(outcome)}`;
    case "client_refusal":
      return notSent(DECIDE, outcome.missing);
  }
}

// A source that is empty or holds only white space is no source: it shows as none and is not passed.
function sourceOf(input: DecideInput): unknown {
  return typeof input.source === "string" && input.source.trim() === "" ? undefined : input.source;
}

// A Decision whose author is proxy names the rule it was chosen by; the CLI itself does not require a source. It holds no
// words either: the words are the user's, on a Decision whose author is human.
function proxyRefusal(input: DecideInput): string | undefined {
  if (input.author !== "proxy") return undefined;
  if (personOnlyQuestion(input)) return PERSON_ONLY_PROXY;
  if (sourceOf(input) === undefined) {
    return `Nothing was sent to the CLI: a Decision whose author is proxy needs a source, which names the rule it was chosen by. Call ${DECIDE} again with source set to that rule.`;
  }
  if (input.words === undefined) return undefined;
  return `Nothing was sent to the CLI: words are the user's own messages, recorded on a Decision whose author is human; a Decision whose author is proxy holds none. Call ${DECIDE} again without words, and put your own wording in source.`;
}

// What the write refuses before any start, in its confirmation and in its invocation alike, in this order: an absent
// `study`, which is any `study` that is not a non-empty string, the bridge's own checks of the inputs Copilot gives, a
// proxy Decision with no source, and a `study` that the walk does not find. Otherwise the Study it would write to.
async function checked(input: DecideInput): Promise<{ study: string } | { refusal: string }> {
  if (typeof input.study !== "string" || input.study === "") return { refusal: await noStudyGiven() };
  const missing = missingInputs({ ...input, source: sourceOf(input), channel: undefined }).filter((field) => field !== "request_id");
  if (missing.length > 0) return { refusal: notSent(DECIDE, missing) };
  const refusal = proxyRefusal(input);
  return refusal === undefined ? studyOf(input.study, DECIDE) : { refusal };
}

// Who the record names as the one who made the choice, by its author.
const DECIDER: Record<string, string> = {
  human: "the record names you, the user, as the one who made this choice",
  proxy: "the record names Copilot as the one who made this choice, by applying a stated rule",
};

// The lines of the words, when they are given: each text as a JSON string on its own line, in order, the label when given,
// and what the record says of them.
function wordsLines(input: DecideInput): string[] {
  if (input.words === undefined) return [];
  return [
    "Words, each as Copilot relays it:",
    ...(input.words as string[]).map(json),
    ...(input.by === undefined ? [] : [`By: ${json(input.by)}`]),
    "These words are recorded as relayed by Copilot (channel chat_relayed); they are not checked against the chat.",
  ];
}

// The confirmation's text: what will be recorded and where, each text as a JSON string so that a quote or a line
// break stays on its line, then what each button does. The Write sequence read is not shown.
function confirmation(study: string, input: DecideInput): string {
  const cited = (input.cited_ids as string[]).map(json).join(", ");
  const source = sourceOf(input);
  const decider = typeof input.author === "string" && Object.hasOwn(DECIDER, input.author) ? ` (${DECIDER[input.author]})` : "";
  return [
    `Study folder: ${json(study)}`,
    `Question: ${json(input.question)}`,
    `Option: ${json(input.option)}`,
    `Author: ${json(input.author)}${decider}`,
    `Source: ${source === undefined ? "none" : json(source)}`,
    `Cited ids: ${cited}`,
    ...wordsLines(input),
    "",
    "Continue: the Decision is recorded in the Study, and it is not withdrawn. It can still be refused if the Study was written to since Copilot read it.",
    "Cancel: nothing is recorded.",
  ].join("\n");
}

// The final test is opened by the person in the extension's own modal, which VS Code's "Always Allow" for the tool does not
// skip (Parity v1 T18, OD-2). The CLI then checks the Write sequence read under the Study's writer lock, so a Study written to
// while the dialog was open refuses the opening.
const FINAL_TEST_QUESTION = "journey:final_test";
const OPEN_FINAL_TEST = "Open the final test";
const FINAL_TEST_MODAL = "Open the final test once, for the Configuration this Decision cites?";

function finalTestDetail(study: string, input: DecideInput): string {
  return [
    `Study folder: ${json(study)}`,
    `Option: ${json(input.option)}`,
    `Cited ids: ${(input.cited_ids as string[]).map(json).join(", ")}`,
    "",
    "The chosen Configuration and the reference are then measured once on the final-test rows. Their figures are the result, even a disappointing one, and anything changed later is labelled \"after the final test\".",
  ].join("\n");
}

async function finalTestConfirmed(study: string, input: DecideInput): Promise<boolean> {
  if (input.question_id !== FINAL_TEST_QUESTION) return true;
  const choice = await vscode.window.showWarningMessage(FINAL_TEST_MODAL, { modal: true, detail: finalTestDetail(study, input) }, OPEN_FINAL_TEST);
  return choice === OPEN_FINAL_TEST;
}

// A Decision at Model choice or Conclusion is the person's (chadlis/hypotrail#625, #269): a proxy Decision there is refused, and a
// human one is recorded in the extension's own modal, as `hypotrail_answer` asks it. The final test keeps its own modal above.
const PERSON_ONLY_PROXY = "Refused (PERSON_ONLY_STEP): model choice and conclusion stay the person's, never a proxy Decision. Nothing was sent to the CLI.";

function personOnlyQuestion(input: DecideInput): boolean {
  return input.question_id !== FINAL_TEST_QUESTION && PERSON_ONLY_STEPS.some((step) => input.question_id === `journey:${step}`);
}

// The step's place and name come from the journey's path, as the answer tool's modal shows them.
async function personOnlyRefusal(study: string, input: DecideInput): Promise<string | undefined> {
  if (input.author !== "human" || !personOnlyQuestion(input)) return undefined;
  const read = await readJourney(ROOT, study, "path");
  const steps = read.outcome === "success" ? read.object.steps as { total?: unknown; list?: unknown } | undefined : undefined;
  const step = (input.question_id as string).slice("journey:".length);
  const row = Array.isArray(steps?.list) ? steps.list.find((each) => each?.step === step) : undefined;
  if (typeof row?.n !== "number" || typeof row.name !== "string" || typeof steps?.total !== "number") {
    return `Nothing was sent to the CLI: the journey's path could not be read for the extension's dialog. ${READ_AGAIN}`;
  }
  // What the record holds, in the confirmation's own lines, then the level the core gives it: words go as `chat_relayed`.
  const source = sourceOf(input);
  const level = { pr: PR_LEVEL, relayed: levelLine(true), undeclared: UNDECLARED_LEVEL }[decisionLevel(source as string | undefined, input.words !== undefined)];
  const lines = [
    `Question: ${json(input.question)}`, `Option: ${json(input.option)}`, ...(source === undefined ? [] : [`Source: ${json(source)}`]),
    ...wordsLines(input), level,
  ];
  if (await recordedInModal(`Step ${row.n}/${steps.total} · ${row.name}`, lines)) return undefined;
  return `Refused (${decisionUnconfirmed.code}): ${decisionUnconfirmed.message}`;
}

export const decideTool: vscode.LanguageModelTool<DecideInput> = {
  // Runs the checks and the walk and nothing else: it starts no process and writes nothing. A refusal is thrown, so
  // that no confirmation is asked for a Decision that would not be sent.
  async prepareInvocation(options) {
    const resolved = await checked(options.input);
    if ("refusal" in resolved) throw new Error(resolved.refusal);
    return { confirmationMessages: { title: "Record this Decision in the Hypotrail Study?", message: confirmation(resolved.study, options.input) } };
  },
  // Runs the checks and the walk again, whether or not a confirmation came first: a `study` the walk no longer finds
  // starts nothing.
  async invoke(options) {
    const input = options.input;
    const resolved = await checked(input);
    if ("refusal" in resolved) return answer(resolved.refusal);
    if (!(await finalTestConfirmed(resolved.study, input))) {
      return answer(`Nothing was sent to the CLI: the user did not open the final test in the extension's dialog. Ask the user whether to open it, then call ${DECIDE} again.`);
    }
    const personOnly = await personOnlyRefusal(resolved.study, input);
    if (personOnly !== undefined) return answer(personOnly);
    const source = sourceOf(input);
    const outcome = await recordDecision(ROOT, resolved.study, {
      question: input.question as string,
      option: input.option as string,
      author: input.author as string,
      source: source as string | undefined,
      question_id: input.question_id as string | undefined,
      option_id: input.option_id as string | undefined,
      words: input.words as string[] | undefined,
      channel: input.words === undefined ? undefined : CHANNEL,
      by: input.by as string | undefined,
      cited_ids: input.cited_ids as string[],
      request_id: newRequestId(),
      read_sequence: input.read_sequence as number,
    });
    return answer(writeAnswer(resolved.study, outcome));
  },
};

const READ_LIMIT = 8_000;
const ASK_FOR_ONE = "Ask for one part, one step or one station.";
const READ_PARTS = ["pause", "cards", "path", "glossary", "status", "lesson", "fold", "resume", "audit"] as const;
const FOLDS = ["data_card", "quality_first", "quality_second", "step_card"] as const;

// The text of an engine fold's segments, in order.
function text(segments: unknown): string {
  return Array.isArray(segments) ? segments.map((segment) => typeof segment?.text === "string" ? segment.text : "").join("") : "";
}

function isFold(value: unknown): value is (typeof FOLDS)[number] {
  return FOLDS.some((fold) => fold === value);
}

function isReadPart(value: unknown): value is (typeof READ_PARTS)[number] {
  return READ_PARTS.some((part) => part === value);
}

function readText(text: string): vscode.LanguageModelToolResult {
  return answer(Buffer.byteLength(text) <= READ_LIMIT ? text : ASK_FOR_ONE);
}

function renderRead(line: string, object: Record<string, unknown>): string {
  const contents = JSON.stringify(object, (key, value: unknown) => key === "key_paths" || key === "chart_data" ? undefined : value);
  return `${line}\n${contents}`;
}

function readResult(line: string, object: Record<string, unknown>): vscode.LanguageModelToolResult {
  const text = renderRead(line, object);
  return Buffer.byteLength(text) <= READ_LIMIT ? answer(text) : readText(`${json(Object.keys(object))}\n${ASK_FOR_ONE}`);
}

function resumeResult(write_sequence: number, recap: string, changes: unknown[]): vscode.LanguageModelToolResult {
  const line = "Study recap and Since your last visit.";
  const base = { write_sequence, recap };
  const full = renderRead(line, { ...base, since: changes });
  if (Buffer.byteLength(full) <= READ_LIMIT) return answer(full);

  const since: { write_sequence: number; kind: string; engine_text: string }[] = [];
  let page: string | undefined;
  for (const change of changes) {
    const item = change as Record<string, unknown> | null;
    if (!isWriteSequence(item?.write_sequence) || typeof item.kind !== "string" || typeof item.engine_text !== "string") {
      return readResult(line, { ...base, since, changes_unavailable: true });
    }
    const entry = { write_sequence: item.write_sequence, kind: item.kind, engine_text: item.engine_text };
    const next = renderRead(line, { ...base, since: [...since, entry], next_since: entry.write_sequence });
    if (Buffer.byteLength(next) > READ_LIMIT) {
      return page === undefined ? readResult(line, { ...base, since, changes_unavailable: true }) : answer(page);
    }
    since.push(entry);
    page = next;
  }
  return readResult(line, { ...base, since });
}

// The audit's lines from the first, as many as the read's byte bound holds; `next_since` names where the next page starts.
function auditResult(write_sequence: number, automation_mode: unknown, lines: unknown[], axes: Record<string, unknown> = {}): vscode.LanguageModelToolResult {
  const line = "Study audit: one line per write, in write order. Each Decision's provenance (its authority, guidance, rationale and agent) is declared, not authenticated. Relay these lines; add no figure of your own.";
  const full = renderRead(line, { write_sequence, automation_mode, ...axes, audit: lines });
  if (Buffer.byteLength(full) <= READ_LIMIT) return answer(full);
  const page: unknown[] = [];
  let last: string | undefined;
  for (const item of lines) {
    const row = item as Record<string, unknown> | null;
    const end = row?.end_sequence ?? row?.write_sequence;
    if (!isWriteSequence(end)) break;
    const next = renderRead(line, { write_sequence, automation_mode, ...axes, audit: [...page, item], next_since: end });
    if (Buffer.byteLength(next) > READ_LIMIT) break;
    page.push(item);
    last = next;
  }
  return last === undefined ? readText(`${json(["write_sequence", "automation_mode", "audit"])}\n${ASK_FOR_ONE}`) : answer(last);
}

function readRefusal(outcome: Exclude<Outcome, { outcome: "success" }>): vscode.LanguageModelToolResult {
  if (outcome.outcome === "refusal") {
    const error = outcome.error;
    const object = error !== null && typeof error === "object" && !Array.isArray(error) ? error as Record<string, unknown> : {};
    return readResult(`The CLI refused the read with exit code ${outcome.exit_code}. Correct what its error names, then call ${READ} again.`, object);
  }
  if (outcome.outcome === "no_answer") {
    return readText(`The CLI gave no usable answer to the read (${outcome.cause}). Call ${READ} again.`);
  }
  return readText(notSent(READ, outcome.missing));
}

function nonempty(value: unknown): value is string {
  return typeof value === "string" && value.trim() !== "";
}

// The summary line: the Write sequence and the count of items to handle, the journey's `todo` or, for a Track that serves no journey,
// the status read's `next_step.to_handle`.
function summaryOf(read: Record<string, unknown>): string {
  const sequence = typeof read.write_sequence === "number" ? read.write_sequence : "unavailable";
  const next = read.next_step !== null && typeof read.next_step === "object" ? (read.next_step as Record<string, unknown>).to_handle : undefined;
  const items = Array.isArray(read.todo) ? read.todo : next;
  const count = Array.isArray(items) ? items.length : 0;
  return `Write sequence ${sequence}. ${count} to handle.`;
}

export function interruptedRuns(todo: unknown) {
  if (!Array.isArray(todo)) return [];
  const execution = todo.find((item) => item?.kind === "execution");
  if (!Array.isArray(execution?.runs)) return [];
  return (execution.runs as unknown[]).flatMap((run) => {
    if (run === null || typeof run !== "object") return [];
    const { execution_id, activity, state, recoverable, text } = run as Record<string, unknown>;
    if (typeof execution_id !== "string" || typeof activity !== "string" || typeof text !== "string"
        || typeof recoverable !== "boolean" || (state !== "suspected" && state !== "interrupted")) return [];
    return [{ execution_id, activity, state, recoverable, text }];
  });
}

function pauseResult(read: Record<string, unknown>): vscode.LanguageModelToolResult {
  const { write_sequence, steps, pause, revisable_criterion } = read;
  const line = summaryOf(read);
  const body = { write_sequence, steps, pause, revisable_criterion };
  const runs = interruptedRuns(read.todo);
  if (!runs.length) return readResult(line, body);
  const full = renderRead(line, { ...body, todo: [{ kind: "execution", runs }] });
  if (Buffer.byteLength(full) <= READ_LIMIT) return answer(full);

  const compact = runs.map(({ execution_id, activity, state, recoverable }) => ({ execution_id, activity, state, recoverable }));
  const marker = { kind: "execution", details_truncated: true, total_runs: runs.length };
  for (const fields of [
    { ...body, todo: [{ ...marker, runs: compact }] },
    { ...body, todo: [{ ...marker, runs: compact.slice(0, 1) }] },
    { write_sequence, revisable_criterion, todo: [{ ...marker, runs: compact.slice(0, 1) }] },
  ]) {
    const text = renderRead(line, fields);
    if (Buffer.byteLength(text) <= READ_LIMIT) return answer(text);
  }
  return readResult(line, { write_sequence, revisable_criterion, todo: [marker] });
}

function statusPart(read: Record<string, unknown>, fields: string[] | undefined): vscode.LanguageModelToolResult {
  if (fields === undefined) {
    const sizes = Object.fromEntries(Object.entries(read).map(([key, value]) => [key, Buffer.byteLength(json(value))]));
    return readResult("Available status keys and their sizes in bytes.", sizes);
  }
  const selected = Object.fromEntries(fields.filter((key) => Object.hasOwn(read, key)).map((key) => [key, read[key]]));
  return readResult("Study status fields.", selected);
}

function lessonPart(outcome: Outcome, station: string | undefined): vscode.LanguageModelToolResult {
  if (outcome.outcome !== "success") return readRefusal(outcome);
  if (station === undefined) {
    const stations = Array.isArray(outcome.object.stations) ? outcome.object.stations : [];
    return readResult("Available stations.", { stations: stations.map(({ id, title }) => ({ id, title })) });
  }
  const lessons = Array.isArray(outcome.object.lessons) ? outcome.object.lessons : [];
  return readResult("Lessons for the station.", { lessons: lessons.filter((lesson) => lesson.station === station) });
}

// The cards as the chat reads them: each question leaves out the records of its other charts, the citations its
// reading's segments already carry, and its source, which names a key of the old engine and is no place to look
// (spec 4.4 a); so one step's card stays within the read's byte bound (D-634). `readResult` drops every `chart_data`.
function chatCards(cards: unknown): unknown {
  if (cards === null || typeof cards !== "object" || !Array.isArray((cards as { steps?: unknown }).steps)) return cards;
  const steps = (cards as { steps: unknown[] }).steps.map((step) => {
    if (step === null || typeof step !== "object" || !Array.isArray((step as { questions?: unknown }).questions)) return step;
    const questions = (step as { questions: unknown[] }).questions.map((question) => {
      if (question === null || typeof question !== "object") return question;
      const { other_charts: _charts, cites: _cites, source: _source, ...kept } = question as Record<string, unknown>;
      return kept;
    });
    return { ...(step as Record<string, unknown>), questions };
  });
  return { ...(cards as Record<string, unknown>), steps };
}

function isWriteSequence(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

export const packReadTool: vscode.LanguageModelTool<ReadInput> = {
  async invoke(options) {
    const { study, track, step, value, station, fields, fold, at_sequence, since, delegation } = options.input;
    const requested = options.input.part;
    const part = requested === undefined ? (track === undefined ? "pause" : "lesson") : requested;
    if (!isReadPart(part)) return readText("Choose pause, cards, path, glossary, status, lesson, fold, resume or audit.");
    if (part === "audit" && since !== undefined && !isWriteSequence(since)) {
      return readText("For an audit page, give as since the next_since of the previous page.");
    }
    if (part !== "audit" && (part === "resume" ? !isWriteSequence(since) || !nonempty(study) : since !== undefined)) {
      return readText("For a resumed read, give part resume, the Study and its last Write sequence from this conversation as since.");
    }
    if (delegation !== undefined && (typeof delegation !== "boolean" || part !== "pause")) {
      return readText("Use delegation only when reading a Journey pause.");
    }
    if ((part === "fold") !== (fold !== undefined) || (part === "fold") !== (at_sequence !== undefined)
        || (fold !== undefined && !isFold(fold)) || (at_sequence !== undefined && !(Number.isSafeInteger(at_sequence) && (at_sequence as number) >= 0))) {
      return readText("For a fold read, give part fold, the fold (data_card, quality_first, quality_second or step_card) and the fold's write_sequence as at_sequence.");
    }
    if (step !== undefined && (!nonempty(step) || (part !== "pause" && part !== "cards"))) {
      return readText("Give a step for a pause or cards read.");
    }
    if (value !== undefined && (!nonempty(value) || part !== "pause")) return readText("Give a choice value for a pause read.");
    if (station !== undefined && (!nonempty(station) || part !== "lesson")) return readText("Give a station for a lesson read.");
    if (fields !== undefined && (part !== "status" || !Array.isArray(fields) || !fields.every(nonempty))) {
      return readText("Give a list of top-level field names for a status read.");
    }
    if (track !== undefined) {
      if (study !== undefined || part !== "lesson" || !isLessonTrack(track)) {
        return readText("To read lessons without a Study, give track as temporal_regression or tool_using_agent and omit study.");
      }
      return lessonPart(await readTrackLesson(ROOT, track), station);
    }

    const resolved = await studyOf(study, READ);
    if ("refusal" in resolved) return readText(resolved.refusal);
    if (part === "lesson") return lessonPart(await readLesson(ROOT, resolved.study), station);
    if (part === "fold") {
      const outcome = await readJourneyFold(ROOT, resolved.study, fold as (typeof FOLDS)[number], at_sequence as number);
      if (outcome.outcome !== "success") return readRefusal(outcome);
      const { write_sequence, title, segments } = outcome.object;
      if (fold === "step_card") {
        // The card's figures cite their records segment by segment: as text it stays within the read's byte bound.
        return readResult("Study fold: show it under its title, word for word.", { write_sequence, title, text: text(segments) });
      }
      return readResult("Study fold: show it folded under its title, word for word.", { write_sequence, title, segments });
    }
    if (part === "status") {
      const outcome = await readStudy(ROOT, resolved.study);
      return outcome.outcome === "success" ? statusPart(outcome.object, fields) : readRefusal(outcome);
    }
    if (part === "resume") {
      const read = await readJourney(ROOT, resolved.study, "path", undefined, undefined, since as number);
      if (read.outcome !== "success") return readRefusal(read);
      const steps = read.object.steps as { recap?: unknown } | undefined;
      const { write_sequence, since: changes } = read.object;
      if (!isWriteSequence(write_sequence) || !isWriteSequence(since) || write_sequence < since
          || typeof steps?.recap !== "string" || !Array.isArray(changes)) {
        return readText("The Study did not return a usable recap and changes. Read it again before continuing.");
      }
      return resumeResult(write_sequence, steps.recap, changes);
    }
    if (part === "audit") {
      const read = await readJourney(ROOT, resolved.study, "audit", undefined, undefined, since as number | undefined);
      if (read.outcome !== "success") return readRefusal(read);
      const { write_sequence, automation_mode, decision_authority, guidance_depth, audit } = read.object;
      if (!isWriteSequence(write_sequence) || !Array.isArray(audit) || (automation_mode !== null && typeof automation_mode !== "string")) {
        return readText("The Study did not return a usable audit. Read it again.");
      }
      // The decision authority and the guidance depth in force, as the engine read them: the chat offers them in its first message.
      return auditResult(write_sequence, automation_mode, audit, { decision_authority, guidance_depth });
    }
    const currentStep = step ?? (part === "pause" || part === "cards" ? "current" : undefined);
    const outcome = await readJourney(ROOT, resolved.study, part, currentStep, value, undefined, delegation === true);
    if (outcome.outcome !== "success") {
      if (part === "pause" && step === undefined && value === undefined && outcome.outcome === "refusal"
          && (outcome.error as { code?: unknown } | null)?.code === "UNSUPPORTED_CAPABILITY") {
        const status = await readStudy(ROOT, resolved.study);
        if (status.outcome !== "success") return readRefusal(status);
        return readText(`This Study's Track serves no journey.\n${summaryOf(status.object)}`);
      }
      return readRefusal(outcome);
    }

    const { write_sequence, steps, cards, glossary, ledger, criterion_revision } = outcome.object;
    switch (part) {
      case "pause":
        if (value !== undefined && isWriteSequence(write_sequence)) keepPick(resolved.study, write_sequence, value as string);
        return pauseResult(outcome.object);
      case "cards": return readResult("Study cards.", { write_sequence, cards: chatCards(cards) });
      case "path": return readResult("Study path.", { write_sequence, steps, ledger, criterion_revision });
      case "glossary": return readResult("Study glossary.", { write_sequence, glossary });
    }
  },
};

// --- The run tool ---------------------------------------------------------------------------------------------------------------

const RUN = "hypotrail_run";
const RANKING_HELD_OUT_REFUSED = "RANKING_HELD_OUT_REFUSED";
const PROTECTED_RANKING_REASON = "the held-out ranking Partition is reserved for the evaluator CLI.";

type RunInput = { study?: unknown; command?: unknown; arguments?: unknown; read_sequence?: unknown };

// The commands of the contract, each with the options the chat gives it and whether the Write sequence read is passed.
export const RUN_COMMANDS = [
  { command: "run", track: "ml", options: ["--config", "--partition", "--request-id", "--retry-of"], read_sequence: true },
  { command: "run", track: "agent", options: ["--mode", "--config", "--request-id", "--retry-of"], read_sequence: true },
  { command: "assess", track: null, options: ["--observations", "--scorer", "--references"], read_sequence: true },
  { command: "compare", track: null, options: ["--control", "--candidate", "--factor"], read_sequence: true },
  { command: "profile", track: null, options: [], read_sequence: false },
  { command: "report", track: null, options: ["--out", "--lesson", "--handoff", "--notebook", "--workbench"], read_sequence: true },
  { command: "explore", track: null, options: ["--analysis", "--column", "--request-id"], read_sequence: true },
  { command: "recover", track: null, options: ["--attempt", "--words"], read_sequence: true },
];

// The refusal codes of each rule, in the order the rules are checked.
export const RUN_REFUSALS = [
  ["STUDY_NOT_FOUND"],
  ["COMMAND_NOT_ALLOWED"],
  ["IMPORT_REFUSED"],
  ["ARGUMENTS_NOT_VALID"],
  ["LIVE_MODE_REFUSED"],
  ["PUBLIC_CHECK_REFUSED"],
  ["ARGUMENTS_NOT_VALID"],
  ["ARGUMENTS_NOT_VALID", "OPTION_NOT_ALLOWED"],
  ["OPTION_REPEATED"],
  [RANKING_HELD_OUT_REFUSED],
  ["ARGUMENTS_NOT_VALID"],
  ["READ_SEQUENCE_MISSING"],
  [RANKING_HELD_OUT_REFUSED, "STATUS_UNREADABLE"],
  ["PUBLIC_CHECK_REFUSED"],
  ["STATUS_UNREADABLE"],
  ["STUDY_CHANGED"],
  ["ATTEMPT_NOT_RECOVERABLE"],
  ["CANCELLED"],
];

const COMMANDS = ["run", "import", "assess", "compare", "profile", "report", "explore", "recover"];
// The options that only the Mode llm_live of `run agent` takes, and the one Mode the tool passes.
const LIVE_ONLY = ["--partition", "--repeats", "--model", "--cases", "--episode-cost-limit-usd", "--price-list"];
const FIXTURE = "scripted_fixture";
// The commands whose touched Attempts are read from `status --json` before they start.
const READ_FIRST = ["assess", "compare", "report"];

type Refusal = { code: string; reason: string };
type Recovery = { attempt: string; words: string[]; sequence: number };
type Built = { args: string[] } | { recovery: Recovery } | { refusal: Refusal };

// An argument with its case, white space, "-" and "_" taken away, as the two scans read it.
const bare = (text: string): string => text.toLowerCase().replace(/[\s_-]/g, "");
const nameOf = (argument: string): string => (argument.includes("=") ? argument.slice(0, argument.indexOf("=")) : argument);
const refused = (code: string, reason: string): { refusal: Refusal } => ({ refusal: { code, reason } });

// The options as given, each with its value: read in their order, the first that fails gives its code, and a repeat is refused after.
function parsed(list: string[], allowed: string[]): { options: [string, string | null][] } | { refusal: Refusal } {
  const options: [string, string | null][] = [];
  for (let index = 0; index < list.length; index += 1) {
    const argument = list[index];
    if (!argument.startsWith("-")) return refused("ARGUMENTS_NOT_VALID", `${json(argument)} stands where no value is taken.`);
    const name = nameOf(argument);
    if (!allowed.includes(name)) return refused("OPTION_NOT_ALLOWED", `${json(name)} is not an option this command takes from the chat: ${json(allowed)}.`);
    if (name === "--lesson" || name === "--handoff" || name === "--notebook" || name === "--workbench") {
      if (argument !== name) return refused("ARGUMENTS_NOT_VALID", `${json(name)} takes no value.`);
      options.push([name, null]);
      continue;
    }
    const value = argument.includes("=") ? argument.slice(name.length + 1) : list[(index += 1)];
    if (value === undefined || (!argument.includes("=") && value.startsWith("--"))) return refused("ARGUMENTS_NOT_VALID", `${json(name)} has no value.`);
    options.push([name, value]);
  }
  const repeated = options.find(([name], index) => options.findIndex(([other]) => other === name) !== index);
  if (repeated) return refused("OPTION_REPEATED", `${json(repeated[0])} is given more than once.`);
  return { options };
}

// The values given to --mode, in either form, whatever else the arguments hold.
const modes = (list: string[]): string[] =>
  list.flatMap((argument, index) => (argument === "--mode" ? [list[index + 1] ?? ""] : argument.startsWith("--mode=") ? [argument.slice("--mode=".length)] : []));

function buildRecovery(list: string[], sequence: unknown, names: string[]): Built {
  const parsedOptions = parsed(list, names);
  if ("refusal" in parsedOptions) return parsedOptions;
  const options = new Map(parsedOptions.options);
  const attempt = options.get("--attempt");
  if (!options.has("--words")) return refused("COMMAND_NOT_ALLOWED", "Recovery through the guide requires the person's exact messages.");
  const identifier = bare(attempt ?? "");
  if (identifier.includes("llmlive")) return refused("LIVE_MODE_REFUSED", "The guide never recovers a paid live Attempt.");
  if (identifier.includes("publiccheck")) return refused("PUBLIC_CHECK_REFUSED", "The guide never recovers an Attempt on the held-out pass.");
  let words: unknown;
  try { words = JSON.parse(options.get("--words") ?? "null"); } catch { words = null; }
  if (!attempt?.trim() || !Array.isArray(words) || !words.length
      || !words.every((word) => typeof word === "string" && word.trim())
      || words.reduce((count, word) => count + [...word].length, 0) > contract.words_limit_characters) {
    return refused("ARGUMENTS_NOT_VALID", "Give --attempt and the person's exact messages as a JSON list in --words.");
  }
  if (!isWriteSequence(sequence)) return refused("READ_SEQUENCE_MISSING", "Give the Write sequence of the current Study read.");
  return { recovery: { attempt, words, sequence } };
}

// The checks of the contract that need no read, in its order, and the arguments the command would be started with.
function built(study: string, input: RunInput): Built {
  const command = input.command;
  if (typeof command !== "string" || !COMMANDS.includes(command)) {
    return refused("COMMAND_NOT_ALLOWED", `${json(command)} is not a command of this tool: ${json(COMMANDS)}. decide and deviation record acts, which the chat only prepares and relays.`);
  }
  if (command === "import") return refused("IMPORT_REFUSED", "an Import is run by a person through the CLI: no read gives the Partition of its population before it is recorded.");
  const list = input.arguments;
  if (!Array.isArray(list) || !list.every((argument) => typeof argument === "string")) return refused("ARGUMENTS_NOT_VALID", "arguments must be a list of strings.");
  const agent = command === "run" && list[0] === "agent";
  const row = RUN_COMMANDS.find((each) => each.command === command && (each.track === null || each.track === list[0]));
  const names = (row?.options ?? []) as string[];
  if (command === "recover") return buildRecovery(list, input.read_sequence, names);
  for (const argument of list as string[]) {
    const name = nameOf(argument.trim()).toLowerCase();
    const live = agent && argument.startsWith("-") && !names.includes(nameOf(argument)) && LIVE_ONLY.some((option) => option.startsWith(name));
    if (bare(argument).includes("llmlive") || live) return refused("LIVE_MODE_REFUSED", `${json(argument)} asks for a paid live run (llm_live), which this tool never starts.`);
  }
  if (agent && modes(list as string[]).some((mode) => mode !== FIXTURE)) return refused("LIVE_MODE_REFUSED", `the only Mode this tool starts is ${FIXTURE}.`);
  if (list.some((argument) => bare(argument).includes("publiccheck"))) return refused("PUBLIC_CHECK_REFUSED", "a public_check read is the held-out pass, where the chat has no place.");
  if (row === undefined) return refused("ARGUMENTS_NOT_VALID", `run takes the Track ml or agent first, not ${json(list[0])}.`);
  const options = parsed(row.track === null ? list : list.slice(1), names);
  if ("refusal" in options) return options;
  if (options.options.some(([name, value]) => name === "--partition" && value !== null && bare(value) === "heldout")) {
    return refused(RANKING_HELD_OUT_REFUSED, PROTECTED_RANKING_REASON);
  }
  const sequence = input.read_sequence;
  const valid = typeof sequence === "number" && Number.isInteger(sequence) && sequence >= 0;
  if (row.read_sequence && !valid) return refused("READ_SEQUENCE_MISSING", "read_sequence, the write_sequence of the Study as last read, must be an integer of 0 or more.");
  return {
    args: [
      command,
      ...(row.track === null ? [] : [row.track]),
      `--study=${study}`,
      ...options.options.map(([name, value]) => value === null ? name : `${name}=${value}`),
      ...(row.read_sequence ? [`--read-sequence=${sequence}`] : []),
      "--json",
    ],
  };
}

const id = (value: unknown): string => (typeof value === "string" ? value.trim().toLowerCase() : "");
const valueOf = (args: string[], name: string): string => id(args.find((argument) => argument.startsWith(`${name}=`))?.slice(name.length + 1));

// The Attempts on public_check that the built command would touch, as the Study's read gives them.
function publicTouched(args: string[], read: Record<string, unknown>): string[] {
  const attempts = (Array.isArray(read.attempts) ? read.attempts : []) as Record<string, unknown>[];
  const assessments = (Array.isArray(read.assessments) ? read.assessments : []) as Record<string, unknown>[];
  const sets =
    args[0] === "assess"
      ? [valueOf(args, "--observations")]
      : args[0] === "compare"
        ? assessments.filter((each) => [valueOf(args, "--control"), valueOf(args, "--candidate")].includes(id(each.assessment_id))).map((each) => id(each.observation_set_id))
        : undefined;
  return attempts
    .filter((each) => each.partition === "public_check" && (sets === undefined || sets.includes(id(each.observation_set_id))))
    .map((each) => String(each.attempt_id));
}

// Every check of the contract, in its order: the Study, the input, and for assess, compare and report a read of the Study. Otherwise
// the arguments the command is started with. A `delivery` (the deliver tool's lesson page, notebook or workbench) skips the scan of
// public_check Attempts: the CLI admits them under its lock only for the deliver tool, once the final test's opening is recorded.
export async function runChecked(input: RunInput, delivery = false): Promise<
  { study: string; args: string[] } | { study: string; recovery: Recovery; text: string } | { refusal: Refusal }
> {
  const resolved = typeof input.study === "string" && input.study !== "" ? await studyOf(input.study, RUN) : { refusal: await noStudyGivenTo(RUN) };
  if ("refusal" in resolved) return refused("STUDY_NOT_FOUND", resolved.refusal);
  const result = built(resolved.study, input);
  if ("refusal" in result) return result;
  if ("recovery" in result) {
    const read = await readJourney(ROOT, resolved.study, "pause", "current");
    if (read.outcome !== "success") return refused("STATUS_UNREADABLE", "The Study's current recovery list could not be read.");
    if (read.object.write_sequence !== result.recovery.sequence) {
      return refused("STUDY_CHANGED", "Read the Study again before recovering.");
    }
    const found = interruptedRuns(read.object.todo).find((attempt) => attempt.execution_id === result.recovery.attempt && attempt.recoverable);
    if (!found) return refused("ATTEMPT_NOT_RECOVERABLE", "The current Study does not list this Attempt for recovery.");
    return { study: resolved.study, recovery: result.recovery, text: found.text };
  }
  if (!READ_FIRST.includes(result.args[0])) return { study: resolved.study, args: result.args };
  const read = await readStudy(ROOT, resolved.study);
  if (read.outcome === "refusal" && (read.error as { code?: unknown } | null)?.code === RANKING_HELD_OUT_REFUSED) {
    return refused(RANKING_HELD_OUT_REFUSED, PROTECTED_RANKING_REASON);
  }
  if (read.outcome !== "success") return refused("STATUS_UNREADABLE", `the read of the Study did not succeed (${read.outcome}), so what the command would touch is not known.`);
  const touched = delivery ? [] : publicTouched(result.args, read.object);
  if (touched.length > 0) return refused("PUBLIC_CHECK_REFUSED", `the command would touch Attempts on public_check, the held-out pass, where the chat has no place: ${json(touched)}.`);
  return { study: resolved.study, args: result.args };
}

async function noStudyGivenTo(tool: string): Promise<string> {
  const found = await findStudies(workspaceFolders());
  if (found.length === 0) return noStudy(tool);
  return `${tool} needs study, the absolute path of the folder of the Study. Call ${tool} again with study set to one of the Studies found: ${json(found)}.`;
}

// A refusal of the Study already says that nothing was started.
const refusalText = (refusal: Refusal): string => `Refused (${refusal.code}): ${refusal.reason}${refusal.reason.includes(NOTHING_STARTED) ? "" : ` ${NOTHING_STARTED}`}`;

function runAnswer(args: string[], outcome: Outcome): string {
  const line = json(args);
  switch (outcome.outcome) {
    case "success":
      return `The CLI ran ${line}. It printed:\n${json(outcome.object)}`;
    case "refusal":
      return `The CLI refused ${line}, with exit code ${outcome.exit_code}. This tool does not start it again. ${READ_AGAIN} Its error, as printed:\n${json(outcome.error)}`;
    case "no_answer":
      return `The CLI gave no usable answer to ${line} (${outcome.cause}): ${contract.write_no_answer_words}. The command may have written, and this tool does not start it again. ${READ_AGAIN} What the bridge holds of the call:\n${json(outcome)}`;
    case "client_refusal":
      return notSent(RUN, outcome.missing);
  }
}

export const runTool: vscode.LanguageModelTool<RunInput> = {
  // Runs the checks, with the read of the Study they may need, and starts no command. A refusal is thrown, so that no confirmation is
  // asked for a command that would not start.
  async prepareInvocation(options) {
    const checked = await runChecked(options.input);
    if ("refusal" in checked) throw new Error(refusalText(checked.refusal));
    if ("recovery" in checked) {
      return { confirmationMessages: {
        title: "Record this Attempt as interrupted?",
        message: [checked.text, ...checked.recovery.words].join("\n"),
      } };
    }
    const message = [
      `Study folder: ${json(checked.study)}`,
      "Arguments, each as one string:",
      ...checked.args.map(json),
      "",
      "Continue: the CLI runs this command, which may write records to the Study and advance its Write sequence.",
      "Cancel: nothing is run.",
    ].join("\n");
    return { confirmationMessages: { title: "Run this command on the Hypotrail Study?", message } };
  },
  // Runs the checks again, whether or not a confirmation came first, then starts the command once.
  async invoke(options, token) {
    const checked = await runChecked(options.input);
    if ("refusal" in checked) return answer(refusalText(checked.refusal));
    if ("recovery" in checked) {
      if (token?.isCancellationRequested) return answer(refusalText({ code: "CANCELLED", reason: "The recovery was cancelled." }));
      const { attempt, sequence, words } = checked.recovery;
      const outcome = await recordInterruption(ROOT, checked.study, attempt, sequence, words);
      return answer(runAnswer(["recover", `--attempt=${attempt}`, `--read-sequence=${sequence}`], outcome));
    }
    return answer(runAnswer(checked.args, await runCommand(ROOT, checked.args)));
  },
};

export { studyOf };
