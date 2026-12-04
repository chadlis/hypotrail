// The saved regression replay, from the pinned companion at 4ef4925 (media/views/whatif.js).
((HT) => {
  'use strict';

  const el = (...args: any[]) => HT.el(...args);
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

  const modelNames: Record<string, string> = {
    mean_baseline: 'mean baseline',
    linear: 'linear model',
    ridge_nested_cv: 'ridge variant',
    ridge_stronger: 'more penalised variant',
    ridge_weaker: 'less penalised variant',
    ebm: 'EBM variant',
    hgb: 'boosting variant',
  };

  function name(model: any) {
    const configuration = model.configuration as string;
    if (configuration.startsWith('drop_group:')) return `without ${configuration.slice('drop_group:'.length)} variant`;
    return Object.hasOwn(modelNames, configuration) ? modelNames[configuration] : 'variant model';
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
    const heading = `Error on the validation rows · ${fmt(count, 'int')} validation rows`;
    const box = el('section', { className: 'card ht-wi-errors', 'aria-labelledby': 'ht-wi-err-h', 'data-errors': true }, [
      el('h3', { id: 'ht-wi-err-h', text: heading }),
    ]);
    ctx.components.intervalRows(box, {
      title: 'MAE with its interval', zero: false,
      rows: fits.map((fit) => intervalRow(fit, fit.comparison?.mae, fmt, unit)),
    });
    const baseline = fits.find((fit) => fit.configuration === 'mean_baseline');
    const candidate = fits.find((fit) => fit.comparison?.difference);
    const comparison = candidate?.comparison;
    if (baseline && comparison) {
      const sign = (value: number) => `${value > 0 ? '+' : ''}${fmt(value)}`;
      const row = intervalRow(candidate, comparison.difference, sign, unit);
      if (row.point !== null && row.low !== null && row.high !== null) {
        row.label = `${name(candidate)} − ${name(baseline)}`;
        const paired = el('div', { 'data-paired-mae': true });
        ctx.components.intervalRows(paired, { title: 'Paired difference of MAE', zero: true, rows: [row] });
        const includesZero = row.low <= 0 && row.high >= 0;
        paired.append(el('p', { 'data-delta-sentence': includesZero ? 'includes_zero' : 'one_side',
          text: includesZero ? 'The interval includes zero: on these rows the difference could be chance.'
            : 'On these rows the interval stays on one side of zero.' }));
        box.append(paired);
      }
    }
    const bootstrap = comparison ?? fits.find((fit) => fit.comparison?.id)?.comparison;
    if (Number.isSafeInteger(bootstrap?.replicates) && Number.isFinite(bootstrap?.level)) {
      const level = fmt(bootstrap.level, 'pct1').replace('.0%', '%');
      box.append(el('p', { className: 'muted', 'data-bootstrap': true,
        text: `Paired bootstrap, ${fmt(bootstrap.replicates, 'int')} replicates, ${level} level.` }));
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
            text: item.small ? `${item.label} (${HT.copy.core.small})` : item.label }),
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
    const R = HT.copy.lesson.concl;
    const known = items.filter(i => i.raw !== null && i.raw !== undefined);
    const read = known.some(i => !i.small) ? known.filter(i => !i.small) : known;
    const hi = read.length ? read.reduce((a, b) => (b.value > a.value ? b : a)) : null;
    const lo = read.length ? read.reduce((a, b) => (b.value < a.value ? b : a)) : null;
    return ctx.components.figure(container, {
      title, chart,
      reading: { kind: 'points', concl: !hi || !lo ? null : hi !== lo ? R.points(hi.label, HT.components.quote(hi.valueText), lo.label,
        HT.components.quote(lo.valueText)) : R.one(hi.label, HT.components.quote(hi.valueText)), steps: HT.copy.lesson.whatifBias },
      columns: [{ key: 'label', label: '' }, { key: 'value', label: '' }, { key: 'small', label: '' }],
      rows: items.map(i => ({ label: i.label, value: i.valueText, small: i.small ? HT.copy.core.small : '' })),
    });
  }

  function groups(ctx: any, fit: any, display: (value: number) => string) {
    if (!Array.isArray(fit.by_feature) || !fit.by_feature.length) return null;
    return el('section', { 'data-grouped-residuals': true }, fit.by_feature.map((feature: any) => {
      const section = el('section', { className: 'card ht-wi-bias', 'data-bias': feature.column }, [
        el('h3', {}, [`Bias by ${feature.column}`, el('span', { className: 'muted', text: ' · mean residual = observed − predicted' })]),
      ]);
      const items: BiasBar[] = feature.groups.map((group: any) => {
        const raw = !group.small_cell && Number.isFinite(group.mean_residual) ? group.mean_residual : null;
        return { label: group.value, raw, value: raw ?? 0, small: group.small_cell === true,
          valueText: raw === null ? '' : `${raw > 0 ? '+' : ''}${display(raw)}` };
      });
      centredBars(ctx, section, { title: `Mean residual of the ${name(fit)} by ${feature.column}, validation rows`, items });
      if (items.length && items.every((item) => item.raw !== null && item.raw > 0)) {
        section.append(el('p', { 'data-bias-sign': 'positive', text: 'Every group is positive: the model predicts these rows too low on average.' }));
      } else if (items.length && items.every((item) => item.raw !== null && item.raw < 0)) {
        section.append(el('p', { 'data-bias-sign': 'negative', text: 'Every group is negative: the model predicts these rows too high on average.' }));
      }
      return section;
    }));
  }

  function splitLimits(ctx: any, split: any) {
    if (!split || typeof split.column !== 'string' || !Number.isSafeInteger(split.shared_groups)
      || !Number.isSafeInteger(split.validation_rows) || split.shared_groups <= 0 || split.validation_rows < split.shared_groups) return null;
    const count = (n: number) => ctx.format.number(n, 'int');
    const text = `${count(split.shared_groups)} ${split.column} values appear on both sides of the split (${count(split.validation_rows)} validation rows). These rows are not fully independent. Grouped splits are not supported in this version.`;
    return el('section', { className: 'card ht-warn', role: 'note', 'data-split-limits': true, 'aria-labelledby': 'ht-wi-lim-h' }, [
      el('h3', { id: 'ht-wi-lim-h', text: 'Split limits' }),
      el('p', { text }),
    ]);
  }

  function body(ctx: any) {
    const banner = el('div', { className: 'ht-experiment ht-wi-banner', role: 'note', 'data-experiment': true }, [
      el('span', { className: 'ht-wi-icon', 'aria-hidden': 'true', text: '⚗' }),
      el('strong', { text: 'Experiment, not adopted.' }),
      ' Nothing here changes the study. Computed from saved predictions; no model is refitted.',
    ]);
    const result = ctx.data('whatif');
    if (!ctx.fresh(result)) {
      ctx.want('whatif');
      if (ctx.error('whatif')) return [banner,
        el('p', { className: 'muted', text: 'The What if? data could not be read.' }),
        el('button', { type: 'button', className: 'secondary', 'data-retry-whatif': true, text: 'Retry',
          onclick: () => { ctx.retry('whatif'); ctx.rerender(); } }),
      ];
      return [banner, el('p', { className: 'muted', text: 'Reading the saved evaluation...' })];
    }
    const model = result.model;
    if (model.partition !== 'dev' || !numbers(model.observed) || !Array.isArray(model.models)) {
      return [banner, el('p', { className: 'muted', text: 'The engine has not compared the models yet. The agent compares them in the chat.' })];
    }
    const fits = model.models.filter((fit: any) => typeof fit.configuration === 'string'
      && numbers(fit.predicted) && fit.predicted.length === model.observed.length);
    const ordered = [...fits.filter((fit: any) => fit.configuration !== 'mean_baseline'),
      ...fits.filter((fit: any) => fit.configuration === 'mean_baseline')];
    if (!ordered.some((fit) => fit.comparison?.id)) return [banner,
      el('p', { className: 'muted', 'data-no-evaluation': true, text: 'The engine has not compared the models yet. The agent compares them in the chat.' }),
    ];
    const stored = ctx.ui.get('whatif')?.model;
    const selected = Number.isSafeInteger(stored) && stored >= 0 && stored < ordered.length ? stored : 0;
    const fit = ordered[selected];
    const residuals = model.observed.map((value: number, index: number) => value - fit.predicted[index]).sort((a: number, b: number) => a - b);
    const mae = residuals.reduce((sum: number, value: number) => sum + Math.abs(value), 0) / residuals.length;
    const unit = typeof model.unit === 'string' ? model.unit : '';
    const suffix = unit ? ` ${unit}` : '';
    const display = (value: number) => `${ctx.format.number(value, 'f2')}${suffix}`;
    const summary = el('section', { className: 'card', 'data-replay-summary': true, 'data-residuals': fit.configuration }, [
      el('h3', { text: 'Residual summary' }), el('p', { text: `MAE ${display(mae)}` }),
    ]);
    const [min, q25, median, q75, max] = [0, 0.25, 0.5, 0.75, 1].map((level) => quantile(residuals, level));
    ctx.components.boxplot(summary, { min, q25, median, q75, max,
      title: `Residuals of the ${name(fit)}, validation rows`,
      texts: { min: display(min), q25: display(q25), median: display(median), q75: display(q75), max: display(max) },
    });
    summary.append(el('p', { className: 'muted', text: 'Residual = observed − predicted; a positive residual means the model predicted too low.' }));
    const draft = fit.draft;
    const proposal = Boolean(fit.comparison?.id && draft?.proposable) ? el('section', { 'data-draft': fit.configuration }, [
      el('h3', { text: 'What the agent would propose' }), el('p', { text: draft.note }),
      el('blockquote', { 'data-draft-restatement': true, text: draft.restatement }),
      el('p', { text: draft.rationale }),
      HT.askButton(ctx, { kind: 'decision', id: 'model_choice' }, name(fit), {
        label: 'Ask the agent to propose this model',
        question: `Could you propose adopting the ${name(fit)} (${fit.configuration})? I looked at it in What if?, and I will answer your proposal in the chat.`,
        direct: true,
      }),
      el('p', { className: 'muted', text: 'Copies a question for the chat. The agent proposes it there, and you answer in the chat.' }),
    ]) : null;
    return [banner,
      el('fieldset', { className: 'card ht-wi-models', 'data-model-selector': true }, [
        el('legend', { text: 'Model' }),
        ...ordered.map((entry: any, index: number) => el('label', { className: 'ht-ev-radio' }, [
          el('input', { type: 'radio', name: 'ht-wi-fit', value: String(index), checked: index === selected,
            onchange: () => { ctx.ui.set('whatif', { model: index }); ctx.rerender(); } }),
          name(entry),
        ])),
      ]),
      errorComparison(ctx, ordered, model.observed.length, suffix),
      summary,
      groups(ctx, fit, display),
      splitLimits(ctx, model.split_limits),
      proposal,
    ];
  }

  HT.parts = HT.parts || {};
  HT.parts.whatif = { available, body };
})(Hypotrail);
