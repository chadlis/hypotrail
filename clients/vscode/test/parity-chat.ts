// The scripted chat walk of Parity v1 (T25, spec v2 §4.1, §4.2 and §6.4).
//
// A script plays the guide's part with the registered chat tools only: `hypotrail_read_study`, `hypotrail_answer` and
// `hypotrail_advance`. The person's part is data: each picker answer and each typed reply is the one the English twin records
// (`tests/fixtures/parity/reference-en/*.chat.json`). At each pause the script assembles the message by the loop of §4.1 from what the
// tools returned, and the whole chat is compared with the twin's chat turns, item by item.
//
// Limit, recorded by the owner (D-235): « la réponse en langage naturel à l'étape tenue à part n'est pas vérifiée sans appel de modèle
// payant. » This walk calls no model. It proves what the tools give the guide and what a guide that follows its file assembles from
// it; it does not prove what a model writes in its own words (the data card in at most 150 words, a reply that decides nothing).
import * as fs from "node:fs";
import * as path from "node:path";

export type Call = (tool: string, input: Record<string, unknown>) => Promise<string>;

export type Option = { label: string; recommended: boolean; description?: string };
export type Item =
  | { kind: "text"; text: string }
  | { kind: "picker"; question: string; options: Option[]; message?: string; ownWords?: number }
  | { kind: "explain"; text: string }
  | { kind: "recorded"; text: string }
  // The step's card the chat shows before a results pause's picker: the owner's addition beyond the twin (#589 item 1).
  | { kind: "card"; text: string };

export type Walk = {
  stream: Item[];
  details: string[]; // each `details_line` the guide ends a run report with (spec v2 §4.4 c, B4 of §4.5)
  answers: string[]; // every tool answer, whole, in order
  tools: string[]; // the tools called, in order
  adoptionExplains: string[]; // the steps whose adoption pause, read with a picked value, carried its own explanation
};

export const READ = "hypotrail_read_study";
export const ANSWER = "hypotrail_answer";
export const ADVANCE = "hypotrail_advance";
export const GUIDE_TOOLS = [READ, ANSWER, ADVANCE];

const CLIENT = path.resolve(__dirname, "..", "..");
export const TWIN = path.resolve(CLIENT, "..", "..", "tests", "fixtures", "parity", "reference-en");
const GUIDE = fs.readFileSync(path.join(CLIENT, "hypotrail-guide.agent.md"), "utf8");

function quoted(pattern: RegExp): string[] {
  const found = pattern.exec(GUIDE);
  if (found === null) throw new Error(`The guide no longer says ${pattern}`);
  return found.slice(1);
}

// The guide's own sentences, read from its file so that the script says what the guide says.
export const [AGAIN] = quoted(/"Explain first": relay `explain` word for word, say "([^"]+)"/);
export const [END_QUESTION, END_PRESENT, END_HANDOFF] =
  quoted(/then ask "([^"]+)" in the picker, with "([^"]+)" and "([^"]+)", none recommended/);

// The choice the person picks at each choice pause (spec v2 §1.4, steps 6, 12 and 14): the value whose restatement the twin proposes.
export const CHOICES: Record<string, string> = { success_criterion: "0.1", model_choice: "linear", conclusion: "adopt_model" };

type Json = Record<string, any>;

export function joined(segments: unknown): string {
  if (typeof segments === "string") return segments;
  return Array.isArray(segments) ? segments.map((segment) => (segment as Json)?.text ?? "").join("") : "";
}

function firstLine(text: string): string {
  return text.split("\n").find((line) => line !== "") ?? "";
}

export type TwinChat = { name: string; turns: Json[] }[];

export function twinChats(): TwinChat {
  return fs.readdirSync(TWIN).filter((name) => name.endsWith(".chat.json")).sort()
    .map((name) => ({ name, turns: JSON.parse(fs.readFileSync(path.join(TWIN, name), "utf8")) }));
}

