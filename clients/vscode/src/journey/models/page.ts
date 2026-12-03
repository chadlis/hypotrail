// The page model of the journey panel: where each part of a `journey/1` read goes on the one page, after the companion's
// lib/models/page.js at 4ef4925. A pure, self-contained function: the host's tests run this instance, and the document runs
// the same compiled factory (src/journey/html.ts injects it, as it injects the protocol), so the webview reads
// `Hypotrail.pageModel`. It decides placement only; every fact is the read's, every word the panel's copy or the core's text.
//
//   toPageModel(read, {stage, reviewer, lang, learningLayer}) -> { header, progress, current, todo, since }
//
// T27 places the sticky region: the header's pills and the progress line; T28 "To handle" and "Since your last visit".
// Later tickets add the other blocks of the page.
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
      current,
      todo: todoOf(s),
      // An ordinary read needs a change. On a later-day resumption the same fold also carries the recap.
      since: STAGES.indexOf(opts.stage) >= 1 && (arr(s.since).length > 0 || (s.resumed === true && typeof obj(s.steps).recap === "string")),
    };
  }

  return { toPageModel, stepOf, STAGES };
}

export const pageModel = pageModelFactory();
