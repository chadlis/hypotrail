// The branch walk of the guided chat (layer 1): a scripted guide that reaches every pause of a synthetic Auto MPG Study
// through the guide's own tools (read, answer, advance and the number check) and records, at each pause, what those tools
// give it. `tests/_parity_branch_walk.py` prepares the Studies, starts `parity-branches-e2e.ts` and asserts on the record.
//
// At each pause the script reads the pause at `current`, as the guide does, and again with the step named; it reads every
// offered value both ways; it tries "Explain first" and "Change something"; it assembles the picker's question as the
// message of spec v2 §4.1 from the read at `current`; it tries the refusals the caller lists; then it answers with the
// person's reply the caller gives (a pick, a restatement, typed words) and runs the planned work to the next pause.
// No model is called: what a model would write in its own words is not verified here (D-235 on chadlis/hypotrail#75).
import { isDeepStrictEqual } from "node:util";
import { ADVANCE, ANSWER, READ, joined, type Call } from "./parity-chat";

export const CHECK = "hypotrail_check_text";
export const BRANCH_TOOLS = [READ, ANSWER, ADVANCE, CHECK];

type Json = Record<string, any>;

// The person's reply at one pause, and what the script tries there first. A pause with no move is answered with its
// recommended answer: "Let's continue" or "I adopt this decision".
export type Move = {
  pick?: string; // the value picked at a choice pause, or after "Change something"
  restatement?: string; // the guide's own sentence for a value the read marks `restatement_by: "guide"`
  moment?: string; // the person's change message at the prediction moment, whole
  words?: string[]; // a typed adoption
  values?: string[]; // values to read at this pause besides `choice_options` (composed variant sets)
  probes?: Probe[]; // calls the tools must refuse, tried before the answer
  look?: boolean; // false: no reads besides the guide's own (a pause already looked at on another walk)
  halt?: boolean; // stop after the looks and the probes, without answering: the caller changes the Study, then walks on
};

// A call that must change nothing. Its input is completed with the Study, the pause and the Write sequence of the read.
export type Probe = { name: string; tool: "answer" | "read" | "advance"; input: Json };

// `single`: answer one pause and return, or return at once when work waits: the caller runs the work through the CLI.
export type Request = { study: string; moves: Record<string, Move>; stop?: string; first?: boolean; single?: boolean };

export type Outcome = { ok: boolean; text: string; pause?: Json; sequence?: number };
export type ValueLook = { value: string; current: Outcome; named: Outcome; same: boolean };
export type Message = { text: string; words: number; ownWords: number; parts: { name: string; text: string; own: boolean }[] };
export type Event = {
  step: string;
  kind: string;
  sequence: number;
  options: string[];
  choices: string[];
  pause: Json; // the pause read at `current`, as the guide reads it
  same?: boolean; // the full read at `current` equals the read with the step named
  named?: Outcome;
  values: ValueLook[];
  explain?: string;
  change?: string;
  message: Message;
  probes: { name: string; text: string; before: number; after: number }[];
  pick?: { value: string; current: Outcome; used: "current" | "named"; message?: Message };
  check?: string;
  answer?: string;
  recorded?: string;
  advances: string[];
};
export type Branch = { events: Event[]; end?: { digest: string; message: Message }; stopped?: string; error?: string; calls: { tool: string; input: Json; text: string; ms: number }[] };

// "Current step: {name} ({i} of {n})." (spec v2 §4.1, part 2), from the read's own step list.
function position(read: Json, pause: Json, first: boolean): string {
  if (first) return read.steps?.recap ?? "";
  const row = (read.steps?.list ?? []).find((step: Json) => step.step === pause.id);
  return row === undefined ? "" : `Current step: ${row.name} (${row.n} of ${read.steps.total}).`;
}

export function words(text: string): number {
  return text.split(/\s+/).filter((word) => word !== "").length;
}

// Spec v2 §4.1: "One pause is one message that ends with one picker. The message holds, in this order, and nothing else:"
// the panel line, the position, the digest and the places to look, "Recommended: …", the quoted restatement and the closed
// question; an action or a choice ends with its question. "With GitHub Copilot the whole message is the question of the
// picker call that ends the turn."
export function message(read: Json, first: boolean, restatement?: string, own = false): Message {
  const pause = read.pause;
  const parts: { name: string; text: string; own: boolean }[] = [];
  // `own`: the guide's own words, bounded by its file ("Your own words in it are at most 150 words; the engine's texts you relay
  // are never shortened"); every other part relays a text the tools gave.
  const add = (name: string, text: string, mine = false): void => {
    if (text !== "") parts.push({ name, text, own: mine });
  };
  add("panel_line", joined(pause.panel_line));
  add("position", position(read, pause, first), !first);
  const digest = joined(pause.digest);
  add("digest", digest);
  for (const place of pause.evidence ?? []) add("evidence", String(place.label ?? ""));
  const why = joined(pause.recommended?.why);
  // A digest that already says the recommendation (step 6) is not followed by it again.
  if (why !== "" && !digest.includes(why)) add("recommended", `Recommended: ${why}`);
  if (pause.kind === "decision") {
    const block = restatement ?? joined(pause.value?.words);
    add("block", block.split("\n").map((line) => `> ${line}`).join("\n"), own && restatement !== undefined);
    add("question", String(pause.question ?? "").split("\n").at(-1) ?? "");
  } else {
    add("question", String(pause.question ?? ""));
  }
  const text = parts.map((part) => part.text).join("\n\n");
  const mine = parts.filter((part) => part.own).map((part) => part.text).join(" ")
    + (parts.some((part) => part.name === "recommended") ? " Recommended:" : "");
  return { text, words: words(text), ownWords: words(mine), parts };
}

