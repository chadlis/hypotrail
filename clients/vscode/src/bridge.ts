// The one module through which the client talks to the CLI. Each call starts at most one process, with `execFile` and
// a list of arguments, and gives back one of four outcomes: what the CLI printed (`success`, `refusal`), or the
// client's own account of a call that got no usable answer (`no_answer`) or that it did not start (`client_refusal`).
// The panel reads through `status`, `figures`, `profile` and `lesson` and writes through `decide` (contract.json, `reads` and `writes`).
// The run tool starts the commands of its own contract, `run-tool.contract.md`.
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import contract from "../contract.json";

export type Cause = "not_started" | "timeout" | "too_large" | "no_json" | "inconsistent";

export type Outcome =
  | { outcome: "success"; object: Record<string, unknown> }
  | { outcome: "refusal"; exit_code: number; error: unknown; object?: Record<string, unknown> }
  | { outcome: "no_answer"; cause: Cause; exit_code: number | null; object?: Record<string, unknown>; note?: string }
  | { outcome: "client_refusal"; missing: string[] };

type ExecError = { code?: unknown; killed?: boolean; signal?: unknown } | null;

// The checkout that holds the extension's folder (`clients/vscode/`): the CLI is run there, as the README's commands are.
export function checkoutRoot(extensionPath: string): string {
  return path.resolve(extensionPath, "..", "..");
}

// "A client reads through `status --json`, which takes no lock and writes nothing, and writes only through the documented CLI commands." (ADR 0004)
// "The panel's own read becomes `status --since <previous read's Write sequence, else 0> --json`, labelled "Since this panel's last read".
// The Copilot tool's arguments are unchanged." (D-136): given `since`, the read passes it as `--since=`; given none, it leaves that argument out.
export function readStudy(root: string, study: string, since?: number): Promise<Outcome> {
  const args = contract.read_arguments
    .filter((argument) => since !== undefined || !argument.includes("{n}"))
    .map((argument) => argument.replace("{path}", study).replace("{n}", String(since)));
  return start(root, args, contract.read_timeout_ms);
}

export type JourneyPart = "pause" | "cards" | "path" | "glossary" | "all" | "data" | "evidence" | "whatif" | "audit";

export function readJourney(root: string, study: string, part: JourneyPart, step?: string, value?: string, since?: number, delegation = false): Promise<Outcome> {
  const args = ["journey", `--study=${study}`, `--part=${part}`];
  if (step !== undefined) args.push(`--step=${step}`);
  if (value !== undefined) args.push(`--value=${value}`);
  if (part === "all") args.push("--opening-history");
  if (since !== undefined) args.push(`--since=${since}`);
  if (delegation) args.push("--delegation");
  args.push("--json");
  return start(root, args, contract.read_timeout_ms);
}

// A fold the pause offers, read at the pause's sequence: the data card of step 1, one part of step 8's Quality fold, or
// the step's card with its figures at a pause that decides on results.
export type JourneyFold = "data_card" | "quality_first" | "quality_second" | "step_card";

export function readJourneyFold(root: string, study: string, fold: JourneyFold, atSequence: number): Promise<Outcome> {
  const part = fold === "data_card" ? ["--part=data-card"] : fold === "step_card" ? ["--part=step-card"]
    : ["--part=preparation-quality", `--quality-part=${fold.slice("quality_".length)}`];
  return start(root, ["journey", `--study=${study}`, ...part, `--at-sequence=${atSequence}`, "--json"], contract.read_timeout_ms);
}

export function readDeliveryFile(root: string, study: string, receipt: string, fileName: string): Promise<Outcome> {
  const values: Record<string, string> = { path: study, receipt, name: fileName };
  const args = contract.delivery_file_arguments.map((arg) => arg.replace(/\{(path|receipt|name)\}/g, (_match, field) => values[field]));
  return start(root, args, contract.read_timeout_ms);
}

// The second read: the figures of the Study's Comparisons, with the read's limits. It takes no lock and writes nothing either.
export function readFigures(root: string, study: string): Promise<Outcome> {
  const args = contract.figures_arguments.map((argument) => argument.replace("{path}", study));
  return start(root, args, contract.read_timeout_ms);
}

// The third read: the data profile of the Study's `train` Items, with the read's limits.
export function readProfile(root: string, study: string): Promise<Outcome> {
  const args = contract.profile_arguments.map((argument) => argument.replace("{path}", study));
  return start(root, args, contract.read_timeout_ms);
}

// The fourth read: the lesson cards the Study's Track serves, with the read's limits. It takes no lock and writes nothing either.
export function readLesson(root: string, study: string): Promise<Outcome> {
  const args = contract.lesson_arguments.map((argument) => argument.replace("{path}", study));
  return start(root, args, contract.read_timeout_ms);
}

