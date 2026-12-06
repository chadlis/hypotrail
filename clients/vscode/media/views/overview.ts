// The end of the journey and the read-only drawers, from the companion at 4ef4925: media/views/page.js (`doneBlock`, and
// the data and deliverables drawers of `toolsBlock`), media/views/figures.js (`devFinal`, `after`) and media/views/eda.js
// (`drawer`). The page view calls them through `Hypotrail.parts.done` and `Hypotrail.parts.drawers`.
//
// The end draws the read's `claims`: the conclusion's recorded text, the cited Development and final-test figures of each
// Configuration, their paired difference, the criterion's bounds and its line in the engine's words; then the Exposure
// ledger's timeline from the read's `ledger.marks`. Left out: the Azure ML lines and plan (G-6), and the handoff export's
// button without the panel's writes (T44). The timeline's counter is the Write sequence (G-2).
((HT: HypotrailNamespace) => {
  const el = (...a: any) => HT.el(...a);
  const P = () => HT.copy.page;
  const F = () => HT.copy.figures;
  const E = () => HT.copy.evidence;
  const arr = (x: any) => (Array.isArray(x) ? x : []);
  const str = (x: any) => (typeof x === 'string' ? x : '');
  const cap = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
  // A catalog template filled by its parameters' names.
  const fill = (text: any, values: Record<string, string>) => text.template.replace(/\{(\w+)\}/g, (_: string, key: string) => values[key]);
  const VARIANT_SLOTS = ['fit.variant', 'fit.variant:2', 'fit.variant:3'];

  function variantsOf(ctx: any) {
    return arr(ctx.snapshot?.ledger?.variants?.items);
  }

  // The slot of a Configuration: the reference and the linear model by name, a variant by the read's ledger.
  function slotOf(ctx: any, configuration: string) {
    if (configuration === 'mean_baseline') return 'fit.baseline';
    if (configuration === 'linear') return 'fit.linear';
    return variantsOf(ctx).find((item: any) => item?.configuration === configuration)?.slot ?? null;
  }

  // The companion's `label` of a fit in media/views/figures.js, capitalised there by its callers.
  function nameOf(ctx: any, configuration: string) {
    const slot = slotOf(ctx, configuration);
    if (slot === 'fit.baseline') return cap(E().reference.regression);
    const ordered = VARIANT_SLOTS.map((each) => variantsOf(ctx).find((entry: any) => entry?.slot === each));
    return cap((slot && HT.copy.junior?.variantLabel?.(slot, ordered)) || (slot && E().fits[slot]) || configuration);
  }

  const cited = (ctx: any, figure: any) => (figure && typeof figure.text === 'string' && typeof figure.record_id === 'string'
    ? ctx.components.cited(figure.text, { resultId: figure.record_id, path: figure.path, value: figure.value }) : null);

  // The development and final-test figures side by side, then the same on one scale (media/views/figures.js, devFinal).
  function devFinal(ctx: any) {
    const c = F().devFinal;
    const claim = ctx.snapshot.claims;
    const unit = typeof claim.unit === 'string' && claim.unit ? ` ${claim.unit}` : '';
    const f2 = (x: number) => ctx.format.number(x, 'f2');
    const all = arr(claim.configurations).filter((model: any) => typeof model?.configuration === 'string');
    const order = [...all.filter((model: any) => slotOf(ctx, model.configuration) !== 'fit.baseline'),
      ...all.filter((model: any) => slotOf(ctx, model.configuration) === 'fit.baseline')];
    const measured = order.some((model: any) => model.final);
    const td = (figure: any) => el('td', {}, figure ? [cited(ctx, figure)] : []);
    const rows = order.map((model: any) => el('tr', { 'data-config': model.configuration, className: model.chosen ? 'ht-chosen' : null }, [
      el('td', { className: 'ht-rowhead', text: `${nameOf(ctx, model.configuration)}${model.chosen ? ` · ${c.chosen}` : ''}` }),
      td(model.development),
      model.final ? td(model.final) : el('td', { className: 'ht-faint', 'data-not-measured': model.configuration, text: measured ? c.notMeasured : '—' }),
    ]));
    const difference = claim.difference;
    if (difference && (difference.development || difference.final)) {
      rows.push(el('tr', { 'data-config': 'difference' }, [
        el('td', { className: 'ht-rowhead', text: fill(c.difference, { chosen: nameOf(ctx, difference.configuration) }) }),
        td(difference.development), td(difference.final)]));
    }
    const criterion = claim.criterion;
    const status = (s: any) => ({ met: c.met, not_met: c.notMet, uncertain: c.uncertain } as Record<string, string>)[s] || str(s);
    const bound = (side: any) => (Number.isFinite(side?.bound?.value) ? fill(c.criterionCell, { bound: `${f2(side.bound.value)}${unit}`, verdict: status(side.status) }) : '');
    if (criterion) {
      rows.push(el('tr', { 'data-config': 'criterion' }, [el('td', { className: 'ht-rowhead', text: c.criterion }),
        el('td', { text: bound(criterion.development) }),
        el('td', { 'data-criterion-final': str(criterion.final?.status), text: bound(criterion.final) })]));
    }
    const table = el('table', { className: 'ht-devfinal', 'data-dev-final': String(order.length) }, [
      el('caption', { text: c.title }),
      el('thead', {}, [el('tr', {}, [c.configuration, c.development, c.final].map((text: string) => el('th', { scope: 'col', text })))]),
      el('tbody', {}, rows)]);
    const wrap = el('div', { className: 'ht-scrollx', 'data-scroll-ok': true, tabindex: '0', role: 'region', 'aria-label': c.title }, [table]);
    // The same as dots with intervals on one scale: development (◐ ring) and final (● dot).
    const box = el('div', { 'data-figure': 'dev-final-dots' });
    const dot = (model: any, figure: any, mark: string) => ({
      label: `${mark === 'final' ? '●' : '◐'} ${nameOf(ctx, model.configuration)}`, point: figure.value, low: figure.low, high: figure.high, mark,
      tone: slotOf(ctx, model.configuration) === 'fit.baseline' ? 'baseline' : null, highlight: model.chosen === true,
      pointText: f2(figure.value), intervalText: '',
    });
    const dotRows = order.flatMap((model: any) => [
      Number.isFinite(model.development?.value) ? dot(model, model.development, 'development') : null,
      Number.isFinite(model.final?.value) ? dot(model, model.final, 'final') : null,
    ]).filter(Boolean);
    if (dotRows.length && ctx.components.dotScale) {
      const metric = E().measures[claim.metric] || str(claim.metric);
      const final = criterion?.final?.bound?.value;
      const level = typeof claim.level?.text === 'string' ? fill(F().intervalKind.bootstrap, { level: claim.level.text }) : '';
      ctx.components.dotScale(box, { title: `${fill(c.chart, { metric })}${level}`, rows: dotRows,
        refs: Number.isFinite(final) ? [{ value: final, label: `${c.bound} ${f2(final)}` }] : [], plain: true });
    }
    return el('div', { className: 'ht-devfinal-wrap', 'data-frame': 'final' }, [
      el('p', { className: 'ht-frame' }, [el('strong', { text: F().frames.final })]), wrap, box]);
  }

  // The criterion judged on the final test, in the engine's words (media/views/page.js, `criterionLine`).
  function criterionLine(ctx: any) {
    const claim = ctx.snapshot.claims;
    const final = claim?.criterion?.final;
    const chosen = arr(claim?.configurations).find((model: any) => model?.chosen === true);
    if (!Array.isArray(final?.words) || typeof final.bound?.text !== 'string' || !chosen) return null;
    const c = P().criterion;
    const unit = typeof claim.unit === 'string' && claim.unit ? ` ${claim.unit}` : '';
    const raw = final.words.map((segment: any) => str(segment?.text)).join('');
    const words = raw ? raw.charAt(0).toLowerCase() + raw.slice(1).replace(/[.]$/, '') : '';
    const figure = (cell: any) => cited(ctx, { ...cell, text: `${cell.text}${unit}` });
    const slot = slotOf(ctx, chosen.configuration);
    const ordered = VARIANT_SLOTS.map((each) => variantsOf(ctx).find((entry: any) => entry?.slot === each));
    const model = (slot && HT.copy.junior?.modelName?.(slot, 'regression', ordered)) || chosen.configuration;
    return el('p', { className: 'ht-crit', 'data-criterion': 'final', 'data-config': slot || chosen.configuration, 'data-config-status': str(final.status) },
      c.lineFinalWords(words, figure(final.bound), el('b', { text: c.status[final.status] || str(final.status) }), model,
        typeof final.value?.text === 'string' ? figure(final.value) : null));
  }

  // The Exposure ledger's timeline (media/views/figures.js, `ledgerTimeline`) in its method frame (`block`): each look at the
  // target and the opening of the final test on the write where it happened.
  function ledgerTimeline(ctx: any) {
    const c = F().diagrams.ledger;
    const marks = arr(ctx.snapshot.ledger?.marks).filter((mark: any) => Number.isSafeInteger(mark?.write_sequence)
      && (mark.kind === 'look' || mark.kind === 'opening'));
    const now = Number.isSafeInteger(ctx.snapshot.write_sequence) ? ctx.snapshot.write_sequence : 1;
    const write = (n: number) => HT.copy.decisions.atRevision(ctx.format.number(n, 'int'));
    const x = (n: number) => ((Math.max(0, n - 1) / Math.max(1, now - 1)) * 100).toFixed(2);
    const opened = marks.some((mark: any) => mark.kind === 'opening');
    const diagram = !marks.length
      ? el('div', { className: 'ht-diagram', 'data-diagram': 'ledger' }, [
        el('p', { className: 'ht-figtitle', text: c.title }), el('p', { className: 'ht-faint', text: c.none })])
      : el('div', { className: 'ht-diagram', 'data-diagram': 'ledger' }, [
        el('p', { className: 'ht-figtitle', text: c.title }),
        el('div', { className: 'ht-timeline', role: 'img',
          'aria-label': `${ctx.format.number(marks.filter((mark: any) => mark.kind === 'look').length, 'int')} · ${c.look}` }, [
          el('span', { className: 'ht-tl-line' }),
          ...marks.map((mark: any) => el('span', { className: `ht-tl-mark ht-tl-${mark.kind}`, 'data-ledger-mark': mark.kind,
            title: `${c[mark.kind]} · ${write(mark.write_sequence)}`, css: { '--x': x(mark.write_sequence) } })),
        ]),
        el('p', { className: 'ht-legend', 'aria-hidden': 'true' }, [el('span', {}, [el('i', { className: 'ht-tl-key-look' }), c.look]),
          opened ? el('span', {}, [el('i', { className: 'ht-tl-key-opening' }), c.opening]) : null,
          el('span', { className: 'ht-faint', text: ` · ${write(now)} = ${c.now}` })]),
        el('p', { className: 'ht-faint', text: c.reading }),
      ]);
    return el('div', { className: 'ht-figblock', 'data-figure-frame': 'method', 'data-method-diagram': 'ledger' }, [
      el('p', { className: 'ht-frame', 'data-frame': 'method' }, [el('strong', { text: F().frames.method })]), diagram]);
  }

  // The basis of the conclusion's current Decision, as its review form names it.
  function basisOf(page: any) {
    for (const phase of arr(page.path?.phases)) {
      const step = arr(phase.steps).find((line: any) => line.id === 'conclusion');
      if (step) return arr(step.history).find((entry: any) => entry?.current === true)?.basis ?? null;
    }
    return null;
  }

  // The Decisions in force that carry the person's words.
  function ownWords(page: any) {
    return arr(page.path?.phases).flatMap((phase: any) => arr(phase.steps))
      .filter((line: any) => arr(line.history).some((entry: any) => entry?.current === true && typeof entry.words === 'string' && entry.words)).length;
  }

  /**
   * "What the study can claim", then "And after" (media/views/page.js, doneBlock). `page` hands over its own parts: the
   * copy button of the end, an engine text, the words of a limit, and a write button.
   */
  function block(ctx: any, page: any, own: { questionParts: () => any[]; engine: (t: any) => any; limitWords: (id: any) => any;
    writeButton: (op: string, label: string, attrs?: any) => any }) {
    const c = P();
    const claim = ctx.snapshot.claims;
    const parts = F().conclusionParts;
    const basis = basisOf(page);
    const caveats = arr(page.header?.defensibility?.items).filter((item: any) => item.severity === 'caveat');
    const card = el('div', { className: 'card ht-ctx', 'data-context': 'done' }, [
      el('p', { className: 'ht-k', text: c.conclusion(c.basis[basis] || '') }),
      el('h3', { className: 'ht-concl-part', 'data-conclusion-part': 'establishes', text: parts.establishes }),
      el('p', { 'data-conclusion': true }, [own.engine({ text: str(claim?.conclusion?.text) })]),
      claim ? devFinal(ctx) : null,
      claim ? criterionLine(ctx) : null,
      // What it does not establish: the engine's caveats, one fold away (their texts name data columns).
      caveats.length ? ctx.fold('not-say', { summary: [el('span', { className: 'ht-concl-part', 'data-conclusion-part': 'not', text: parts.notEstablish })],
        className: 'ht-f' }, () => el('ul', { 'data-not-say': String(caveats.length) },
        caveats.map((item: any) => el('li', { 'data-item': item.id }, [own.engine(own.limitWords(item.id))])))) : null,
      ledgerTimeline(ctx),
    ]);
    const after = ctx.snapshot.after;
    const ledger = page.path?.ledger;
    const looks = Number.isSafeInteger(ledger?.targetLooks?.total) ? ctx.format.number(ledger.targetLooks.total, 'int') : null;
    const openings = Number.isSafeInteger(ledger?.finalTest?.openings) ? ledger.finalTest.openings : null;
    const canWrite = ctx.init.writesAvailable && !ctx.reviewer;
    return [
      el('section', { className: 'ht-now', 'data-block': 'now', 'data-anchor': 'now', 'data-now': 'done', 'aria-labelledby': 'ht-now-h' }, [
        el('h2', { id: 'ht-now-h', text: c.claim }), card,
      ]),
      el('section', { className: 'ht-after', 'data-block': 'after', 'aria-labelledby': 'ht-after-h' }, [
        el('h2', { id: 'ht-after-h', text: c.after }),
        ...own.questionParts(),
        typeof after?.text === 'string' ? el('p', { className: 'ht-next', 'data-after-study': 'handoff' }, [own.engine({ text: after.text })]) : null,
        el('div', { className: 'card ht-azure', 'data-after-handoff': true }, [
          el('h3', { text: HT.copy.learn.handoffTitle }), el('p', { text: F().after.handoffLead }),
          canWrite ? own.writeButton('W7', HT.copy.learn.exportButton, { 'data-stage': 'v3' }) : null,
          canWrite ? el('p', { className: 'ht-faint', text: F().after.handoffWhere }) : null,
        ]),
        el('p', { className: 'ht-next', 'data-journey': true, text: c.journey(ctx.format.number(ctx.snapshot.steps?.total, 'int'),
          ctx.format.number(ownWords(page), 'int'), looks, openings) }),
      ]),
    ];
  }

  // "The data" (media/views/eda.js, drawer): at step 1 the card is in Now; after it, the data card read from the Data view.
  function data(ctx: any, page: any) {
    const c = P();
    if (page.now?.kind === 'data_card') return [el('p', { className: 'ht-faint', 'data-card-in-now': true, text: c.dataDrawerAtStep1 })];
    const components = ctx.components;
    const card = components.stepChart ? components.stepChart(ctx, { chart: 'sample_table' }) : [];
    const folds = components.stepSampleFolds
      ? components.stepSampleFolds(ctx, (id: string, summary: string, body: () => Node) => ctx.fold(id, { summary, className: 'sc-f' }, body), 't-data')
      : [];
    return [...card, ...folds];
  }

  // "Deliverables" (media/views/page.js, toolsBlock): never rendered yet is said here.
  function notGenerated(ctx: any) {
    return el('p', { className: 'ht-faint', 'data-not-generated': true, text: str(ctx.snapshot.deliverables_empty) || P().notGeneratedYet });
  }

  HT.parts = HT.parts || {};
  HT.parts.done = { block };
  HT.parts.drawers = { data, notGenerated };
})(Hypotrail);