function parsed(text: string): Json | undefined {
  try {
    const value = JSON.parse(text);
    return value !== null && typeof value === "object" ? value : undefined;
  } catch {
    return undefined;
  }
}

// The moment a person restated, as the CLI and the answer tool trim it: no white space or wrapping quotes around it.
function restatedMoment(text: string): string {
  const spaces = " \t\r\n ";
  const strip = (value: string): string => {
    let start = 0;
    let end = value.length;
    while (start < end && spaces.includes(value[start])) start += 1;
    while (end > start && spaces.includes(value[end - 1])) end -= 1;
    return value.slice(start, end);
  };
  const moment = strip(text);
  const pair = ["\"\"", "''", "“”", "‘’", "«»"]
    .find((quotes) => moment.length >= 2 && moment[0] === quotes[0] && moment.at(-1) === quotes[1]);
  const inner = moment.slice(1, -1);
  return pair !== undefined && !inner.includes(pair[0]) && !inner.includes(pair[1]) ? strip(inner) : moment;
}

export async function walkBranch(call: Call, request: Request): Promise<Branch> {
  const branch: Branch = { events: [], calls: [] };
  const study = request.study;
  const use = async (tool: string, input: Json): Promise<string> => {
    if (!BRANCH_TOOLS.includes(tool)) throw new Error(`${tool} is not a tool the walk may use`);
    const full = { study, ...input };
    const started = Date.now();
    const text = await call(tool, full);
    branch.calls.push({ tool, input: full, text, ms: Date.now() - started });
    return text;
  };
  // A read as the guide gets it: its summary line, then the pause, or a refusal's text.
  const read = async (input: Json = {}): Promise<Outcome> => {
    const text = await use(READ, { part: "pause", ...input });
    const [, encoded] = text.split(/\n(.*)/s);
    const object = encoded === undefined ? undefined : parsed(encoded);
    if (object === undefined || !("pause" in object)) return { ok: false, text };
    return { ok: true, text, pause: object.pause, sequence: object.write_sequence };
  };
  const readObject = (outcome: Outcome): Json => {
    const [, encoded] = outcome.text.split(/\n(.*)/s);
    return parsed(encoded) ?? {};
  };
  const advance = async (sequence: number, event?: Event): Promise<Json> => {
    const text = await use(ADVANCE, { read_sequence: sequence });
    event?.advances.push(text);
    const reply = parsed(text.split("\n").at(-1) ?? "");
    if (reply?.ok !== true) throw new Error(`The advance was refused: ${text}`);
    return reply;
  };
  const runToPause = async (sequence: number, event?: Event): Promise<void> => {
    let reply = await advance(sequence, event);
    while (reply.pause === null) reply = await advance(reply.write_sequence, event);
  };

  let first = request.first !== false;
  let current = await read();
  let event: Event | undefined;
  try {
    for (let guard = 0; guard < 40; guard += 1) {
      if (!current.ok) throw new Error(`The read gave no pause: ${current.text}`);
      const pause = current.pause!;
      if (pause === null) {
        if (request.single === true) {
          branch.stopped = "work";
          return branch;
        }
        await runToPause(current.sequence!, event);
        current = await read();
        continue;
      }
      if (pause.kind === "complete") {
        const digest = joined(pause.digest);
        const text = [digest, "What do you want to do with this result?"].filter((part) => part !== "").join("\n\n");
        branch.end = { digest, message: { text, words: words(text), ownWords: 0, parts: [] } };
        return branch;
      }
      if (request.stop === pause.id) {
        branch.stopped = pause.id;
        return branch;
      }
      if (!["action", "decision", "choice"].includes(pause.kind)) throw new Error(`The walk stopped at a ${pause.kind} pause`);
      const move = request.moves[pause.id] ?? {};
      // A value with no fixed old text: the quoted block is the guide's own sentence (guide §5).
      const own = pause.restatement_by === "guide" && move.pick === undefined ? move.restatement : undefined;
      const options = (pause.options ?? []).map((option: Json) => option.id);
      const choices = (pause.choice_options ?? []).map((option: Json) => option.id);
      event = {
        step: pause.id, kind: pause.kind, sequence: current.sequence!, pause, options, choices, values: [],
        message: message(readObject(current), first, own, true), probes: [], advances: [],
      };
      branch.events.push(event);
      // A fold the pause offers is read with its own part, at the pause's sequence, as the guide reads it (guide §4).
      if (pause.data_card_fold != null) {
        await use(READ, { part: "fold", fold: "data_card", at_sequence: pause.data_card_fold.write_sequence });
      }
      first = false;
      if (move.look !== false) {
        const named = await read({ step: pause.id });
        event.named = named;
        event.same = named.ok && isDeepStrictEqual(readObject(named), readObject(current));
        // A pause with `choice_max` offers parts of one value: each part is read as the set of that part alone (guide §4).
        const offered = pause.choice_max == null ? choices : choices.map((kind: string) => `variants:${JSON.stringify([kind])}`);
        for (const value of [...offered, ...(move.values ?? [])]) {
          const atCurrent = await read({ value });
          const atStep = await read({ step: pause.id, value });
          event.values.push({
            value, current: atCurrent, named: atStep,
            same: atCurrent.ok && atStep.ok && isDeepStrictEqual(readObject(atCurrent), readObject(atStep)),
          });
        }
        const base = { pause_id: pause.id, read_sequence: current.sequence };
        if (options.includes("explain")) event.explain = await use(ANSWER, { ...base, option_id: "explain" });
        if (options.includes("change")) event.change = await use(ANSWER, { ...base, option_id: "change" });
      }
      const tried: { name: string; text: string }[] = [];
      for (const probe of move.probes ?? []) {
        const tool = { answer: ANSWER, read: READ, advance: ADVANCE }[probe.tool];
        const defaults = probe.tool === "answer" ? { pause_id: pause.id, read_sequence: current.sequence }
          : probe.tool === "advance" ? { read_sequence: current.sequence } : { part: "pause" };
        tried.push({ name: probe.name, text: await use(tool, { ...defaults, ...probe.input }) });
      }
      if (tried.length > 0) {
        // One read after the probes: a Write sequence that did not move shows that none of them wrote.
        const after = (await read()).sequence ?? -1;
        event.probes.push(...tried.map((probe) => ({ ...probe, before: current.sequence!, after })));
      }

      if (move.halt === true) {
        branch.stopped = pause.id;
        return branch;
      }
      // The person's reply. A pick records nothing: the guide reads the pause again with the picked value (§4.1).
      let target = current;
      let restatement: string | undefined;
      if (move.pick !== undefined) {
        const atCurrent = await read({ value: move.pick });
        let used: "current" | "named" = "current";
        target = atCurrent;
        if (!atCurrent.ok) {
          // The guide's read at `current` gave no pause: the script reads with the step named, to walk on.
          used = "named";
          target = await read({ step: pause.id, value: move.pick });
          if (!target.ok) throw new Error(`${pause.id} refused the value ${move.pick}: ${target.text}`);
        }
        event.pick = { value: move.pick, current: atCurrent, used };
      }
      const adoption = target.pause!;
      if (adoption.restatement_by === "guide") {
        if (move.restatement === undefined) throw new Error(`${pause.id} asks the guide's restatement of ${move.pick}`);
        restatement = move.restatement;
        event.check = await use(CHECK, { text: restatement });
      }
      if (move.moment !== undefined) restatement = restatedMoment(move.moment);
      if (event.pick !== undefined || move.moment !== undefined) {
        event.pick ??= { value: "", current: target, used: "current" };
        event.pick.message = message(readObject(target), false, restatement, move.moment === undefined);
      }
      const action = adoption.kind === "action";
      const text = await use(ANSWER, {
        pause_id: adoption.id, option_id: action ? "continue" : "adopt", read_sequence: target.sequence,
        ...(move.pick === undefined ? {} : { value_id: move.pick }),
        ...(move.words === undefined ? {} : { words: move.words }),
        ...(restatement === undefined ? {} : { restatement }),
        ...(move.moment === undefined ? {} : { moment_message: move.moment }),
      });
      event.answer = text;
      const answered = parsed(text);
      if (answered === undefined) throw new Error(`The answer at ${pause.id} was not recorded: ${text}`);
      event.recorded = answered.recorded;
      if (request.single === true) return branch;
      if (answered.pause === null) await runToPause(answered.write_sequence, event);
      current = await read();
    }
    throw new Error("The walk did not finish within 40 pauses");
  } catch (caught) {
    branch.error = (caught as Error).stack ?? String(caught);
    return branch;
  }
}