// The person's reply at a picker, from the twin's record of it: the label they picked, or the words they typed. An action picker records
// "Let's continue" (G-4), its recommended option.
export type Reply = { typed?: string; picked?: string };

export function personReplies(chats: TwinChat = twinChats()): Reply[] {
  const replies: Reply[] = [];
  for (const { name, turns } of chats) {
    for (const turn of turns) {
      if (turn.t !== "picker" || turn.kind === "choice" || name.startsWith("15-")) continue;
      const record = turn.record;
      if (record) replies.push(record.capturedChannel === "choice" ? { picked: record.capturedWords } : { typed: record.capturedWords });
      else replies.push({ picked: turn.options.find((option: Json) => option.rec).label });
    }
  }
  return replies;
}

// The guide's part. `call` starts a registered tool as VS Code does and returns its answer's text.
export async function walkChat(call: Call, study: string, replies: Reply[] = personReplies()): Promise<Walk> {
  const walk: Walk = { stream: [], details: [], answers: [], tools: [], adoptionExplains: [] };
  // A line the guide has just said is not said again back to back: an answer announces the work its advance then reports.
  const say = (text: string): void => {
    const last = walk.stream.at(-1);
    if (text !== "" && !(last?.kind === "text" && last.text === text)) walk.stream.push({ kind: "text", text });
  };
  const use = async (tool: string, input: Record<string, unknown>): Promise<string> => {
    if (!GUIDE_TOOLS.includes(tool)) throw new Error(`${tool} is not a tool the walk may use`);
    walk.tools.push(tool);
    const text = await call(tool, { study, ...input });
    walk.answers.push(text);
    return text;
  };
  const read = async (input: Record<string, unknown> = {}): Promise<Json> => {
    const text = await use(READ, input);
    const [, encoded] = text.split(/\n(.*)/s);
    try {
      return JSON.parse(encoded);
    } catch {
      throw new Error(`The read gave no pause: ${text}`);
    }
  };
  // The picker call's question is the whole message (`message`); `question` keeps the pause's own question, which the twin's picker shows.
  const picker = (pause: Json, { message, ownWords }: Message): void => {
    walk.stream.push({
      kind: "picker", question: pause.question,
      options: pause.options.map((option: Json) => ({
        label: option.label, recommended: option.recommended === true,
        ...(option.description === undefined ? {} : { description: option.description }),
      })),
      message, ownWords,
    });
  };
  // Every picker that offers "Explain first" is answered with it once: the guide relays the texts, says the guide's sentence, then
  // offers the same picker again, with the block and the question. Nothing is recorded.
  const offer = (pause: Json, message: Message): void => {
    picker(pause, message);
    const explain = joined(pause.explain);
    if (explain === "" || !pause.options.some((option: Json) => option.id === "explain")) return;
    walk.stream.push({ kind: "explain", text: explain });
    say(AGAIN);
    picker(pause, pickerMessage([own(AGAIN), ...closing(pause)]));
  };
  // Spec v2 §4.1: the panel line, the position, the digest and the places to look, the reasoned default, the proposal and the quoted
  // block in the picker's question, the options.
  // A fold the pause offers is read with its own part and shown folded under its title, after the digest (guide §4).
  const folds = async (pause: Json): Promise<void> => {
    const offered: [Json, string[]][] = [
      [pause.data_card_fold, ["data_card"]], [pause.quality_fold, (pause.quality_fold?.parts ?? []).map((part: string) => `quality_${part}`)],
      [pause.card_fold, ["step_card"]],
    ];
    for (const [fold, names] of offered) {
      if (fold === undefined || fold === null) continue;
      for (const name of names) {
        const text = await use(READ, { part: "fold", fold: name, at_sequence: fold.write_sequence });
        if (!text.startsWith("Study fold:")) throw new Error(`The fold ${name} was not read: ${text}`);
      }
      // The step's card is the owner's addition beyond the twin (chadlis/hypotrail#589, item 1): shown, never compared with it.
      if (names[0] === "step_card") walk.stream.push({ kind: "card", text: `fold: ${fold.title}` });
      else say(`fold: ${fold.title}`);
    }
  };
  const message = async (current: Json, first: boolean): Promise<Message> => {
    const pause = current.pause;
    const parts = opening(current, pause, first);
    parts.forEach((part) => say(part.text));
    await folds(pause);
    say(joined(pause.comparison_option));
    say(joined(pause.proposal));
    return pickerMessage([...parts, ...closing(pause)]);
  };
  const advance = async (sequence: number): Promise<Json> => {
    const lines = (await use(ADVANCE, { read_sequence: sequence })).split("\n");
    const reply = JSON.parse(lines.at(-1)!);
    if (reply.ok !== true) throw new Error(`The advance was refused: ${lines.at(-1)}`);
    lines.slice(0, -1).forEach(say);
    say(joined(reply.panel_line));
    if (typeof reply.details_line === "string" && reply.details_line !== "") walk.details.push(reply.details_line);
    return reply;
  };
  // Work that waits for no answer runs until the next pause, one advance at a time.
  const runToPause = async (sequence: number): Promise<void> => {
    let reply = await advance(sequence);
    while (reply.pause === null) reply = await advance(reply.write_sequence);
  };

  let current = await read();
  let first = true;
  for (let guard = 0; guard < 40; guard += 1) {
    const pause = current.pause;
    if (pause === null) {
      await runToPause(current.write_sequence);
      current = await read();
      continue;
    }
    if (pause.kind === "complete") {
      say(joined(pause.digest));
      await folds(pause);
      walk.stream.push({
        kind: "picker", question: END_QUESTION,
        options: [END_PRESENT, END_HANDOFF].map((label) => ({ label, recommended: false })),
        ...pickerMessage([relayed(joined(pause.digest)), own(END_QUESTION)]),
      });
      return walk;
    }
    if (!["action", "decision", "choice"].includes(pause.kind)) throw new Error(`The walk stopped at a ${pause.kind} pause`);
    offer(pause, await message(current, first));
    first = false;
    let target = current;
    let value: string | undefined;
    if (pause.kind === "choice") {
      // A pick records nothing: the guide reads the pause again with the picked value, then asks the adoption question about it.
      value = CHOICES[pause.id];
      if (!pause.options.some((option: Json) => option.id === value)) throw new Error(`${pause.id} does not offer ${value}`);
      target = await read({ part: "pause", value });
      say(joined(target.pause.proposal));
      if (joined(target.pause.explain) !== "") walk.adoptionExplains.push(pause.id);
      // The decision loop on the picked value (§4.1, `choice`): its own message, from the read with the value.
      const adoption = target.pause;
      offer(adoption, pickerMessage([...opening(target, adoption, false), ...closing(adoption)]));
    }
    const reply = replies.shift();
    if (reply === undefined) throw new Error(`The person has no reply left for ${pause.id}`);
    const action = target.pause.kind === "action";
    const expected = action ? "Let's continue" : "I adopt this decision";
    if (reply.picked !== undefined && reply.picked !== expected) throw new Error(`${pause.id}: the person picked ${reply.picked}`);
    const text = await use(ANSWER, {
      pause_id: target.pause.id, option_id: action ? "continue" : "adopt", read_sequence: target.write_sequence,
      ...(value === undefined ? {} : { value_id: value }), ...(reply.typed === undefined ? {} : { words: [reply.typed] }),
    });
    let answered: Json;
    try {
      answered = JSON.parse(text);
    } catch {
      throw new Error(`The answer at ${pause.id} was not recorded: ${text}`);
    }
    walk.stream.push({ kind: "recorded", text: answered.recorded });
    if (answered.pause === null) {
      say(firstLine(joined(answered.then?.text)));
      await runToPause(answered.write_sequence);
    }
    current = await read();
  }
  throw new Error("The walk did not finish within 40 pauses");
}

