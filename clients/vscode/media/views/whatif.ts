// The saved regression replay, from the pinned companion at 4ef4925 (media/views/whatif.js).
((HT) => {
  'use strict';

  const el = (...args: any[]) => HT.el(...args);
  const C = () => HT.copy.whatif;
  const R = () => HT.copy.whatif.regression;
  // A catalog template filled by its parameters' names.
  const fill = (text: any, values: Record<string, string>) => text.template.replace(/\{(\w+)\}/g, (_: string, key: string) => values[key]);
  const numbers = (value: any): value is number[] => Array.isArray(value) && value.length > 0 && value.every(Number.isFinite);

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
    const ordered = VARIANT_SLOTS.map((each) => variants.find((entry: any) => entry?.slot === each));
    return (slot && HT.copy.junior?.variantLabel?.(slot, ordered)) || (slot && r.fits[slot]) || r.variantFit;
  }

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
      const sign = (value: number) => `${value > 0 ? '+' : ''}${fmt(value)}`;
      const row = intervalRow(candidate, comparison.difference, sign, unit);
      if (row.point !== null && row.low !== null && row.high !== null) {
        row.label = fill(R().differenceRow, { candidate: name(candidate), reference: name(baseline) });
        const paired = el('div', { 'data-paired-mae': true });
        ctx.components.intervalRows(paired, { title: R().differenceTitle, zero: true, rows: [row] });
        const includesZero = row.low <= 0 && row.high >= 0;
        paired.append(el('p', { 'data-delta-sentence': includesZero ? 'includes_zero' : 'one_side',
          text: includesZero ? C().common.includesZero : C().common.oneSide }));
        box.append(paired);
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

  function groups(ctx: any, fit: any, display: (value: number) => string) {
    if (!Array.isArray(fit.by_feature) || !fit.by_feature.length) return null;
    return el('section', { 'data-grouped-residuals': true }, fit.by_feature.map((feature: any) => {
      const section = el('section', { className: 'card ht-wi-bias', 'data-bias': feature.column }, [
        el('h3', {}, [fill(R().biasTitle, { column: feature.column }), el('span', { className: 'muted', text: ` · ${R().biasNote}` })]),
      ]);
      const items: BiasBar[] = feature.groups.map((group: any) => {
        const raw = !group.small_cell && Number.isFinite(group.mean_residual) ? group.mean_residual : null;
        return { label: group.value, raw, value: raw ?? 0, small: group.small_cell === true,
          valueText: raw === null ? '' : `${raw > 0 ? '+' : ''}${display(raw)}` };
      });
      centredBars(ctx, section, { title: fill(R().biasChart, { column: feature.column, label: name(fit) }), items });
      if (items.length && items.every((item) => item.raw !== null && item.raw > 0)) {
        section.append(el('p', { 'data-bias-sign': 'positive', text: R().allPositive }));
      } else if (items.length && items.every((item) => item.raw !== null && item.raw < 0)) {
        section.append(el('p', { 'data-bias-sign': 'negative', text: R().allNegative }));
      }
      return section;
    }));
  }

  function body(ctx: any) {
    const banner = el('div', { className: 'ht-experiment ht-wi-banner', role: 'note', 'data-experiment': true }, [
      el('span', { className: 'ht-wi-icon', 'aria-hidden': 'true', text: '⚗' }),
      el('strong', { text: C().common.bannerStrong }),
      C().common.bannerRest,
    ]);
    const result = ctx.data('whatif');
    if (!ctx.fresh(result)) {
      ctx.want('whatif');
      if (ctx.error('whatif')) return [banner,
        el('p', { className: 'muted', text: C().common.loadError }),
        el('button', { type: 'button', className: 'secondary', 'data-retry-whatif': true, text: C().common.retry,
          onclick: () => { ctx.retry('whatif'); ctx.rerender(); } }),
      ];
      return [banner, el('p', { className: 'muted', text: C().common.reading })];
    }
    const model = result.model;
    variants = Array.isArray(ctx.snapshot?.ledger?.variants?.items) ? ctx.snapshot.ledger.variants.items : [];
    if (model.partition !== 'dev' || !numbers(model.observed) || !Array.isArray(model.models)) {
      return [banner, el('p', { className: 'muted', 'data-no-evaluation': true, text: R().noEvaluation })];
    }
    const fits = model.models.filter((fit: any) => typeof fit.configuration === 'string'
      && numbers(fit.predicted) && fit.predicted.length === model.observed.length);
    const ordered = [...fits.filter((fit: any) => fit.configuration !== 'mean_baseline'),
      ...fits.filter((fit: any) => fit.configuration === 'mean_baseline')];
    if (!ordered.some((fit) => fit.comparison?.id)) return [banner,
      el('p', { className: 'muted', 'data-no-evaluation': true, text: R().noEvaluation }),
    ];
    const stored = ctx.ui.get('whatif')?.model;
    const selected = Number.isSafeInteger(stored) && stored >= 0 && stored < ordered.length ? stored : 0;
    const fit = ordered[selected];
    const residuals = model.observed.map((value: number, index: number) => value - fit.predicted[index]).sort((a: number, b: number) => a - b);
    const unit = typeof model.unit === 'string' ? model.unit : '';
    const suffix = unit ? ` ${unit}` : '';
    const display = (value: number) => `${ctx.format.number(value, 'f2')}${suffix}`;
    const summary = el('section', { className: 'card', 'data-replay-summary': true, 'data-residuals': fit.configuration }, [
      el('h3', { text: R().residualSummary }),
    ]);
    const [min, q25, median, q75, max] = [0, 0.25, 0.5, 0.75, 1].map((level) => quantile(residuals, level));
    ctx.components.boxplot(summary, { min, q25, median, q75, max,
      title: fill(R().residualTitle, { label: name(fit) }),
      texts: { min: display(min), q25: display(q25), median: display(median), q75: display(q75), max: display(max) },
    });
    summary.append(el('p', { className: 'muted', text: R().residualCaption }));
    const draft = fit.draft;
    const proposal = Boolean(fit.comparison?.id && draft?.proposable) ? el('section', { 'data-draft': fit.configuration }, [
      el('h3', { text: C().common.draftOnly }), el('p', { text: draft.note }),
      el('blockquote', { 'data-draft-restatement': true, text: draft.restatement }),
      el('p', { text: draft.rationale }),
      HT.askButton(ctx, { kind: 'decision', id: 'model_choice' }, name(fit), {
        label: R().propose,
        question: fill(R().askProposeQuestion, { model: name(fit), slot: slotOf(fit.configuration) ?? fit.configuration }),
        direct: true,
      }),
      el('p', { className: 'muted', text: C().common.proposeHint }),
    ]) : null;
    return [banner,
      el('fieldset', { className: 'card ht-wi-models', 'data-model-selector': true }, [
        el('legend', { text: R().modelTitle }),
        ...ordered.map((entry: any, index: number) => el('label', { className: 'ht-ev-radio' }, [
          el('input', { type: 'radio', name: 'ht-wi-fit', value: String(index), checked: index === selected,
            onchange: () => { ctx.ui.set('whatif', { model: index }); ctx.rerender(); } }),
          name(entry),
        ])),
      ]),
      errorComparison(ctx, ordered, model.observed.length, suffix),
      summary,
      groups(ctx, fit, display),
      proposal,
    ];
  }

  HT.parts = HT.parts || {};
  HT.parts.whatif = { available, body };
})(Hypotrail);