const LESSON_TRACKS = ["temporal_regression", "tool_using_agent"] as const;
export type LessonTrack = (typeof LESSON_TRACKS)[number];

export function isLessonTrack(track: unknown): track is LessonTrack {
  return LESSON_TRACKS.some((value) => value === track);
}

export function readTrackLesson(root: string, track: LessonTrack): Promise<Outcome> {
  const args = contract.lesson_track_arguments.map((argument) => argument.replace("{track}", track));
  return start(root, args, contract.read_timeout_ms);
}

export function checkNumbers(root: string, study: string, text: string, userText?: string): Promise<Outcome> {
  const args = ["numbers", "check", `--study=${study}`, "--text=-"];
  if (userText !== undefined) args.push("--user-text-stdin");
  const input = userText === undefined ? text : JSON.stringify({ text, user_text: userText });
  return start(root, [...args, "--json"], contract.read_timeout_ms, { PYTHONIOENCODING: "utf-8" }, input);
}

// One planned command of `journey advance`, told on stderr before it starts (cli.py `_advance_progress`).
export type AdvanceProgress = {
  index: number; total: number; step: string | null; stepN: number | null; stepsTotal: number | null; stepName: string | null; command: string;
};
const PROGRESS_PREFIX = "hypotrail-progress ";

// A progress line, or undefined: stderr still decides nothing, a line that does not read is dropped.
function progressOf(line: string): AdvanceProgress | undefined {
  if (!line.startsWith(PROGRESS_PREFIX)) return undefined;
  let value: unknown;
  try {
    value = JSON.parse(line.slice(PROGRESS_PREFIX.length));
  } catch {
    return undefined;
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) return undefined;
  const v = value as Record<string, unknown>;
  const count = (x: unknown) => (typeof x === "number" && Number.isSafeInteger(x) && x > 0 ? x : null);
  const words = (x: unknown) => (typeof x === "string" && x !== "" ? x : null);
  const index = count(v.index);
  const total = count(v.total);
  if (index === null || total === null || index > total || typeof v.command !== "string") return undefined;
  return { index, total, step: words(v.step), stepN: count(v.step_n), stepsTotal: count(v.steps_total), stepName: words(v.step_name), command: v.command };
}

// What the extension declares of the agent behind each command, in the environment the CLI reads when it records a Decision: the
// client, the extension's version and the digest of its guide file, each left out when it cannot be read. VS Code gives a tool no
// model name, so none is declared, and one the environment holds is not passed on. The CLI records them as declared, never authenticated.
function declaredAgent(root: string): NodeJS.ProcessEnv {
  const folder = path.join(root, "clients", "vscode");
  const readOrNone = (read: () => string): string | undefined => {
    try { return read(); } catch { return undefined; }
  };
  return {
    HYPOTRAIL_AGENT_CLIENT: "vscode",
    HYPOTRAIL_AGENT_VERSION: readOrNone(() => String(JSON.parse(fs.readFileSync(path.join(folder, "package.json"), "utf8")).version)),
    HYPOTRAIL_AGENT_MODEL: undefined,
    HYPOTRAIL_AGENT_GUIDE_SHA256: readOrNone(() => createHash("sha256").update(fs.readFileSync(path.join(folder, "hypotrail-guide.agent.md"))).digest("hex")),
  };
}

function start(root: string, args: string[], timeout: number, env?: NodeJS.ProcessEnv, input?: string, keepRefusal = false,
  onProgress?: (progress: AdvanceProgress) => void): Promise<Outcome> {
  const childEnv = { ...process.env, ...declaredAgent(root), ...env };
  delete childEnv.GITHUB_ACTIONS;
  delete childEnv.GITHUB_WORKFLOW_REF;
  return new Promise((resolve) => {
    const child = execFile(contract.program, [...contract.first_arguments, ...args], { cwd: root, timeout, maxBuffer: contract.max_buffer_bytes, env: childEnv }, (error, stdout) => {
      resolve(outcomeOf(error as ExecError, String(stdout), keepRefusal));
    });
    if (onProgress && child.stderr) {
      let pending = "";
      // A character cut across two chunks is decoded whole.
      child.stderr.setEncoding("utf8");
      child.stderr.on("data", (chunk: Buffer | string) => {
        pending += String(chunk);
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        for (const line of lines) {
          const progress = progressOf(line.trim());
          if (progress) {
            try { onProgress(progress); } catch { /* A progress display never changes the outcome. */ }
          }
        }
      });
    }
    if (input !== undefined && child.stdin) {
      // A CLI refusal can close the pipe before consuming input. Keep the exit status and JSON as the outcome.
      child.stdin.on("error", () => {});
      child.stdin.end(input, "utf8");
    }
  });
}