// A part of a pause message: an engine text the guide relays word for word, or the guide's own words around it.
export type Part = { text: string; relayed: string[] };
export type Message = { message: string; ownWords: number };

export function relayed(text: string): Part {
  return { text, relayed: [text] };
}

export function own(text: string): Part {
  return { text, relayed: [] };
}

// Spec v2 §4.1, parts 1 to 4: the panel line, the position (the plan recap on the first message of a session, else the current step),
// the digest and the places to look, and the reasoned default. "Recommended: …" is said once: not again when the digest already says it.
function opening(current: Json, pause: Json, first: boolean): Part[] {
  const step = current.steps.list.find((row: Json) => row.step === pause.id);
  const digest = joined(pause.digest);
  const why = joined(pause.recommended?.why);
  return [
    relayed(joined(pause.panel_line)),
    first ? relayed(current.steps.recap) : own(`Current step: ${step.name} (${step.n} of ${current.steps.total}).`),
    relayed(digest), ...(pause.evidence ?? []).map((place: Json) => relayed(place.label)),
    ...(why === "" || digest.includes(`Recommended: ${why}`) ? [] : [{ text: `Recommended: ${why}`, relayed: [why] }]),
  ];
}

// Spec v2 §4.1, parts 5 and 6: a decision ends with the restatement as a quoted block directly above the closed question, the last line
// of `question`; an action or a choice ends with its `question`.
export function closing(pause: Json): Part[] {
  if (pause.kind !== "decision") return [relayed(pause.question)];
  const lines = joined(pause.value?.words).split("\n");
  return [{ text: lines.map((line) => `> ${line}`).join("\n"), relayed: lines }, relayed(pause.question.split("\n").at(-1))];
}

