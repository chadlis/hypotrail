// The page model of the journey panel: where each part of a `journey/1` read goes on the one page, after the companion's
// lib/models/page.js at 4ef4925. A pure, self-contained function: the host's tests run this instance, and the document runs
// the same compiled factory (src/journey/html.ts injects it, as it injects the protocol), so the webview reads
// `Hypotrail.pageModel`. It decides placement only; every fact is the read's, every word the panel's copy or the core's text.
//
//   toPageModel(read, {stage, reviewer, lang, learningLayer}) -> { header, progress, current, todo, since, now, stepCards,
//     caseBrief, variants }
//
// T27 places the sticky region: the header's pills and the progress line; T28 "To handle" and "Since your last visit"; T29
// Now and the step cards, in the form the companion's lib/models/summary.js gave them (camelCase keys). Later tickets add the
// other blocks of the page.
//
// The panel reads these fields from the T19d contract and the companion's legacy item shapes:
//   todo:  {kind: "execution", runs: [{execution_id, activity, state: "interrupted" | "suspected" | "late"}]}
//          {kind: "sources" | "integrity", limit: {id, text}}
//          {kind: "deliverables", artifacts: [{name: "report" | "notebook", status: "stale" | "failed", write_sequence, message}]}
//   since: [{write_sequence, kind, text, from_panel?}], the changes after the panel's previous read, the core's texts.
//   todo reopened: {kind: "reopened", decisions: [{step, n, name, text}]}
export function pageModelFactory() {
  const STAGES = ["v0", "v1", "v2", "v3"];
  const arr = (value: unknown): any[] => (Array.isArray(value) ? value : []);
  const TODO_KINDS = ["execution", "sources", "integrity", "deliverables", "reopened"];
  // FALLBACK ONLY, for the title of an interrupted run (which has no result yet): the companion's approximate table of its
  // plan activities.
  const FALLBACK_STEP_OF_ACTIVITY: Record<string, string> = {
    split: "split", "eda.quality": "structural_eda", "eda.target_rate": "train_eda", "eda.target_summary": "train_eda",
    "eda.special_values": "train_eda", "fit.baseline": "models", "fit.logistic": "models", "fit.linear": "models",
    "fit.variant": "model_variant", "policy.evaluation": "policy", "evaluate.regression": "model_choice",
    "final_test.evaluation": "final_test", "diag.final_test": "final_test",
  };
  const FALLBACK_STRUCTURAL_EDA = ["eda.distribution", "eda.correlation"];
  const activityOf = (slot: unknown): string => String(slot || "").split(":")[0];
  const obj = (value: unknown): Record<string, any> => (value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, any> : {});

  // The approximate plan step of a slot or an activity, or null when the plan has none (FALLBACK ONLY).
  function stepOf(slot: unknown, planIds: string[]): string | null {
    const activity = activityOf(slot);
    const has = (id: string) => planIds.includes(id);
    const direct = FALLBACK_STEP_OF_ACTIVITY[activity];
    if (direct && has(direct)) return direct;
    if (activity.startsWith("eda.")) {
      if (FALLBACK_STRUCTURAL_EDA.includes(activity) && has("structural_eda")) return "structural_eda";
      if (has("train_eda")) return "train_eda";
    }
    if ((activity.startsWith("fit.") || activity.startsWith("diag.")) && has("models")) return "models";
    if (activity === "evaluate.regression" && has("models")) return "models";
    return null;
  }

  // --- the step cards (the companion's lib/models/summary.js, `cardOf` and `questionOf`) ---------------------------------

  const CARD_STATES = ["upcoming", "current", "done"];
  const QUESTION_STATUSES = ["answered", "stale", "pending", "no_chart", "integrity_failed"];
  const EVIDENCE_FRAMES = ["none", "structure", "development", "final", "illustration"];
  const WHO = ["you", "automatic", "delegated"];
  const text = (value: unknown): string | null => (typeof value === "string" && value.trim() ? value : null);
  const str = (value: unknown): string => (typeof value === "string" ? value : "");
  const strOrNull = (value: unknown): string | null => (typeof value === "string" ? value : null);
  const int = (value: unknown): number | null => (Number.isSafeInteger(value) ? value as number : null);
  const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
  const plain = (value: unknown): Record<string, any> | null => (value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, any> : null);
  // Chart data and picture data are the core's objects, drawn as they are: copied as JSON, so a value reaches the drawing as data only.
  const json = (value: unknown): any => (value === null || value === undefined ? null : JSON.parse(JSON.stringify(value)));

  function readingOf(raw: unknown) {
    const r = plain(raw);
    if (!r) return null;
    const words = (value: unknown) => typeof value === "string" ? text(value) : Array.isArray(value) ? value : null;
    const out = { see: words(r.see), conclude: words(r.conclude), cannot: words(r.cannot) };
    return out.see || out.conclude || out.cannot ? out : null;
  }

  function questionOf(q: Record<string, any>, i: number) {
    const src = obj(q.source);
    const frame = obj(q.frame);
    const v = plain(q.verdict);
    return {
      id: str(q.id), n: int(q.n) || i + 1, text: text(q.text) || "",
      source: { kind: strOrNull(src.kind), slot: strOrNull(src.slot), key: strOrNull(src.key) },
      chart: strOrNull(q.chart), chartData: plain(q.chart_data) ? json(q.chart_data) : null,
      otherCharts: arr(q.other_charts).filter((o) => o && typeof o === "object").map((o) => ({
        slot: strOrNull(o.slot), chart: strOrNull(o.chart), resultId: strOrNull(o.result_id), resultRevision: int(o.result_revision), status: strOrNull(o.status),
      })),
      frame: { evidence: EVIDENCE_FRAMES.includes(frame.evidence) ? frame.evidence : "none", rows: joined(frame.rows) },
      status: QUESTION_STATUSES.includes(q.status) ? q.status : "pending",
      resultId: strOrNull(q.result_id), resultRevision: int(q.result_revision),
      reading: readingOf(q.reading),
      cites: arr(q.cites).filter((c) => c && typeof c === "object").map((c) => ({
        name: str(c.name), resultId: strOrNull(c.result_id), path: str(c.path),
        value: typeof c.value === "number" || typeof c.value === "string" ? c.value : null, text: str(c.text),
      })),
      verdict: v ? { label: text(v.label) || "", met: v.met === true, value: num(v.value), bound: num(v.bound), resultId: strOrNull(v.result_id), path: str(v.path) } : null,
      folds: { how: text(obj(q.folds).how), trap: text(obj(q.folds).trap) },
    };
  }

  function cardOf(c: Record<string, any>) {
    const pic = obj(c.picture);
    const d = plain(c.decision);
    return {
      step: str(c.step), n: int(c.n), name: text(c.name) || str(c.step), short: text(c.short) || text(c.name) || str(c.step),
      moment: text(c.moment), state: CARD_STATES.includes(c.state) ? c.state : "upcoming",
      picture: plain(c.picture) ? { kind: strOrNull(pic.kind), caption: joined(pic.caption), more: joined(pic.more), illustrative: pic.illustrative === true, data: plain(pic.data) ? json(pic.data) : null } : null,
      prepares: text(c.prepares),
      questions: arr(c.questions).filter((q) => q && typeof q === "object" && typeof q.id === "string").map(questionOf),
      noChart: text(c.no_chart), limit: text(c.limit), next: text(c.next),
      decision: d ? { decisionId: strOrNull(d.decision_id), words: text(d.words), basis: strOrNull(d.basis), who: WHO.includes(d.who) ? d.who : null } : null,
    };
  }

  // The read's step cards (`cards`, step-cards/1) in the companion's form, keyed by language; null without cards.
  function stepCardsOf(read: Record<string, any>) {
    const cards = plain(read.cards);
    if (!cards || !Array.isArray(cards.steps)) return null;
    const steps = cards.steps.filter((c: any) => c && typeof c === "object" && typeof c.step === "string").map(cardOf);
    const current = steps.find((c: any) => c.n === cards.current) || null;
    return { en: { current: current ? current.step : null, total: int(cards.total) || steps.length, steps } };
  }

  // --- Now ------------------------------------------------------------------------------------------

  // The kind of Now, in the companion's words (lib/models/page.js `nowKind`), from the read's pause.
  const NOW_KINDS: Record<string, string> = { decision: "proposal", choice: "choice", running: "run", blocked: "blocked", complete: "done" };

  // A text of the read for the person: a string, or cited segments joined.
  const joined = (value: unknown): string | null => (typeof value === "string" ? value
    : Array.isArray(value) ? value.map((segment) => (typeof segment === "string" ? segment : str(obj(segment).text))).join("") : null);

  function briefOf(value: unknown) {
    const brief = plain(value);
    if (!brief) return null;
    const source = obj(brief.source);
    const notes = (block: unknown) => Object.values(obj(block)).map(joined).filter(Boolean).join("\n\n");
    const links = obj(brief.links);
    return { en: {
      source: { text: joined(source.text), fictitious: source.fictitious === true },
      problem: joined(brief.problem), decision: joined(brief.decision),
      objective: joined(brief.objective), production: joined(brief.production),
      currentMethodError: plain(brief.current_method_error), targetError: plain(brief.target_error),
      data_provenance: notes(brief.data_provenance),
      users_and_cost_of_error: notes(brief.users_and_cost_of_error),
      out_of_scope_and_risks: notes(brief.out_of_scope_and_risks),
      links: [joined(links.conclusion), joined(links.error_measure), joined(links.prediction_moment)].filter(Boolean),
    } };
  }

  function nowOf(read: Record<string, any>, current: string | null) {
    const pause = obj(read.pause);
    const steps = obj(read.steps);
    const plan = arr(steps.list);
    const step = current ?? (typeof obj(pause.position).step_id === "string" ? pause.position.step_id : null);
    const work = obj(obj(steps.current).work);
    const kind = arr(work.commands).length ? "run"
      : pause.kind === "action" ? (step === "discover_data" ? "data_card" : "question")
        : NOW_KINDS[pause.kind] ?? (step ? "question" : "done");
    const stepRow = plan.find((each) => each.step === step) || null;
    const asked = kind === "run" || kind === "blocked" || kind === "done" ? null : joined(pause.question);
    // A decision pause asks its closed question after the restatement (spec 4.1): "The chat waits for" shows that question,
    // the last paragraph of the pause's question, as the companion showed `next_action.question`.
    const question = asked === null ? null : kind === "proposal" ? asked.split(/\n\n/).pop() ?? asked : asked;
    const offered = arr(pause.options).length ? arr(pause.options) : arr(pause.choice_options);
    const options = question === null ? [] : offered.filter((o) => o && typeof o.label === "string").map((o) => ({ id: str(o.id), label: o.label }));
    return {
      kind, step, title: stepRow ? stepRow.title : null, first: false,
      question: question === null ? null : { text: question, lang: "en" }, options, optionsLang: "en", optionsNote: null,
      // The exploration's pause note (copy/stepcard.js `pause`): the companion's `next_action.kind` "read_exploration".
      readExploration: step === "train_eda" && pause.kind === "action",
      // "What your answer will change" (NOW-9): a proposal's effects, read when the fold opens.
      effects: kind === "proposal" ? { proposalId: str(pause.id), decisionId: step } : null,
      limit: null, next: null, finalTest: step === "final_test",
    };
  }

  // --- the header -------------------------------------------------------------------------------

  // The final-test pill (C-1, G-7): `sealed`, `opened` (once), `changed` (after the opening) or `absent`.
  function sealOf(read: Record<string, any>) {
    const final = obj(obj(read.pills).final_test);
    const kind = ["sealed", "opened", "changed", "absent"].includes(final.state) ? final.state : null;
    if (!kind) return null;
    return {
      kind, rows: Number.isSafeInteger(final.rows) ? final.rows : null, changedAfter: arr(final.changed_after),
      openingTime: typeof final.opened_at === "string" ? final.opened_at : null,
      exposures: Number.isSafeInteger(final.exposures) ? final.exposures : null, demo: false,
    };
  }

  // The defensibility pill (PG-6): the core's state, its count and limits when the read gives them, and its checklist.
  // Without a count, the points still to do are counted.
  function defensibilityOf(read: Record<string, any>) {
    const defensible = obj(obj(read.pills).defensible);
    const checklist = arr(defensible.points).map((point) => ({ id: String(point.id), done: point.done === true }));
    const items = arr(defensible.items).map((item) => ({ id: String(item.id), severity: item.severity ?? null, text: typeof item.text === "string" ? item.text : null }));
    const kind = ["pending", "warn", "limits"].includes(defensible.state) ? defensible.state : "fallback";
    const count = Number.isSafeInteger(defensible.count) ? defensible.count : checklist.filter((point) => !point.done).length;
    return { kind, count, items, checklist, fallback: kind === "fallback" };
  }

  // --- progress ---------------------------------------------------------------------------------

  // The moments in plan order; a step no moment lists joins the moment of the step before it.
  function momentsOf(read: Record<string, any>) {
    const steps = obj(read.steps);
    const plan = arr(steps.list);
    const moments = arr(steps.moments).map((moment) => ({ id: String(moment.id), title: String(moment.title ?? ""), steps: [] as string[] }));
    const owner: Record<string, string> = {};
    for (const moment of arr(steps.moments)) for (const id of arr(moment.steps)) owner[id] = moment.id;
    let last = moments.length ? moments[0].id : "all";
    if (!moments.length) moments.push({ id: "all", title: "", steps: [] });
    for (const step of plan) {
      const id = owner[step.step] || last;
      last = id;
      const moment = moments.find((each) => each.id === id) || moments[moments.length - 1];
      moment.steps.push(step.step);
    }
    return moments.filter((moment) => moment.steps.length);
  }

  function progressOf(read: Record<string, any>, moments: { id: string; title: string; steps: string[] }[], current: string | null) {
    const plan = arr(obj(read.steps).list);
    const groups = moments.map((moment) => ({
      moment: moment.id, title: moment.title, segments: moment.steps.map((id) => {
        const step = plan.find((each) => each.step === id) || {};
        return { step: id, short: typeof step.short === "string" ? step.short : null, state: id === current ? "current" : step.state === "done" ? "done" : "todo" };
      }),
    }));
    if (!current) return { mode: "done", groups, index: plan.length, total: plan.length };
    const index = plan.findIndex((step) => step.step === current) + 1;
    const moment = moments.find((each) => each.steps.includes(current));
    return { mode: "steps", groups, index, total: plan.length, moment: moment ? moment.id : null, momentTitle: moment ? moment.title : "" };
  }

  // --- To handle -------------------------------------------------------------------------------------

  // "To handle" (C-2): only what blocks, each item of the read's `todo` by its kind, in the companion's order: an interrupted
  // or late run, changed sources, a result that failed its integrity check, stale deliverables, then reopened Decisions. An item of a kind
  // the panel does not know is not drawn.
  function todoOf(read: Record<string, any>) {
    const items: Record<string, any>[] = [];
    const todo = arr(read.todo).filter((item) => TODO_KINDS.includes(obj(item).kind));
    const runs = todo.filter((item) => item.kind === "execution").flatMap((item) => arr(item.runs).length ? arr(item.runs) : [item]).map((run) => ({
      executionId: String(run.execution_id ?? run.executionId ?? ""), activity: String(run.activity ?? ""),
      step: typeof run.step === "string" ? run.step : null, text: typeof run.text === "string" ? run.text : null,
      state: run.state === "late" ? "late" : run.state === "suspected" ? "suspected" : "interrupted",
    }));
    if (runs.length) items.push({ kind: "execution", anchor: "todo:execution", runs });
    for (const kind of ["sources", "integrity"]) {
      const item = todo.find((each) => each.kind === kind);
      if (item) items.push({ kind, anchor: `todo:${kind}`, limit: { id: String(obj(item.limit).id ?? (kind === "sources" ? "sources_changed" : "result_integrity")), text: obj(item.limit).text ?? null } });
    }
    const deliverables = todo.filter((item) => item.kind === "deliverables");
    const artifacts = deliverables.flatMap((item) => arr(item.artifacts)).filter((artifact) => artifact.name === "report" || artifact.name === "notebook")
      .map((artifact) => ({ name: artifact.name, status: artifact.status === "failed" ? "failed" : "stale", revision: Number.isSafeInteger(artifact.write_sequence) ? artifact.write_sequence : null,
        juniorMessage: typeof artifact.message === "string" ? artifact.message : "" }));
    if (artifacts.length) {
      // "Regenerate" is a wave-5 control (spec 5.7): in wave 4 the item says "Ask for it in the chat.".
      items.push({ kind: "deliverables", anchor: "todo:deliverables", artifacts, status: artifacts.some((artifact) => artifact.status === "failed") ? "failed" : "stale", regenerate: false });
    }
    const reopened = todo.find((item) => item.kind === "reopened");
    const decisions = arr(reopened?.decisions).map(obj).filter((decision) =>
      typeof decision.step === "string" && Number.isSafeInteger(decision.n) &&
      typeof decision.name === "string" && typeof decision.text === "string" && decision.text.length > 0);
    if (decisions.length) items.push({ kind: "reopened", anchor: "todo:reopened", decisions });
    return items;
  }

  // The step that waits for the person: the read's current step, null at the end.
  function currentStepId(read: Record<string, any>): string | null {
    const current = obj(obj(read.steps).current);
    return typeof current.step === "string" ? current.step : null;
  }

  // The path's mark of a step: a done step that came back, waits on a held condition or was delegated shows it.
  function stateOf(row: Record<string, any>, card: Record<string, any> | undefined) {
    // While Models runs without a pause, Now stays on the Exploration card (D-634), and the path keeps Models to come.
    if (row.state === "upcoming" || (row.state === "current" && card?.state === "upcoming")) return "later";
    if (row.state !== "done") return row.state;
    if (row.reopened) return "again";
    if (arr(row.holds).length) return "held";
    return obj(row.decision).basis === "delegated" ? "delegated" : "done";
  }

  function pathOf(read: Record<string, any>, moments: { id: string; title: string; steps: string[] }[]) {
    const rows = new Map(arr(obj(read.steps).list).map((row) => [row.step, row]));
    const lines = arr(obj(read.ledger).lines);
    const records = obj(read.path_records);
    const cards = new Map(arr(obj(read.cards).steps).map((card) => [card.step, card]));
    return {
      phases: moments.map((moment) => ({
        moment: moment.id, title: moment.title,
        steps: moment.steps.map((id) => {
          const row = obj(rows.get(id));
          const decision = row.decision;
          const recorded = obj(records[id]);
          return {
            id, title: row.title ?? row.name,
            state: stateOf(row, cards.get(id)),
            holds: arr(row.holds),
            value: row.value_words,
            decision: decision ? { ...obj(recorded.decision), level: decision.level } : null,
            results: arr(recorded.results),
          };
        }),
      })),
      ledger: lines.length ? {
        finalTest: lines.find((line) => line.id === "final_test"),
        targetLooks: lines.find((line) => line.id === "target_looks"),
        configurations: lines.find((line) => line.id === "configurations"),
      } : null,
    };
  }

  function toPageModel(read: unknown, options: { stage?: string; reviewer?: boolean; lang?: string; learningLayer?: boolean } = {}) {
    const s = obj(read);
    const opts = {
      stage: STAGES.includes(options.stage ?? "") ? options.stage as string : "v0", reviewer: options.reviewer === true,
      lang: "en", learningLayer: options.learningLayer !== false,
    };
    const moments = momentsOf(s);
    const current = currentStepId(s);
    // While Models runs without a pause, the core keeps the visible card on Train EDA.
    const shown = arr(obj(s.steps).list).find((step) => step.n === obj(s.cards).current)?.step;
    const progressStep = current === null ? null : shown ?? current;
    return {
      stage: opts.stage, lang: opts.lang, reviewer: opts.reviewer,
      header: { study: typeof s.study === "string" ? s.study : "", seal: sealOf(s), defensibility: defensibilityOf(s), automation: null, reviewer: opts.reviewer, skew: null },
      progress: progressOf(s, moments, progressStep),
      current, path: pathOf(s, moments),
      todo: todoOf(s),
      now: nowOf(s, progressStep),
      stepCards: stepCardsOf(s),
      caseBrief: briefOf(s.brief),
      // The variant budget (copy/stepcard.js `budget`): the read's ledger, when it counts the variants.
      variants: plain(obj(s.ledger).variants) && Number.isSafeInteger(s.ledger.variants.used) && Number.isSafeInteger(s.ledger.variants.max)
        ? { used: s.ledger.variants.used, max: s.ledger.variants.max } : null,
      // "Since your last visit" (C-2) only when the read lists a write since the panel's previous read.
      since: STAGES.indexOf(opts.stage) >= 1 && arr(s.since).length > 0,
    };
  }

  return { toPageModel, stepOf, STAGES };
}

export const pageModel = pageModelFactory();
