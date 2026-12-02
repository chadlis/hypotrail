// The page model of the journey panel: where each part of a `journey/1` read goes on the one page, after the companion's
// lib/models/page.js at 4ef4925. A pure, self-contained function: the host's tests run this instance, and the document runs
// the same compiled factory (src/journey/html.ts injects it, as it injects the protocol), so the webview reads
// `Hypotrail.pageModel`. It decides placement only; every fact is the read's, every word the panel's copy or the core's text.
//
//   toPageModel(read, {stage, reviewer, lang, learningLayer}) -> { header, progress, current }
//
// T27 places the sticky region: the header's pills and the progress line. Later tickets add the blocks of the page.
export function pageModelFactory() {
  const STAGES = ["v0", "v1", "v2", "v3"];
  const arr = (value: unknown): any[] => (Array.isArray(value) ? value : []);
  const obj = (value: unknown): Record<string, any> => (value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, any> : {});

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
    };
  }

  return { toPageModel, STAGES };
}

export const pageModel = pageModelFactory();
