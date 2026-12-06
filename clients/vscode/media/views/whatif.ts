// The saved regression replay, from the pinned companion at 4ef4925: the residual explorer of its What if? view
// (media/views/figures.js `residualExplorer`) above the sandbox of media/views/whatif.js (`renderRegression`, `render`).
((HT) => {
  'use strict';

  const el = (...args: any[]) => HT.el(...args);
  const C = () => HT.copy.whatif;
  const R = () => HT.copy.whatif.regression;
  const F = () => HT.copy.figures;
  const L = () => HT.copy.lesson;
  // A catalog template filled by its parameters' names.
  const fill = (text: any, values: Record<string, string>) => text.template.replace(/\{(\w+)\}/g, (_: string, key: string) => values[key]);
  const numbers = (value: any): value is number[] => Array.isArray(value) && value.length > 0 && value.every(Number.isFinite);
  const ok = (value: any): value is number => typeof value === 'number' && Number.isFinite(value);
  const arr = (value: any): any[] => (Array.isArray(value) ? value : []);
  const cap = (text: string) => (text ? text.charAt(0).toUpperCase() + text.slice(1) : text);

  // The companion lists the drawer once model choice holds its registered Comparisons, not while they are being run.
  function available(snapshot: any) {
    return snapshot?.steps?.list?.some((step: any) => step.step === 'model_choice'
      && Array.isArray(step.results) && step.results.length > 0) === true;
  }

  function quantile(sorted: number[], fraction: number) {
    const position = fraction * (sorted.length - 1);
    const lower = Math.floor(position);
    return sorted[lower] + (sorted[Math.ceil(position)] - sorted[lower]) * (position - lower);
  }

  const VARIANT_SLOTS = ['fit.variant', 'fit.variant:2', 'fit.variant:3'];
  let variants: any[] = [];

  // The slot of a Configuration: the reference and the linear model by name, a variant by the read's ledger.
  function slotOf(configuration: string) {
    if (configuration === 'mean_baseline') return 'fit.baseline';
    if (configuration === 'linear') return 'fit.linear';
    return variants.find((item: any) => item?.configuration === configuration)?.slot ?? null;
  }

  const ordered = () => VARIANT_SLOTS.map((each) => variants.find((entry: any) => entry?.slot === each));

  // A family variant is named by its slot and its family, as the twin's "second variant model (Explainable Boosting
  // Machine)"; another variant by the junior's short label, as its "ridge variant".
  function name(model: any) {
    const r = R();
    const slot = slotOf(model.configuration);
    if (slot === 'fit.baseline' || slot === 'fit.linear') return r.fits[slot];
    const item = variants.find((entry: any) => entry?.slot === slot);
    if (item?.kind === 'family' && r.families[item.family]) {
      return fill(r.familyFit, { name: r.fits[slot] ?? r.variantFit, family: r.families[item.family] });
    }
    return (slot && HT.copy.junior?.variantLabel?.(slot, ordered())) || (slot && r.fits[slot]) || r.variantFit;
  }

  // The explorer names a model as the old view's `label`: a variant by its short name, as the twin's "EBM variant", else the
  // evidence's name of its fit.
  function label(model: any) {
    const slot = slotOf(model.configuration);
    return (slot && HT.copy.junior?.variantLabel?.(slot, ordered())) || (slot && HT.copy.evidence.fits[slot]) || model.configuration;
  }

  const signed = (ctx: any, value: number) => `${value > 0 ? '+' : ''}${ctx.format.number(value, 'f2')}`;

  // --- the residual explorer ------------------------------------------------------------------

  /** The frame of the figures under it (which rows, and whether they served to choose). */
  function block(frame: string, nodes: any[]) {
    const list = nodes.filter(Boolean);
    if (!list.length) return null;
    return el('div', { className: 'ht-figblock', 'data-figure-frame': frame }, [
      el('p', { className: 'ht-frame', 'data-frame': frame }, [el('strong', { text: F().frames[frame] || '' })]),
      ...list]);
  }

  function residualFigures(ctx: any, fit: any, observed: number[], suffix: string) {
    const c = F().residuals;
    const model = label(fit);
    const f2 = (value: number) => ctx.format.number(value, 'f2');
    const out: any[] = [];
    const scatter = fit.scatter || {};
    const points = arr(scatter.points).filter((point: any) => ok(point?.prediction) && ok(point?.observed));
    if (points.length) {
      const box = el('div', { 'data-figure': 'observed-predicted', 'data-model': fit.configuration });
      const all = points.flatMap((point: any) => [point.prediction, point.observed]);
      const lo = Math.floor(Math.min(...all));
      const hi = Math.ceil(Math.max(...all));
      const ticks = [lo, Math.round((lo + hi) / 2), hi].map((value) => ({ value, text: ctx.format.number(value, 'int') }));
      ctx.components.curve(box, { title: fill(c.scatterTitle, { model }), xDomain: [lo, hi], yDomain: [lo, hi], xTicks: ticks, yTicks: ticks,
        xLabel: c.x, yLabel: c.y, diagonal: { label: c.diagonal, at: 0.8 }, joined: false,
        points: points.map((point: any) => ({ x: point.prediction, y: point.observed, label: '' })),
        columns: [{ key: 'x', label: c.x }, { key: 'y', label: c.y }],
        rows: points.map((point: any) => ({ x: f2(point.prediction), y: f2(point.observed) })) });
      if (ok(scatter.n_shown) && ok(scatter.n_rows)) {
        box.append(el('p', { className: 'ht-faint', text: fill(c.sample, { shown: ctx.format.number(scatter.n_shown, 'int'),
          n: ctx.format.number(scatter.n_rows, 'int') }) }));
      }
      out.push(box);
    }
    const residuals = observed.map((value, index) => value - fit.predicted[index]);
    const mean = residuals.reduce((sum, value) => sum + value, 0) / residuals.length;
    if (ok(mean)) out.push(el('p', { 'data-bias': fit.configuration, text: fill(c.bias, { model, value: `${signed(ctx, mean)}${suffix}` }) }));
    // The numeric columns, cut into ranges, before the categories: a curve shows along a range. The old explorer also put first
    // the columns its linear checks flagged, read from its trials data; the old What if tab never loaded that data, so its
    // charts follow this order alone (the twin's What if view, reference-en 14-model_choice-pause@whatif).
    const columns = [...arr(fit.by_feature)].sort((a: any, b: any) => Number(b?.binned === true) - Number(a?.binned === true))
      .filter((feature: any) => arr(feature?.groups).length > 1).slice(0, 6);
    for (const feature of columns) {
      const box = el('div', { 'data-figure': 'residual-by-feature', 'data-column': feature.column });
      ctx.components.dotScale(box, { title: fill(c.byFeature, { column: feature.column, model }), zero: true,
        rows: feature.groups.map((group: any) => {
          // A group under the small-count bound comes with its count only: no point and no value.
          const point = ok(group.mean_residual) ? group.mean_residual : null;
          return { label: group.value, point, low: null, high: null, pointText: point === null ? '' : `${signed(ctx, point)}${suffix}`,
            intervalText: '' };
        }),
        concl: c.bend, kind: 'generic' });
      out.push(box);
    }
    return out;
  }

  function largestTable(ctx: any, fit: any) {
    const c = F().whatif;
    const columns = c.largestColumns;
    const title = fill(c.largestTitle, { model: label(fit) });
    const rows = arr(fit.largest);
    const names = Object.keys(rows[0].values || {});
    const f2 = (value: any) => (ok(value) ? ctx.format.number(value, 'f2') : '');
    const table = el('table', { className: 'ht-largest', 'data-largest': String(rows.length) }, [
      el('caption', { text: title }),
      el('thead', {}, [el('tr', {}, [columns.row, columns.observed, columns.predicted, columns.residual, ...names]
        .map((heading) => el('th', { scope: 'col', text: heading })))]),
      // The residual is the observed value minus the saved prediction, as the summary's figures: no record holds it, so it
      // is written, not cited as the old view cited its diagnostics.
      el('tbody', {}, rows.map((row: any) => el('tr', {}, [el('td', { className: 'ht-mono', text: String(row.row_key ?? '') }),
        el('td', { text: f2(row.observed) }), el('td', { text: f2(row.prediction) }),
        el('td', { text: ok(row.residual) ? signed(ctx, row.residual) : '' }),
        ...names.map((key) => el('td', { text: row.values?.[key] ?? '' }))]))),
    ]);
    return el('div', { className: 'ht-scrollx', 'data-scroll-ok': true, tabindex: '0', role: 'region', 'aria-label': title }, [table]);
  }

  function explorer(ctx: any, fits: any[], observed: number[], suffix: string) {
    const c = F().whatif;
    const diagnosed = fits.filter((fit) => fit.configuration !== 'mean_baseline' && fit.scatter);
    if (!diagnosed.length) return [el('p', { className: 'muted', 'data-no-diagnostics': true, text: c.noDiagnostics })];
    const stored = ctx.ui.get('whatif')?.explorer;
    const selected = Number.isSafeInteger(stored) && stored >= 0 && stored < diagnosed.length ? stored : 0;
    const fit = diagnosed[selected];
    const picker = el('fieldset', { className: 'ht-wi-models', 'data-tab-configuration': true }, [el('legend', { text: c.configuration }),
      ...diagnosed.map((entry: any, index: number) => el('label', { className: 'ht-ev-radio' }, [
        el('input', { type: 'radio', name: 'ht-tab-fit', value: String(index), checked: index === selected,
          onchange: () => { ctx.ui.set('whatif', { ...(ctx.ui.get('whatif') || {}), explorer: index }); ctx.rerender(); } }),
        cap(label(entry))]))]);
    const out = [el('h2', { text: c.residualTitle }), picker, block('development', residualFigures(ctx, fit, observed, suffix))];
    if (!arr(fit.by_feature).some((feature: any) => /year/i.test(String(feature?.column)))) {
      out.push(el('p', { className: 'ht-faint', 'data-no-chart': 'model_year', text: c.byYearMissing }));
    }
    if (arr(fit.largest).length) out.push(block('development', [largestTable(ctx, fit)]));
    return out;
  }

  // --- the sandbox ----------------------------------------------------------------------------

  function intervalRow(fit: any, values: any, number: (value: number) => string, unit: string) {
    const point = Number.isFinite(values?.point) ? values.point : null;
    const bounded = Number.isFinite(values?.low) && Number.isFinite(values?.high) && values.low <= values.high;
    return {
      label: name(fit), tone: fit.configuration === 'mean_baseline' ? 'baseline' : null,
      point, low: bounded ? values.low : null, high: bounded ? values.high : null,
      pointText: point === null ? '' : `${number(point)}${unit}`,
      intervalText: bounded ? `[${number(values.low)}, ${number(values.high)}]` : '',
    };
  }

  function errorComparison(ctx: any, fits: any[], count: number, unit: string) {
    const fmt = (value: number, format = 'f2') => ctx.format.number(value, format);
    const heading = fill(R().errorTitle, { description: R().validationRows, n: fmt(count, 'int') });
    const box = el('section', { className: 'card ht-wi-errors', 'aria-labelledby': 'ht-wi-err-h', 'data-errors': true }, [
      el('h3', { id: 'ht-wi-err-h', text: heading }),
    ]);
    ctx.components.intervalRows(box, {
      title: R().maeTitle, zero: false,
      rows: fits.map((fit) => intervalRow(fit, fit.comparison?.mae, fmt, unit)),
    });
    const baseline = fits.find((fit) => fit.configuration === 'mean_baseline');
    const candidate = fits.find((fit) => fit.comparison?.difference);
    const comparison = candidate?.comparison;
    if (baseline && comparison) {
      const row = intervalRow(candidate, comparison.difference, (value: number) => signed(ctx, value), unit);
      if (row.point !== null && row.low !== null && row.high !== null) {
        row.label = fill(R().differenceRow, { candidate: name(candidate), reference: name(baseline) });
        ctx.components.intervalRows(box, { title: R().differenceTitle, zero: true, rows: [row] });
        const includesZero = row.low <= 0 && row.high >= 0;
        box.append(el('p', { 'data-delta-sentence': includesZero ? 'includes_zero' : 'one_side',
          text: includesZero ? C().common.includesZero : C().common.oneSide }));
      }
    }
    const bootstrap = comparison ?? fits.find((fit) => fit.comparison?.id)?.comparison;
    if (Number.isSafeInteger(bootstrap?.replicates) && Number.isFinite(bootstrap?.level)) {
      const level = fmt(bootstrap.level, 'pct1').replace('.0%', '%');
      box.append(el('p', { className: 'muted', 'data-bootstrap': true,
        text: fill(C().common.bootstrap, { replicates: fmt(bootstrap.replicates, 'int'), level }) }));
    }
    return box;
  }

  type BiasBar = { label: string; value: number; valueText: string; small: boolean; raw: number | null };
  let charts = 0;

  function centredBars(ctx: any, container: HTMLElement, { title, items }: { title: string; items: BiasBar[] }) {
    charts += 1;
    const id = `ht-hatch-bias-${charts}`;
    const W = 420; const LABEL = 70; const VALUE = 96; const ROW = 24;
    const plot = W - LABEL - VALUE;
    const top = Math.max(1e-12, ...items.map(i => Math.abs(i.value || 0)));
    const mid = LABEL + plot / 2;
    const x = (v: number) => mid + (Math.max(-top, Math.min(top, v || 0)) / top) * (plot / 2);
    const height = items.length * ROW + 18;
    const chart = ctx.svg('svg', { viewBox: `0 0 ${W} ${height}`, width: W, height, class: 'ht-chart ht-centred' }, [
      ctx.svg('defs', {}, [ctx.svg('pattern', { id, width: 6, height: 6, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' }, [
        ctx.svg('rect', { width: 6, height: 6, fill: 'surface' }),
        ctx.svg('line', { x1: 0, y1: 0, x2: 0, y2: 6, stroke: 'accent', 'stroke-width': 3 })])]),
      ...items.map((item, i) => {
        const y = i * ROW + 4;
        const x0 = Math.min(mid, x(item.value));
        return ctx.svg('g', { 'data-bar': item.label, 'data-small': item.small ? 'true' : null }, [
          ctx.svg('text', { x: LABEL - 6, y: y + 13, class: 'ht-label', 'text-anchor': 'end',
            text: item.small ? `${item.label} (${R().small})` : item.label }),
          ctx.svg('rect', { x: x0, y, height: ROW - 8, width: Math.max(1, Math.abs(x(item.value) - mid)),
            fill: item.small ? `url(#${id})` : 'accent', 'data-hatched': item.small ? 'true' : null }),
          ctx.svg('text', { x: W - VALUE + 6, y: y + 13, class: 'ht-value', text: item.valueText }),
        ]);
      }),
      ctx.svg('line', { x1: mid, x2: mid, y1: 0, y2: items.length * ROW + 4, stroke: 'fg', 'data-zero': true }),
      ctx.svg('text', { x: mid, y: items.length * ROW + 16, class: 'ht-muted-text', 'text-anchor': 'middle', 'aria-hidden': 'true',
        'data-literal': 'axis', text: '0' }),
    ]);
    // Lesson style (R30): the group predicted the most too low and the most too high.
    const concl = HT.copy.lesson.concl;
    const known = items.filter(i => i.raw !== null && i.raw !== undefined);
    const read = known.some(i => !i.small) ? known.filter(i => !i.small) : known;
    const hi = read.length ? read.reduce((a, b) => (b.value > a.value ? b : a)) : null;
    const lo = read.length ? read.reduce((a, b) => (b.value < a.value ? b : a)) : null;
    return ctx.components.figure(container, {
      title, chart,
      reading: { kind: 'points', concl: !hi || !lo ? null : hi !== lo ? concl.points(hi.label, HT.components.quote(hi.valueText), lo.label,
        HT.components.quote(lo.valueText)) : concl.one(hi.label, HT.components.quote(hi.valueText)), steps: HT.copy.lesson.whatifBias },
      columns: [{ key: 'label', label: '' }, { key: 'value', label: '' }, { key: 'small', label: '' }],
      rows: items.map(i => ({ label: i.label, value: i.valueText, small: i.small ? HT.copy.core.small : '' })),
    });
  }

  // The selected model's mean residual in each period band; a band under the small-count bound has its count only.
  function bias(ctx: any, bands: any, fit: any, display: (value: number) => string) {
    const groups = arr(bands?.groups);
    if (!groups.length || typeof bands.column !== 'string') return null;
    const items: BiasBar[] = groups.map((group: any) => {
      const mean = group.models?.[fit.configuration]?.mean_residual;
      const raw = group.small_count !== true && ok(mean) ? mean : null;
      return { label: String(group.value), raw, value: raw ?? 0, small: group.small_count === true,
        valueText: raw === null ? '' : `${raw > 0 ? '+' : ''}${display(raw)}` };
    });
    const section = el('section', { className: 'card ht-wi-bias', 'aria-labelledby': 'ht-wi-bias-h', 'data-bias': bands.column }, [
      el('h3', { id: 'ht-wi-bias-h' }, [fill(R().biasTitle, { column: bands.column }), el('span', { className: 'muted', text: ` · ${R().biasNote}` })]),
    ]);
    centredBars(ctx, section, { title: fill(R().biasChart, { column: bands.column, label: name(fit) }), items });
    if (items.every((item) => item.raw !== null && item.raw > 0)) {
      section.append(el('p', { 'data-bias-sign': 'positive', text: R().allPositive }));
    } else if (items.every((item) => item.raw !== null && item.raw < 0)) {
      section.append(el('p', { 'data-bias-sign': 'negative', text: R().allNegative }));
    }
    return section;
  }

  // The engine's draft and "Ask the agent to propose this" (a question copied for the chat, no write).
  function proposeArea(ctx: any, fit: any) {
    const common = C().common;
    const draft = fit.draft;
    const kids = !(fit.comparison?.id && draft?.proposable) ? [] : [
      el('div', { className: 'card ht-wi-draft', 'data-draft': fit.configuration }, [
        el('p', { className: 'title' }, [el('span', { className: 'ht-wi-label', text: common.draftOnly }), ' ', draft.note]),
        el('blockquote', { 'data-draft-restatement': true, text: draft.restatement }),
        el('p', { className: 'muted', text: draft.rationale }),
      ]),
      el('div', { className: 'ht-wi-propose' }, [
        HT.askButton(ctx, { kind: 'decision', id: 'model_choice' }, name(fit), {
          label: R().propose,
          attrs: { 'data-ask-propose': fit.configuration, 'aria-describedby': 'ht-wi-propose-hint' },
          question: fill(R().askProposeQuestion, { model: name(fit), slot: slotOf(fit.configuration) ?? fit.configuration }),
          direct: true,
        }),
        el('span', { id: 'ht-wi-propose-hint', className: 'muted', text: common.proposeHint }),
      ]),
    ];
    return el('section', { className: 'ht-wi-propose-area', 'data-propose-area': fit.configuration, 'aria-live': 'polite' }, kids);
  }

  function regression(ctx: any, model: any, fits: any[], display: (value: number) => string, suffix: string) {
    if (!fits.some((fit) => fit.comparison?.id)) return [el('p', { className: 'muted', 'data-no-evaluation': true, text: R().noEvaluation })];
    const stored = ctx.ui.get('whatif')?.model;
    const selected = Number.isSafeInteger(stored) && stored >= 0 && stored < fits.length ? stored : 0;
    const fit = fits[selected];
    const residuals = model.observed.map((value: number, index: number) => value - fit.predicted[index]).sort((a: number, b: number) => a - b);
    const summary = el('section', { className: 'card ht-wi-residuals', 'aria-labelledby': 'ht-wi-res-h', 'data-residuals': fit.configuration }, [
      el('h3', { id: 'ht-wi-res-h', text: R().residualSummary }),
    ]);
    const [min, q25, median, q75, max] = [0, 0.25, 0.5, 0.75, 1].map((level) => quantile(residuals, level));
    // As the old summary wrote them: the figures without their unit.
    const f2 = (value: number) => ctx.format.number(value, 'f2');
    ctx.components.boxplot(summary, { min, q25, median, q75, max,
      title: fill(R().residualTitle, { label: name(fit) }),
      texts: { min: f2(min), q25: f2(q25), median: f2(median), q75: f2(q75), max: f2(max) },
    });
    summary.append(el('p', { text: R().residualCaption }));
    return [
      el('fieldset', { className: 'card ht-wi-models', 'data-model-selector': true }, [
        el('legend', { text: R().modelTitle }),
        ...fits.map((entry: any, index: number) => el('label', { className: 'ht-ev-radio' }, [
          el('input', { type: 'radio', name: 'ht-wi-fit', value: String(index), checked: index === selected,
            onchange: () => { ctx.ui.set('whatif', { ...(ctx.ui.get('whatif') || {}), model: index }); ctx.rerender(); } }),
          name(entry),
        ])),
      ]),
      errorComparison(ctx, fits, model.observed.length, suffix),
      summary,
      bias(ctx, model.residuals_by, fit, display),
      proposeArea(ctx, fit),
    ];
  }

  // The notion of this view: the residual, with the selected model's quartiles.
  function residualNotion(ctx: any, model: any, fit: any) {
    const N = L().notions.residual;
    const residuals = model.observed.map((value: number, index: number) => value - fit.predicted[index]).sort((a: number, b: number) => a - b);
    const f2 = (value: number) => ctx.format.number(value, 'f2');
    return ctx.components.notion({ id: 'residual', term: N.term, tag: 'tool', definition: N.definition,
      here: N.here(f2(quantile(residuals, 0.5)), f2(quantile(residuals, 0.25)), f2(quantile(residuals, 0.75))),
      folds: [{ kind: 'why', body: N.why }, { kind: 'casse', body: N.casse }], keep: N.keep });
  }

  function body(ctx: any) {
    const banner = el('div', { className: 'ht-experiment ht-wi-banner', role: 'note', 'data-experiment': true }, [
      el('span', { className: 'ht-wi-icon', 'aria-hidden': 'true', text: '⚗' }),
      el('strong', { text: C().common.bannerStrong }),
      C().common.bannerRest,
    ]);
    const sandbox = (...kids: any[]) => el('div', { className: 'ht-whatif' }, [banner, ...kids]);
    const result = ctx.data('whatif');
    if (!ctx.fresh(result)) {
      ctx.want('whatif');
      if (ctx.error('whatif')) return [sandbox(
        el('p', { className: 'muted', text: C().common.loadError }),
        el('button', { type: 'button', className: 'secondary', 'data-retry-whatif': true, text: C().common.retry,
          onclick: () => { ctx.retry('whatif'); ctx.rerender(); } }),
      )];
      return [sandbox(el('p', { className: 'muted', text: C().common.reading }))];
    }
    const model = result.model;
    variants = Array.isArray(ctx.snapshot?.ledger?.variants?.items) ? ctx.snapshot.ledger.variants.items : [];
    if (model.partition !== 'dev' || !numbers(model.observed) || !Array.isArray(model.models)) {
      return [sandbox(el('p', { className: 'muted', 'data-no-evaluation': true, text: R().noEvaluation }))];
    }
    const valid = model.models.filter((fit: any) => typeof fit.configuration === 'string'
      && numbers(fit.predicted) && fit.predicted.length === model.observed.length);
    const fits = [...valid.filter((fit: any) => fit.configuration !== 'mean_baseline'),
      ...valid.filter((fit: any) => fit.configuration === 'mean_baseline')];
    const unit = typeof model.unit === 'string' ? model.unit : '';
    const suffix = unit ? ` ${unit}` : '';
    const display = (value: number) => `${ctx.format.number(value, 'f2')}${suffix}`;
    // Every chart of the sandbox is on development evidence that records nothing.
    const guide = { frame: L().frames.sandbox, rows: L().rowsOf(ctx.format.number(model.observed.length, 'int')) };
    const parts = HT.components.withGuide(guide, () => regression(ctx, model, fits, display, suffix));
    const stored = ctx.ui.get('whatif')?.model;
    const shown = fits[Number.isSafeInteger(stored) && stored >= 0 && stored < fits.length ? stored : 0];
    return [
      ...explorer(ctx, fits, model.observed, suffix),
      sandbox(el('div', { className: 'ht-wi-body', 'data-whatif': 'regression' }, parts),
        shown ? ctx.components.notions([residualNotion(ctx, model, shown)], { 'data-whatif-notions': true }) : null),
    ];
  }

  HT.parts = HT.parts || {};
  HT.parts.whatif = { available, body };
})(Hypotrail);
