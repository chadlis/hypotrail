// The saved regression replay, from the pinned companion at 4ef4925 (media/views/whatif.js).
((HT) => {
  'use strict';

  const el = (...args: any[]) => HT.el(...args);
  const numbers = (value: any): value is number[] => Array.isArray(value) && value.length > 0 && value.every(Number.isFinite);

  function available(snapshot: any) {
    return snapshot?.steps?.list?.some((step: any) => step.step === 'models' && step.state === 'done') === true;
  }

  function quantile(sorted: number[], fraction: number) {
    const position = fraction * (sorted.length - 1);
    const lower = Math.floor(position);
    return sorted[lower] + (sorted[Math.ceil(position)] - sorted[lower]) * (position - lower);
  }

  function name(model: any) {
    if (model.configuration === 'mean_baseline') return 'mean baseline';
    if (model.configuration === 'linear') return 'linear model';
    return model.configuration;
  }

  function body(ctx: any) {
    const banner = el('div', { className: 'ht-experiment ht-wi-banner', role: 'note', 'data-experiment': true }, [
      el('strong', { text: 'Experiment, not adopted.' }),
      ' Nothing here changes the study. Computed from saved predictions; no model is refitted.',
    ]);
    const result = ctx.data('whatif');
    if (!ctx.fresh(result)) {
      ctx.want('whatif');
      return [banner, el('p', { className: 'muted', text: ctx.error('whatif')
        ? 'The What if? data could not be read.' : 'Reading the saved evaluation...' })];
    }
    const model = result.model;
    if (model.partition !== 'dev' || !numbers(model.observed) || !Array.isArray(model.models)) {
      return [banner, el('p', { className: 'muted', text: 'The engine has not compared the models yet. The agent compares them in the chat.' })];
    }
    const fits = model.models.filter((fit: any) => typeof fit.configuration === 'string'
      && numbers(fit.predicted) && fit.predicted.length === model.observed.length);
    const ordered = [...fits.filter((fit: any) => fit.configuration !== 'mean_baseline'),
      ...fits.filter((fit: any) => fit.configuration === 'mean_baseline')];
    if (!ordered.length) return [banner];
    const stored = ctx.ui.get('whatif')?.model;
    const selected = Number.isSafeInteger(stored) && stored >= 0 && stored < ordered.length ? stored : 0;
    const fit = ordered[selected];
    const residuals = model.observed.map((value: number, index: number) => value - fit.predicted[index]).sort((a: number, b: number) => a - b);
    const mae = residuals.reduce((sum: number, value: number) => sum + Math.abs(value), 0) / residuals.length;
    const unit = typeof model.unit === 'string' ? model.unit : '';
    const display = (value: number) => `${ctx.format.number(value, 'f2')} ${unit}`;
    return [banner,
      el('fieldset', { className: 'card ht-wi-models', 'data-model-selector': true }, [
        el('legend', { text: 'Model' }),
        ...ordered.map((entry: any, index: number) => el('label', { className: 'ht-ev-radio' }, [
          el('input', { type: 'radio', name: 'ht-wi-fit', value: String(index), checked: index === selected,
            onchange: () => { ctx.ui.set('whatif', { model: index }); ctx.rerender(); } }),
          name(entry),
        ])),
      ]),
      el('section', { className: 'card', 'data-replay-summary': true }, [
        el('h3', { text: 'Residual summary' }),
        el('p', { text: `MAE ${display(mae)}` }),
        el('p', { text: [0, 0.25, 0.5, 0.75, 1].map((level) => display(quantile(residuals, level))).join(' · ') }),
        el('p', { className: 'muted', text: 'Residual = observed − predicted; a positive residual means the model predicted too low.' }),
        HT.askButton(ctx, { kind: 'step', id: 'model_choice' }, name(fit), {
          label: 'Ask the agent to propose this model',
          question: `Could you propose adopting the ${name(fit)} (${fit.configuration})? I looked at it in What if?, and I will answer your proposal in the chat.`,
        }),
      ]),
    ];
  }

  HT.parts = HT.parts || {};
  HT.parts.whatif = { available, body };
})(Hypotrail);