// "With GitHub Copilot the whole message is the question of the picker call that ends the turn" (spec v2 §4.1). `ownWords` counts the
// words that are not an engine text relayed: the guide's rule bounds them at 150.
export function pickerMessage(parts: Part[]): Message {
  const kept = parts.filter((part) => part.text !== "");
  const message = kept.map((part) => part.text).join("\n\n");
  return { message, ownWords: words(message) - kept.flatMap((part) => part.relayed).reduce((sum, text) => sum + words(text), 0) };
}

// The sentences of a message, its quote marks left out: none may appear twice.
export function sentences(message: string): string[] {
  return message.split(/\n+|(?<=[.?!:])\s+(?=[A-Z])/).map((sentence) => sentence.replace(/^> /, "").trim()).filter((sentence) => sentence !== "");
}

export function words(text: string): number {
  return text.split(/\s+/).filter((word) => word !== "").length;
}

// --- The twin's side --------------------------------------------------------------------------------------------------------------

// Texts of the twin that no chat tool serves on this head. Each is named and never compared. Each is checked against every tool answer
// of the walk by the twin's own text (`gapsServed`): once a tool serves it, the gap must leave this list and be compared.
export type Gap = { name: string; twin: (text: string, afterPick: boolean) => boolean; served?: (walk: Walk) => boolean };
export const GAPS: Gap[] = [
  {
    name: "the panel lines between the analyses of step 9 (the advance gives only the last)",
    twin: (text) => /^> 🧭 \*\*Panel\*\* · the path, Quality → (Correlation|Distribution · (cylinders|displacement|weight))$/.test(text),
  },
  { name: "\"No pause at this step\" at steps 7 and 10", twin: (text) => text.startsWith("No pause at this step:") },
  {
    // The explanation itself is served with the conclusion's choice: what is missing is the adoption read's own copy of it.
    name: "the conclusion's explanation at its adoption picker (step 14)",
    twin: (text, afterPick) => afterPick && text.startsWith("explain: **Confirmed decision**"),
    served: (walk) => walk.adoptionExplains.includes("conclusion"),
  },
  { name: "the end's \"What comes next\" text", twin: (text) => text.startsWith("What comes next:") },
  { name: "the handoff pack's fold at the end", twin: (text) => text.startsWith("fold: The handoff pack") },
];

// The differences the parity table declares (docs/parity/table.md): the tool lines name the new tools (G-8), and the capture of the
// chosen model and the Azure ML option are absent (G-6).
const G6_TEXT = (text: string): boolean => text.startsWith("Next: the captured model");
const G6_OPTION = "azure";