// Text on stderr decides nothing: a refusal of the argument parser prints its usage there, and a success may print a warning.
function outcomeOf(error: ExecError, stdout: string, keepRefusal: boolean): Outcome {
  if (error) {
    if (error.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER") return noAnswer("too_large", null);
    if (error.killed === true) return noAnswer("timeout", null);
    if (typeof error.code === "string") return noAnswer("not_started", null);
    if (typeof error.code !== "number") return noAnswer("inconsistent", null);
  }
  const exitCode = error ? (error.code as number) : 0;
  const object = parsedObject(stdout);
  if (object === undefined) return noAnswer("no_json", exitCode);
  if (exitCode === 0 && object.ok === true) return { outcome: "success", object };
  if (exitCode !== 0 && object.ok === false) {
    return { outcome: "refusal", exit_code: exitCode, error: object.error, ...(keepRefusal ? { object } : {}) };
  }
  return { outcome: "no_answer", cause: "inconsistent", exit_code: exitCode, object };
}

function noAnswer(cause: Cause, exitCode: number | null): Outcome {
  return { outcome: "no_answer", cause, exit_code: exitCode };
}

function parsedObject(stdout: string): Record<string, unknown> | undefined {
  try {
    const value: unknown = JSON.parse(stdout);
    return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : undefined;
  } catch {
    return undefined;
  }
}

export type DecisionInput = {
  question: string;
  option: string;
  author: string;
  source?: string;
  question_id?: string;
  option_id?: string;
  words?: string[];
  channel?: string;
  by?: string;
  cited_ids: string[];
  request_id: string;
  read_sequence: number;
};

// A request id for a new write. The bridge never makes one by itself: a repeat is the caller's second call with the same id.
export function newRequestId(): string {
  return randomUUID();
}

// Records a Decision through `decide`, with the Write sequence the caller read and the caller's request id. One call
// starts at most one process, whatever its outcome: the bridge never repeats a write.
export async function recordDecision(root: string, study: string, decision: DecisionInput): Promise<Outcome> {
  const missing = missingInputs(decision as unknown as Record<string, unknown>);
  if (missing.length > 0) return { outcome: "client_refusal", missing };
  const args = [
    "decide",
    `--study=${study}`,
    `--question=${decision.question}`,
    `--option=${decision.option}`,
    `--author=${decision.author}`,
    ...(decision.source === undefined ? [] : [`--source=${decision.source}`]),
    ...(decision.question_id === undefined ? [] : [`--question-id=${decision.question_id}`]),
    ...(decision.option_id === undefined ? [] : [`--option-id=${decision.option_id}`]),
    ...(decision.words ?? []).map((text) => `--words=${text}`),
    ...(decision.channel === undefined ? [] : [`--channel=${decision.channel}`]),
    ...(decision.by === undefined ? [] : [`--by=${decision.by}`]),
    ...decision.cited_ids.map((id) => `--artifact=${id}`),
    `--request-id=${decision.request_id}`,
    `--read-sequence=${decision.read_sequence}`,
    "--json",
  ];
  const outcome = await start(root, args, contract.write_timeout_ms);
  return outcome.outcome === "no_answer" ? { ...outcome, note: contract.write_no_answer_words } : outcome;
}

type JourneyAnswer = {
  pauseId: string;
  optionId: string;
  valueId?: string;
  words?: string[];
  restatement?: string;
  momentMessage?: string;
  delegated?: boolean;
  requestId: string;
  readSequence: number;
};

export async function answerJourney(root: string, study: string, answer: JourneyAnswer): Promise<Outcome> {
  const outcome = await start(root, [
    "journey", "answer", `--study=${study}`, `--pause=${answer.pauseId}`, `--option=${answer.optionId}`,
    ...(answer.valueId === undefined ? [] : [`--value=${answer.valueId}`]),
    ...(answer.words ?? []).map((message) => `--words=${message}`),
    ...(answer.restatement === undefined ? [] : [`--restatement=${answer.restatement}`]),
    ...(answer.momentMessage === undefined ? [] : [`--moment-message=${answer.momentMessage}`]),
    ...(answer.delegated ? ["--delegated"] : []),
    `--channel=${answer.words === undefined ? "chat_choice" : "chat_relayed"}`,
    `--request-id=${answer.requestId}`, `--read-sequence=${answer.readSequence}`, "--json",
  ], contract.write_timeout_ms);
  return outcome.outcome === "no_answer" ? { ...outcome, note: contract.write_no_answer_words } : outcome;
}

// A refusal can still report earlier completed writers, so keep its whole output object.
// `onProgress` hears each planned command as it starts ("command n of N"); it decides nothing.
export function advanceJourney(root: string, study: string, readSequence: number, requestId: string,
  onProgress?: (progress: AdvanceProgress) => void): Promise<Outcome> {
  const args = ["journey", "advance", `--study=${study}`, `--read-sequence=${readSequence}`, `--request-id=${requestId}`, "--json"];
  return start(root, args, contract.write_timeout_ms, { HYPOTRAIL_RUN_TOOL: "1", ...(onProgress ? { HYPOTRAIL_PROGRESS: "1" } : {}) }, undefined, true, onProgress);
}

// The automatic decision authority's advance: the CLI takes each Decision with the engine's default, up to the next stop.
export function automaticJourney(root: string, study: string, readSequence: number): Promise<Outcome> {
  const args = ["journey", "automatic", `--study=${study}`, `--read-sequence=${readSequence}`, "--json"];
  return start(root, args, contract.write_timeout_ms, { HYPOTRAIL_RUN_TOOL: "1" }, undefined, true);
}

// Native report buttons can publish recorded evidence with an Exposure. Give this
// process only the fixed delivery command and no binding to the final partition.
export async function publishJourneyDelivery(
  root: string, study: string, kind: "lesson" | "handoff", out: string, sequence: number,
): Promise<Outcome> {
  const outcome = await start(root, [
    "report", `--study=${study}`, kind === "lesson" ? "--lesson" : "--handoff", `--out=${out}`,
    `--read-sequence=${sequence}`, "--json",
  ], contract.write_timeout_ms, {
    HYPOTRAIL_RUN_TOOL: undefined,
    HYPOTRAIL_RUN_TOOL_RECEIPT: undefined,
    HYPOTRAIL_TABULAR_FINAL_FILE: undefined,
    HYPOTRAIL_TABULAR_FINAL_SHA256: undefined,
  });
  return outcome.outcome === "no_answer" ? { ...outcome, note: contract.write_no_answer_words } : outcome;
}

// Starts one command of the run tool, with the arguments the tool built after the first ones, and the write's limits. One call starts at
// most one process, whatever its outcome: the bridge never starts a command again. `deliver` marks a `report` of the deliver tool, which
// the CLI alone lets write the lesson page, the notebook or the workbench after the final test's recorded opening.
export async function runCommand(root: string, args: string[], deliver = false): Promise<Outcome> {
  const outcome = await start(root, args, contract.write_timeout_ms, {
    HYPOTRAIL_RUN_TOOL: "1",
    HYPOTRAIL_RUN_TOOL_RECEIPT: "1",
    HYPOTRAIL_DELIVER_TOOL: deliver ? "1" : undefined,
  });
  return outcome.outcome === "no_answer" ? { ...outcome, note: contract.write_no_answer_words } : outcome;
}

export function recordInterruption(root: string, study: string, attempt: string, sequence: number, words: string[]): Promise<Outcome> {
  const args = ["recover", `--study=${study}`, `--attempt=${attempt}`, `--read-sequence=${sequence}`, "--words-stdin", "--json"];
  return start(root, args, contract.write_timeout_ms, {
    HYPOTRAIL_RUN_TOOL: "1", HYPOTRAIL_RUN_TOOL_RECEIPT: "1",
    HYPOTRAIL_TABULAR_FINAL_FILE: undefined, HYPOTRAIL_TABULAR_FINAL_SHA256: undefined,
  }, JSON.stringify(words));
}

const nonEmpty = (value: unknown): boolean => typeof value === "string" && value.length > 0;
const absentOrText = (value: unknown): boolean => value === undefined || typeof value === "string";
// Characters are counted as code points, as the CLI's Python counts them; the CLI and the record keep no limit.
const words = (value: unknown): boolean =>
  value === undefined ||
  (Array.isArray(value) && value.length > 0 && value.every(nonEmpty) && value.reduce((total: number, text: string) => total + [...text].length, 0) <= contract.words_limit_characters);

// The checks of the inputs, in the order of `client_refusal_fields`. What the CLI refuses itself (an empty list of cited
// ids, an unknown author, an id or a channel it does not know, words with a proxy author) is left to the CLI.
const CHECKS: Record<string, (value: unknown) => boolean> = {
  question: nonEmpty,
  option: nonEmpty,
  author: (value) => typeof value === "string",
  cited_ids: (value) => Array.isArray(value) && value.every(nonEmpty),
  source: absentOrText,
  question_id: absentOrText,
  option_id: absentOrText,
  words,
  channel: absentOrText,
  by: absentOrText,
  request_id: nonEmpty,
  read_sequence: (value) => Number.isSafeInteger(value) && (value as number) >= 0,
};

// The fields of `client_refusal_fields` that `decision` lacks or holds a value of that does not pass its check.
export function missingInputs(decision: Record<string, unknown>): string[] {
  return contract.client_refusal_fields.filter((field) => !CHECKS[field](decision[field]));
}
