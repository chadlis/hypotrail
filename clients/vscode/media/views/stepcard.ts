// The companion's media/views/stepcard.js at 4ef4925, as a classic script; its texts are unchanged. On the journey it reads
// the step cards, the brief, the variant budget and the exploration's pause from the page model (`ctx.page`).
// The step card (lot 2026-10-28, docs/plans/LOT-2026-10-28-SPEC.md §2, §5 and the binding §8
// and §9; approved mockup docs/plans/mockups/panel-all-steps-fr.html). A parts provider
// (HT.parts.stepcard) that media/views/page.js calls when the digest carries the engine's step
// cards (`texts.<lang>.step_cards`, schema `hypotrail.step_cards/1`):
//
//   now(ctx, page, h)        Now in four blocks (ST-1, PA-1): 1 the step in one picture, the chat's
//                            question (#589), 2 what the step must establish, 3 to answer, look
//                            (one section per question: chart, three-part reading, folds),
//                            4 what it does not say and what comes next; block 0, the use-case
//                            brief, opens step 1 (R66)
//   questions(ctx, step)     block 2's questions as text, for Now at v0 and v1 (§5)
//   path(ctx, page, h)       the path with full step names (PA-5), a done step opening its
//                            review form (ST-7, PA-4): the decision, then the answers, each
//                            chart opening in place, then the limit
//   cardFor(ctx, step)       the step's card in the panel language, or null
//
// Every question, reading, caption, limit and next line is the engine's, shown as it came
// (ST-2, PA-2): the panel composes no reading and draws no conclusion of its own. A digest
// without step cards (an older engine) leaves Now and the path as they were (PA-2 fallback).
// Nothing here sends a message but the copy button of block 2, which page.js owns.
((HT: HypotrailNamespace) => {
  const el = (...a: any) => HT.el(...a);
  const C = () => HT.copy.stepcard;
  const arr = (x: any) => (Array.isArray(x) ? x : []);
  const ok = (v: any) => typeof v === 'number' && Number.isFinite(v);
  // The pictures and charts are drawn by media/components/stepcharts.ts (T30 to T33b); until a kind is ported, its place is
  // left empty and the rest of the card is drawn.
  const drawn = (name: string, fallback: any) => (typeof HT.components[name] === 'function' ? HT.components[name] : fallback);

  // --- the cards ----------------------------------------------------------------------------

  /** The step cards in the panel language, else in the other one (marked as foreign). */
  function cards(ctx?: any) {
    // On the journey, the step cards and the brief are the page model's (src/journey/models/page.ts), not the snapshot's.
    const sc = ctx.page && ctx.page.stepCards;
    if (!sc) return null;
    const lang = ctx.language();
    const other = lang === 'fr' ? 'en' : 'fr';
    if (sc[lang] && sc[lang].steps.length) return { ...sc[lang], lang };
    if (sc[other] && sc[other].steps.length) return { ...sc[other], lang: other };
    return null;
  }
  function cardFor(ctx?: any, step?: any) {
    const c = cards(ctx);
    return c && step ? c.steps.find((s: any) => s.step === step) || null : null;
  }

  /** An engine text in its language (marked when foreign), never retouched (NOW-1). */
  function et(ctx: any, text: string, tag = 'span', attrs = {}) {
    if (!text) return null;
    const c = cards(ctx);
    return HT.components.engineText(text, { tag, lang: c ? c.lang : null, attrs });
  }

  /** The core's words and cited segments, with provenance on the numeric segment itself. */
  function cited(ctx: any, value: string | Record<string, any>[]) {
    if (!value) return null;
    const parts = typeof value === 'string' ? [value] : value.map((segment) => {
      const { text, record_id, path, value: number } = segment;
      return record_id && path ? el('b', {}, [ctx.components.cited(text, { resultId: record_id, path, value: number })]) : text;
    });
    const lang = cards(ctx)?.lang;
    const foreign = Boolean(lang) && lang !== ctx.language();
    const items = listedParts(parts);
    return el('span', { lang: foreign ? lang : null, 'data-verbatim': '', 'data-listed': items ? String(items.length) : null }, [
      ...(items ? [el('ul', { className: 'ht-listed' }, items.map((item) => el('li', {}, item)))] : parts),
      foreign ? el('span', { className: 'ht-en-marker', [`data-${lang}-marker`]: true, text: `(${lang})` }) : null]);
  }

  /** #589: the facts of a cited reading that run on with ";", as list items; the cited numbers stay in their item. */
  function listedParts(parts: any[]): any[][] | null {
    const items: any[][] = [[]];
    let depth = 0;
    for (const part of parts) {
      if (typeof part !== 'string') { items[items.length - 1].push(part); continue; }
      let start = 0;
      for (let i = 0; i < part.length; i++) {
        const ch = part[i];
        if ('([{«“'.includes(ch)) depth++;
        else if (')]}»”'.includes(ch)) depth = Math.max(0, depth - 1);
        else if (depth === 0 && ch === ';' && part[i + 1] === ' ') {
          items[items.length - 1].push(part.slice(start, i));
          items.push([]);
          start = i + 2;
        }
      }
      items[items.length - 1].push(part.slice(start));
    }
    const kept = items.map((item) => item.filter((piece) => piece !== '')).filter((item) => item.some((piece) => typeof piece !== 'string' || piece.trim() !== ''));
    // A run: three facts or more (core.ts `listed`); one ";" between two clauses stays a sentence.
    return kept.length >= 3 ? kept : null;
  }

  function blockHead(n?: any, label?: any) {
    return el('div', { className: 'sc-bk' }, [el('span', { className: 'sc-n', 'aria-hidden': 'true', text: String(n) }), el('span', { text: label })]);
  }

  function qBadge(q?: any, multi?: any) {
    return multi ? el('span', { className: 'sc-qn', 'data-q-badge': String(q.n), text: `Q${q.n}` }) : null;
  }

  function frameLine(ctx?: any, q?: any) {
    if (!q || !q.frame) return null;
    const label = C().frames[q.frame.evidence] || '';
    return el('p', { className: 'sc-frame', 'data-frame': q.frame.evidence }, [el('b', { text: label }), q.frame.rows ? [' · ', et(ctx, q.frame.rows)] : null]);
  }

  // --- block 3: one section per question --------------------------------------------------------

  function chip(v?: any) {
    if (!v || !v.label) return null;
    return el('span', { className: `sc-chip ${v.met ? 'sc-chip-ok' : 'sc-chip-over'}`, 'data-verdict': v.met ? 'met' : 'not_met',
      title: ok(v.value) && ok(v.bound) ? `${v.value} · ${v.bound}` : null, text: v.label });
  }

  /** True when a part of the reading that is shown cites a figure of the Study, with its source. */
  function citesStudy(r: any, onlySee: boolean) {
    return (onlySee ? ['see'] : ['see', 'conclude', 'cannot']).some((key) => Array.isArray(r[key])
      && r[key].some((segment: any) => segment && segment.record_id && segment.path));
  }

  /** ST-3: the three labelled parts; while learning a stale result keeps only "What we see" (ST-11). */
  function reading(ctx: any, q: any, { review = false } = {}) {
    const r = q.reading;
    if (!r) return null;
    const c = C();
    const onlySee = q.status === 'stale' && !review;
    const illustrative = q.frame && q.frame.evidence === 'illustration';
    return el('div', { className: 'sc-readx', 'data-reading': q.id }, [
      r.see ? el('p', { className: 'sc-r1', 'data-part': 'see' }, [el('span', { className: 'sc-rl', text: c.see }), cited(ctx, r.see), chip(q.verdict)]) : null,
      !onlySee && r.conclude ? el('p', { className: 'sc-r2', 'data-part': 'conclude' }, [el('span', { className: 'sc-rl', text: c.conclude }), cited(ctx, r.conclude)]) : null,
      !onlySee && r.cannot ? el('p', { className: 'sc-r3', 'data-part': 'cannot' }, [el('span', { className: 'sc-rl', text: c.cannot }), cited(ctx, r.cannot)]) : null,
      el('p', { className: 'sc-src', 'data-cited-revision': q.resultRevision === null ? '' : String(q.resultRevision),
        text: illustrative ? c.citedNone : q.resultRevision !== null ? c.cited(ctx.format.number(q.resultRevision, 'int'))
          // A reading that cites figures of the Study with no single recorded result is not a made-up example (#588 item 1).
          : citesStudy(r, onlySee) ? c.citedStudy : c.citedNone }),
    ]);
  }

  function statusLine(ctx?: any, q?: any, page?: any) {
    const c = C();
    if (q.status === 'pending') {
      const running = page && page.now && page.now.kind === 'run';
      return el('p', { className: 'sc-pending', 'data-status': 'pending', text: running ? c.pending : c.notComputed });
    }
    if (q.status === 'integrity_failed') return el('p', { className: 'sc-pending', 'data-status': 'integrity_failed', text: c.failed });
    return null;
  }

  function otherCharts(ctx?: any, q?: any, card?: any, id?: any) {
    const others = arr(q.otherCharts).filter((o: any) => o.chart);
    if (!others.length) return null;
    return ctx.fold(`${id}-o`, { summary: C().others(ctx.format.number(others.length, 'int')), className: 'sc-f' }, () => el('div', {},
      others.map((o: any) => el('div', { className: 'sc-other', 'data-other-chart': o.slot || o.chart }, [
        o.slot ? el('p', { className: 'sc-ct', text: drawn('stepColName', (_: any, column: any) => column)(ctx, String(o.slot).split('#')[1] || String(o.slot).split(':')[1] || o.slot) }) : null,
        ...drawn('stepChart', () => [])(ctx, { ...q, chart: o.chart, resultId: o.resultId, source: { ...q.source, slot: o.slot } }, card, o.chart, o.slot),
      ]))));
  }

  /** One question's section: the chart open with its frame, the three parts, the folds (ST-1 block 3). */
  function section(ctx: any, card: any, q: any, multi: boolean, { idBase, page, review = false }: any = {}) {
    const c = C();
    const id = `${idBase}-${q.id}`;
    const head = el('div', { className: 'sc-lab' }, [qBadge(q, multi), et(ctx, q.text, 'h4')]);
    const attrs = { className: 'card sc-ev', 'data-question-id': q.id, 'data-question-status': q.status };
    const pending = statusLine(ctx, q, page);
    if (pending) return el('div', attrs, [head, pending]);
    if (q.status === 'no_chart') return el('div', attrs, [head, el('p', { className: 'sc-nochart' }, [el('b', { text: c.noChart }), ' ', et(ctx, card.noChart)]), reading(ctx, q, { review })]);
    const stale = q.status === 'stale';
    const extra = q.chart === 'sample_table' ? drawn('stepSampleFolds', () => [])(ctx, (fid: any, summary: any, body: any) => ctx.fold(fid, { summary, className: 'sc-f' }, body), id) : [];
    return el('div', attrs, [
      head,
      stale ? el('p', { className: 'sc-stale-chip', 'data-stale': 'true', text: c.stale }) : null,
      el('div', { className: `sc-chart${stale ? ' sc-stale' : ''}`, 'data-chart': q.chart || 'none' }, drawn('stepChart', () => [])(ctx, q, card)),
      q.chart === 'criterion_example' ? criterionKey(ctx, q.chartData) : null,
      reading(ctx, q, { review }),
      ...extra,
      q.folds && q.folds.how ? ctx.fold(`${id}-h`, { summary: c.how, className: 'sc-f' }, () => et(ctx, q.folds.how, 'div')) : null,
      q.folds && q.folds.trap ? ctx.fold(`${id}-t`, { summary: c.trap, className: 'sc-f' }, () => et(ctx, q.folds.trap, 'div')) : null,
      otherCharts(ctx, q, card, id),
    ]);
  }

  /**
   * #589 point 6 (owner, 2026-12-05): what E stands for in the criterion's options, and the business bar (the current
   * method's error, checked only by a criterion on that error's metric: journey.py criterion_options) apart from the PO's target (an aim). The values are the brief's, as the
   * chart's own bars carry them; a level the brief does not give is left out.
   */
  function criterionKey(ctx: any, d: any) {
    const k = C().criterionKey;
    const bar = (id: string) => arr(d && d.bars).find((b: any) => b && b.id === id && ok(b.value));
    const unit = d && d.unit ? ` ${d.unit}` : '';
    const value = (b: any) => `${ctx.format.number(b.value, 'f1')}${unit}`;
    const current = bar('current_method');
    const target = bar('target');
    return el('ul', { className: 'sc-critkey', 'data-criterion-key': true }, [
      el('li', { text: k.e }),
      current ? el('li', { text: k.bar(value(current)) }) : null,
      target ? el('li', { text: k.target(value(target)) }) : null,
    ]);
  }

  // --- block 0: the use-case brief (R66) ------------------------------------------------------------

  function brief(ctx?: any) {
    const snap = ctx.snapshot || {};
    const all = ctx.page ? ctx.page.caseBrief : null;
    if (!all) return null;
    const lang = ctx.language();
    const own = all[lang] ? lang : all[lang === 'fr' ? 'en' : 'fr'] ? (lang === 'fr' ? 'en' : 'fr') : null;
    if (!own) return null;
    const b = all[own];
    const c = C().brief;
    // R68 (workshop 2026-10-28): the PO's PDF is imported and no brief is adopted yet.
    if (b.pending) {
      return el('section', { className: 'sc-blk', 'data-block': 'brief' }, [blockHead(0, C().blocks.brief),
        el('div', { className: 'sc-briefcard', 'data-case-brief': own, 'data-brief-pending': 'true' }, [
          el('p', { className: 'sc-bsrc', text: c.pending(b.pdf || 'PDF') })])]);
    }
    const txt = (t: any, tag: any = 'span') => (t ? HT.components.engineText(t, { tag, lang: own }) : null);
    // Adopted from the PDF: the pages each field cites, next to its label.
    const cites = b.citations || {};
    const label = (k: any) => (cites[k] && cites[k].length ? `${c[k]} (${c.pages(cites[k])})` : c[k]);
    // The engine's source line may already say the scenario is fictitious: not twice.
    const srcText = b.source && b.source.text ? b.source.text : '';
    const saysFictitious = srcText.toLowerCase().includes(c.fictitious.toLowerCase());
    const keys = ['problem', 'decision', 'objective', 'production'];
    // The PO's numbers as the brief writes them (4,5, not 4,50).
    const brief1 = (v: any) => (Number.isInteger(v) ? 'int' : 'f1');
    const unit = (n: any, fallback: any) => (n && n.unit) || fallback || '';
    const target = snap.criterionConfigurations ? snap.criterionConfigurations.unit : '';
    const numbers = [b.currentMethodError && ok(b.currentMethodError.value) ? c.currentError(ctx.format.number(b.currentMethodError.value, brief1(b.currentMethodError.value)), unit(b.currentMethodError, target)) : null,
      b.targetError && ok(b.targetError.value) ? c.targetError(ctx.format.number(b.targetError.value, brief1(b.targetError.value)), unit(b.targetError, target)) : null].filter(Boolean);
    const links = b.links && typeof b.links === 'object' ? Object.values(b.links).filter(Boolean) : b.links ? [b.links] : [];
    return el('section', { className: 'sc-blk', 'data-block': 'brief' }, [blockHead(0, C().blocks.brief),
      el('div', { className: 'sc-briefcard', 'data-case-brief': own }, [
        // The engine's source line names the brief itself; the panel's label only without it.
        el('p', { className: 'sc-bsrc', 'data-fictitious': b.source && b.source.fictitious && saysFictitious ? true : null },
          [srcText ? txt(srcText) : c.source,
            b.source && b.source.fictitious && !saysFictitious ? [' · ', el('b', { 'data-fictitious': true, text: c.fictitious })] : null,
            b.fromPdf ? [' · ', el('b', { 'data-brief-from-pdf': b.fromPdf, text: c.fromPdf(b.fromPdf) })] : null]),
        el('dl', { className: 'sc-bkey' }, keys.filter((k: any) => b[k]).flatMap((k: any) => [el('dt', { text: label(k) }), txt(b[k], 'dd')])),
        numbers.length ? el('p', { className: 'sc-bnum', 'data-brief-numbers': true, text: numbers.join(' · ') }) : null,
        ...['data_provenance', 'users_and_cost_of_error', 'out_of_scope_and_risks'].filter((k: any) => b[k]).map((k: any) =>
          ctx.fold(`sc-brief-${k}`, { summary: label(k), className: 'sc-more' }, () => txt(b[k], 'div'))),
        links.length ? el('div', { className: 'sc-blink' }, [el('b', { text: c.links }), ...links.map((l: any) => txt(l, 'p'))]) : null,
      ])]);
  }

  // --- Now ------------------------------------------------------------------------------------------

  function budget(ctx?: any, card?: any) {
    if (!['model_variant', 'model_choice'].includes(card.step)) return null;
    const v = ctx.page ? ctx.page.variants : null;
    if (!v || !ok(v.max) || !ok(v.used)) return null;
    const n = (x: any) => ctx.format.number(x, 'int');
    return el('div', { className: 'sc-budget', 'data-budget-bar': `${v.used}/${v.max}` }, [
      el('span', { className: 'sc-bb', 'aria-hidden': 'true' }, Array.from({ length: v.max }, (_: any, i: any) => el('i', { className: i < v.used ? 'sc-u' : null }))),
      el('span', {}, [C().budgetTitle, ' ', el('b', { text: C().budget(n(v.used), n(v.max)) })]),
    ]);
  }

  function pause(ctx?: any) {
    if (!ctx.page || !ctx.page.now || !ctx.page.now.readExploration) return null;
    return el('p', { className: 'sc-pause', 'data-pause': 'read_exploration' }, [el('b', { text: C().pause.title }), ' ', C().pause.body]);
  }

  function questionList(ctx?: any, card?: any) {
    const qs = card.questions;
    if (!qs.length) return null;
    const multi = qs.length > 1;
    return el('ol', { className: `sc-qs${multi ? '' : ' sc-one'}`, 'data-step-questions': String(qs.length) },
      qs.map((q: any) => el('li', { 'data-question': q.id }, [qBadge(q, multi), et(ctx, q.text)])));
  }

  function nowHeading(ctx?: any, card?: any) {
    const c = cards(ctx);
    const n = (x: any) => ctx.format.number(x, 'int');
    return el('h2', { id: 'ht-now-h', className: 'sc-nowh' }, [C().nowHeading(n(card.n), n(c.total || c.steps.length)),
      el('span', { className: 'sc-full', 'data-step-name': card.step, text: card.name })]);
  }

  /** Now in four blocks (ST-1); `h` are page.js's own helpers (the chat's question, the copy button). */
  function now(ctx?: any, page?: any, h?: any) {
    const nowM = page.now;
    const card = cardFor(ctx, nowM.step) || cardFor(ctx, (cards(ctx) || {}).current);
    if (!card) return null;
    const c = C();
    const qs = card.questions;
    const multi = qs.length > 1;
    const first = qs.find((q: any) => q.frame) || null;
    const idBase = `sc-now-${card.step}`;
    const pic = drawn('stepPicture', () => null)(ctx, card.picture);
    return [el('section', { className: 'ht-now sc-now', 'data-block': 'now', 'data-anchor': 'now', 'data-now': nowM.kind,
      'data-now-step': card.step, 'data-step-card': card.step, 'aria-labelledby': 'ht-now-h' }, [
      nowHeading(ctx, card),
      card.n === 1 ? brief(ctx) : null,
      el('section', { className: 'sc-blk', 'data-block': 'picture' }, [blockHead(1, c.blocks.picture),
        el('div', { className: `sc-idea${pic ? '' : ' sc-idea-nopic'}`, 'data-picture': card.picture ? card.picture.kind : '' }, [pic,
          el('div', {}, [card.picture ? et(ctx, card.picture.caption, 'p') : null,
            card.picture && card.picture.more ? ctx.fold(`${idBase}-more`, { summary: c.more, className: 'sc-more' }, () => et(ctx, card.picture.more, 'div')) : null])])]),
      // #589 (owner, 2026-12-05): "The chat waits for" comes before block 2.
      el('div', { className: 'sc-ask', 'data-chat-block': true }, h.questionParts()),
      el('section', { className: 'sc-blk', 'data-block': 'establish' }, [blockHead(2, c.blocks.establish),
        card.prepares ? et(ctx, card.prepares, 'p', { className: 'sc-feeds' }) : null,
        questionList(ctx, card),
        budget(ctx, card),
        pause(ctx),
      ]),
      el('section', { className: 'sc-blk', 'data-block': 'answer' }, [blockHead(3, c.blocks.answer),
        frameLine(ctx, first),
        !qs.length || qs.every((q: any) => q.status === 'no_chart') && card.noChart && !qs.some((q: any) => q.reading)
          ? el('p', { className: 'sc-nochart', 'data-no-chart': true }, [el('b', { text: c.noChart }), ' ', et(ctx, card.noChart)])
          : null,
        ...qs.filter((q: any) => !(q.status === 'no_chart' && !q.reading)).map((q: any) => section(ctx, card, q, multi, { idBase, page })),
      ]),
      el('section', { className: 'sc-blk', 'data-block': 'limit' }, [blockHead(4, c.blocks.limit),
        card.limit ? et(ctx, card.limit, 'p', { className: 'sc-limit' }) : null,
        card.next ? et(ctx, card.next, 'p', { className: 'sc-next' }) : null]),
      ...arr(h.extras),
    ])];
  }

  /** §5: at v0 and v1, Now keeps today's content and lists block 2's questions as text. */
  function questions(ctx?: any, step?: any) {
    const card = cardFor(ctx, step);
    return card ? questionList(ctx, card) : null;
  }

  // --- review (ST-7) and the path (PA-4, PA-5) ---------------------------------------------------------

  function decisionLine(ctx?: any, card?: any) {
    const d = card.decision;
    const c = C();
    if (!d || !d.words) return null;
    return el('p', { className: 'sc-decided', 'data-decided': d.decisionId || card.step, 'data-decided-by': d.who || '' }, [
      el('b', { text: c.decided }), ' ', et(ctx, d.words), d.who ? el('span', { className: 'sc-who2', text: c.who[d.who] || '' }) : null]);
  }

  function review(ctx?: any, card?: any) {
    const c = C();
    const qs = card.questions;
    const multi = qs.length > 1;
    return el('div', { className: 'sc-review', 'data-review': card.step }, [
      decisionLine(ctx, card),
      qs.length ? el('ul', { className: 'sc-recap' }, qs.map((q: any) => el('li', { 'data-question-id': q.id, 'data-question-status': q.status }, [
        el('div', { className: 'sc-rq' }, [qBadge(q, multi), et(ctx, q.text)]),
        q.status === 'no_chart' ? el('div', { className: 'sc-ra' }, [c.noChart, ' ', et(ctx, card.noChart)])
          : q.reading && q.reading.see ? el('div', { className: 'sc-ra', 'data-answer': q.id }, [cited(ctx, q.reading.see), chip(q.verdict)])
            : statusLine(ctx, q, null),
        q.status !== 'no_chart' && q.status !== 'pending' ? ctx.fold(`sc-rv-${card.step}-${q.id}`, { summary: c.showChart, className: 'sc-show',
          attrs: { 'data-show-chart': q.id } }, () => {
          const s = section(ctx, card, q, false, { idBase: `sc-rv-${card.step}`, review: true });
          return el('div', { className: 'sc-inplace' }, [frameLine(ctx, q), s]);
        }) : null,
      ]))) : card.noChart ? el('p', { className: 'sc-ra' }, [et(ctx, card.noChart)]) : null,
      card.limit ? et(ctx, card.limit, 'p', { className: 'sc-limit sc-rvlimit' }) : null,
    ]);
  }

  /** PA-5: the path, every step by its full name; a done step opens its review form. */
  function path(ctx?: any, page?: any, h?: any) {
    const c = C();
    const all = cards(ctx);
    if (!all) return null;
    const P = HT.copy.page;
    const items = [] as any[];
    for (const ph of page.path.phases) {
      items.push(el('li', { className: 'sc-phl', 'data-phase': ph.moment, text: ph.title }));
      for (const line of ph.steps) {
        const card = cardFor(ctx, line.id);
        const name = card ? `${ctx.format.number(card.n, 'int')} · ${card.name}` : line.title;
        const attrs = { 'data-step': line.id, 'data-step-state': line.state, 'data-anchor': `path:${line.id}`,
          'aria-current': line.state === 'current' ? 'step' : null, title: card ? card.short : null };
        if (line.state === 'current' || (card && card.state === 'current')) {
          items.push(el('li', { className: 'sc-st', ...attrs }, [el('div', { className: 'sc-row' }, [
            el('span', { className: 'sc-mk sc-mk-c', 'aria-hidden': 'true', text: '●' }), el('span', { className: 'sr-only', text: `${c.marks.current} ` }),
            el('span', { className: 'sc-tv' }, [el('span', { className: 'sc-t', text: name }), el('span', { className: 'sc-v', text: c.inProgress })]),
            el('span', { className: 'sc-b', text: c.waitsYou })])]));
        } else if (line.state === 'later' || !card || card.state === 'upcoming') {
          items.push(el('li', { className: 'sc-st sc-later', ...attrs }, [el('div', { className: 'sc-row' }, [
            el('span', { className: 'sc-mk sc-mk-l', 'aria-hidden': 'true', text: '○' }), el('span', { className: 'sr-only', text: `${c.marks.later} ` }),
            el('span', { className: 'sc-tv' }, [el('span', { className: 'sc-t', text: name })])])]));
        } else {
          const marks: Record<string, string> = { done: '✓', auto: '◇', computed: '◇', again: '↺', stale: '!', held: '‖', delegated: '◇' };
          const mark = marks[line.state] || '✓';
          items.push(el('li', { className: 'sc-st', ...attrs }, [ctx.fold(`st-${line.id}`, { summary: [
            el('span', { className: `sc-mk sc-mk-d ht-mk-${line.state}`, 'aria-hidden': 'true', text: mark }),
            el('span', { className: 'sr-only', text: `${c.marks.done} ` }),
            el('span', { className: 'sc-tv' }, [el('span', { className: 'sc-t', text: name }), el('span', { className: 'sc-v' }, [h.stepValue(line)])]),
            h.stepBadge(line), el('span', { className: 'sc-chev', 'aria-hidden': 'true', text: '›' })], className: 'sc-step' },
          () => el('div', { className: 'sc-rv' }, [review(ctx, card), ...arr(h.stepExtras(line))]))]));
        }
      }
    }
    return el('section', { className: 'ht-pathblock sc-pathblock', 'data-block': 'path', 'aria-labelledby': 'ht-path-h' }, [
      el('h2', { id: 'ht-path-h', text: P.path }), h.ledger(), el('ul', { className: 'sc-path', 'data-step-card-path': String(all.steps.length) }, items)]);
  }

  HT.parts = HT.parts || {};
  HT.parts.stepcard = { now, questions, path, cardFor, cards, review, statusLine, otherCharts, pause, budget };
})(Hypotrail);