// The "Recorded" card of spec v2 §4.2, from the twin's record of a decision.
export function recordedCard(record: Json): string {
  const name = String(record.decision).replace(/ \([a-z_]+\)$/, "");
  const how = record.capturedChannel === "choice" ? "picked" : "typed";
  return `Recorded · ${name} · ${record.value} · your words: "${record.capturedWords}" · ${record.basis} · ${record.mode} · ${how} in the chat, relayed, not authenticated`;
}

// G-4: "Let's continue" is recorded at steps 1 and 9, a Decision the old engine did not record; its card has no restatement.
function continueCard(step: string): string {
  return `Recorded · ${step} · your words: "Let's continue" · endorsed · guided · picked in the chat, relayed, not authenticated`;
}

// The old engine printed a cited sentence of some explanations as its Python list of segments (the twin keeps it verbatim). The core
// serves the same segments as cited text (D-517): the twin's list reads as its segments' texts, joined.
export function unserialized(text: string): string {
  return text.replace(/\[\{'text': .*?\}\](?=$|\n)/gs, (list) =>
    [...list.matchAll(/'text': (?:"([^"]*)"|'([^']*)')/g)].map((match) => match[1] ?? match[2]).join(""));
}

export type TwinGap = { screen: string; name: string; text: string };
export type TwinStream = { stream: Item[]; gaps: TwinGap[] };

export function twinStream(chats: TwinChat = twinChats()): TwinStream {
  const stream: Item[] = [];
  const gaps: TwinGap[] = [];
  let step = "";
  const text = (screen: string, value: string, content = value): void => {
    const gap = GAPS.find((each) => each.twin(value, false));
    if (gap) gaps.push({ screen, name: gap.name, text: content });
    else if (value !== "" && !G6_TEXT(value)) stream.push({ kind: "text", text: value });
    step = /Current step: (.+) \(\d+ of \d+\)\.$/.exec(value)?.[1] ?? step;
  };
  for (const { name, turns } of chats) {
    for (const turn of turns) {
      if (turn.t === "agent") {
        for (const part of turn.parts) {
          if (part.tool !== undefined || part.k === "mock") continue; // G-8; the twin's notes on the old tool
          if (part.fold === undefined) text(name, part.text);
          else text(name, `fold: ${part.fold}`, part.pre);
        }
      } else if (turn.t === "picker") {
        const options = turn.options.filter((option: Json) => option.id !== G6_OPTION).map((option: Json) => ({
          label: option.label, recommended: option.rec === true, ...(option.desc === undefined ? {} : { description: option.desc }),
        }));
        const picker: Item = { kind: "picker", question: turn.question, options };
        stream.push(picker);
        const explain = (turn.explain ?? []).filter((part: Json) => part.k === "eng").map((part: Json) => part.text);
        // A choice picker offers no "Explain first": its texts are compared at the adoption picker that follows.
        const afterPick = turn.kind === "decision" && turns.some((each: Json) => each.t === "picker" && each.kind === "choice");
        const gap = GAPS.find((each) => explain.length > 0 && each.twin(`explain: ${explain[0]}`, afterPick));
        if (gap) gaps.push({ screen: name, name: gap.name, text: unserialized(explain.join("\n\n")) });
        else if (explain.length > 0 && turn.options.some((option: Json) => option.id === "explain")) {
          stream.push({ kind: "explain", text: unserialized(explain.join("\n\n")) });
          for (const part of turn.explain.filter((each: Json) => each.k === "rec")) stream.push({ kind: "text", text: part.text });
          stream.push(picker);
        }
        if (turn.record) stream.push({ kind: "recorded", text: recordedCard(turn.record) });
        else if (turn.kind === "action" && !name.startsWith("15-")) stream.push({ kind: "recorded", text: continueCard(step) });
      }
    }
  }
  return { stream, gaps };
}

// --- The comparison -----------------------------------------------------------------------------------------------------------------

// The synthetic Study's figures differ from the reference's (spec v2 §1.2, item 4): a text that differs only in its figures matches.
// A figure's sign is part of the figure.
export function masked(text: string): string {
  return text.replace(/-?\d+(?:[.,]\d+)*/g, "N");
}

function same(ours: string, twin: string): "exact" | "masked" | false {
  return ours === twin ? "exact" : masked(ours) === masked(twin) ? "masked" : false;
}

// The twin repeats an announced line at the top of the next screen: a line it says twice back to back reads once there.
export function collapsed(stream: Item[]): Item[] {
  return stream.filter((item, index) => {
    const before = stream[index - 1];
    return !(index > 0 && item.kind === "text" && before.kind === "text" && before.text === item.text);
  });
}

// `masked` lists each twin text matched only once its figures are masked, so that a test can bound them.
// `repeated` counts the guide's "Recommended: …" lines that repeat a sentence the digest just said (guide §4, part 4): the twin
// says it once, inside the digest, so the comparison leaves the repeat out and a test bounds it.
export type Comparison = { differences: string[]; exact: number; masked: string[]; items: number; repeated: number };

export function compare(ours: Item[], twin: Item[]): Comparison {
  const shown = ours.filter((item) => item.kind !== "card");
  const left = shown.filter((item, index) => {
    const before = shown[index - 1];
    return !(item.kind === "text" && item.text.startsWith("Recommended: ") && before?.kind === "text" && before.text.includes(item.text));
  });
  const right = collapsed(twin);
  const result: Comparison = { differences: [], exact: 0, masked: [], items: right.length, repeated: shown.length - left.length };
  const matches = (mine: string, theirs: string): boolean => {
    const match = same(mine, theirs);
    if (match === "exact") result.exact += 1;
    if (match === "masked") result.masked.push(theirs);
    return match !== false;
  };
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const a = left[index];
    const b = right[index];
    const describe = (item: Item | undefined): string => (item === undefined ? "nothing" : JSON.stringify(item).slice(0, 400));
    let equal = a !== undefined && b !== undefined && a.kind === b.kind;
    if (equal && a.kind === "picker" && b.kind === "picker") {
      equal = matches(a.question, b.question) && a.options.length === b.options.length
        && a.options.every((option, at) => {
          const expected = b.options[at];
          return matches(option.label, expected.label) && option.recommended === expected.recommended
            && (option.description === undefined) === (expected.description === undefined)
            && (expected.description === undefined || matches(option.description!, expected.description));
        });
    } else if (equal && a.kind !== "picker" && b.kind !== "picker") {
      equal = matches(a.text, b.text);
    }
    if (!equal) {
      result.differences.push(`item ${index}: the walk gives ${describe(a)}; the twin gives ${describe(b)}`);
      break; // the rest is shifted: the first difference is the one to read
    }
  }
  return result;
}

// The longest line of a twin text, cut at quotes and backslashes: what a tool answer that serves the text holds, whatever its JSON
// escaping. Its figures may be the synthetic Study's own, so they match any figure.
export function fragment(text: string): RegExp {
  const line = text.split(/["\\\n]/).reduce((longest, part) => (part.trim().length > longest.length ? part.trim() : longest), "");
  return new RegExp(line.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\d+(?:[.,]\d+)*/g, "\\d+(?:[.,]\\d+)*"));
}

function decoded(answer: string): string {
  return answer.replace(/\\u([0-9a-fA-F]{4})/g, (_, code: string) => String.fromCharCode(parseInt(code, 16)));
}

// The gaps a tool now serves: each must leave GAPS and be compared.
export function gapsServed(walk: Walk, gaps: TwinGap[]): string[] {
  return GAPS.filter((gap) => (gap.served
    ? gap.served(walk)
    : gaps.filter((each) => each.name === gap.name).some((each) => walk.answers.some((answer) => fragment(each.text).test(decoded(answer))))
  )).map((gap) => gap.name);
}
