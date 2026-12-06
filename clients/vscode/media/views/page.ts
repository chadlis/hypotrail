// The companion's media/views/page.js at 4ef4925, as a classic script; its texts are unchanged. T27 ports the sticky region
// (the header, its popovers and the progress line) and the frame of the page; T28 "To handle" and "Since your last visit";
// T29 Now in its four blocks; the other blocks of `main` come with later tickets.
// On the journey: the language menu lists English only (G-9), the study switch is a wave-5 control and is not drawn, and the
// final-test pill's hover adds the count of Exposures (G-7).
// The one page (ADR 0004 decision 13; COMPANION-ADVANCED §4, §6; approved mockup
// docs/plans/mockups/panel-synthesis-fr.html). It draws, in this fixed order (OP-1, PG-1):
//
//   the sticky region   header (study, theme, more; the pills) and the progress (§6.1, §6.2)
//   To handle           only what lies outside the current step (§6.3)
//   Since your last visit  a fold, from v1 (§6.4)
//   Now                 what the chat waits for, and from v2 the figure that helps answer (§6.5)
//   Waiting             a step the reopened one keeps waiting, its figures marked stale (§6.5.3)
//   The path            the ledger line, then the steps grouped by moment, folded (§6.6)
//   Tools               the drawers: the data, What if?, my notions, deliverables (§6.7)
//   the footer
//
// The placement is the page model's (lib/models/page.js, `ctx.page`); the figures, cards and
// drawers' contents are the other views' parts (`Hypotrail.parts.<view>`). Nothing here
// decides anything about the study (OP-2): every fact is the engine's, every word is the
// panel's copy (media/copy*/page.js) or an engine text in the panel language. The engine's
// options are plain text, never buttons; the only control next to a question copies a ready
// question whose label shows it (OP-3, HON-10). Study text is set as text (INV-9).
((HT: HypotrailNamespace) => {
  const el = (...a: any) => HT.el(...a);
  const C = () => HT.copy.page;
  const J = () => HT.copy.junior;
  const str = (x: any) => (typeof x === 'string' ? x : '');
  const arr = (x: any) => (Array.isArray(x) ? x : []);
  const parts = (x: any) => (HT.components.parts ? HT.components.parts(x) : x);
  const PARTS = (name: any) => (HT.parts && HT.parts[name]) || {};
  const FIG = () => HT.copy.figures;

  function folderName(study: any) {
    const p = String(study || '').split(/[\\/]/).filter(Boolean);
    return p[p.length - 1] || '';
  }
  /** PA-5 (lot 2026-10-28): the step's full name from its card, else the short label. */
  const fullName = (ctx: any, line: any) => {
    const card = PARTS('stepcard').cardFor ? PARTS('stepcard').cardFor(ctx, line.id) : null;
    return card ? card.name : shortName(line.id, line.title);
  };
  const shortName = (id: any, title: any) => ((HT.copy.overview && HT.copy.overview.journeyLabels) || {})[id] || title || id;
  const num = (ctx: any, n: any) => (n === null || n === undefined ? '' : ctx.format.number(n, 'int'));

  /** An engine text {text, lang} of the page model, marked "(en)"/"(fr)" in the other language. */
  function engine(t: { text: string; lang?: string }, tag = 'span', attrs = {}) {
    if (!t || !t.text) return null;
    return HT.components.engineText(t.text, { tag, lang: t.lang, attrs });
  }

  // --- the copy button (NOW-3, HON-10) ----------------------------------------------------------

  /** "Copy "<question>"": one press copies the ready question for the chat; nothing is recorded. */
  function copyButton(ctx: any, about: { kind: string; id: string }, question: string | null, attrs = {}) {
    const c = C();
    const id = `${about.kind}:${about.id}`;
    const done = ctx.copied() === id;
    return el('span', { className: 'ht-copywrap' }, [
      el('button', { type: 'button', className: 'ht-copy', 'data-copy-question': about.id, 'data-focus-id': `copy:${id}`,
        title: c.copyTitle(question), ...attrs, text: c.copy(question),
        onclick: () => {
          ctx.send({ type: 'ask_agent', about: { kind: about.kind, id: String(about.id).slice(0, 100) },
            question: String(question).slice(0, 2000), mode: 'copy' });
        } }),
      done ? el('span', { className: 'ht-copied', role: 'status', 'data-copied': true, text: c.copied }) : null,
    ]);
  }

  function askQuestion(step: any, kind: any, title: any, task: any) {
    const q = C().askQuestions;
    if (kind === 'review') return q.review(J().decisionName ? J().decisionName(step, task) : title || '');
    if (kind === 'done') return q.done;
    return q[step] || q.fallback(title || step || '');
  }

  // --- the sticky region --------------------------------------------------------------------------

  function themeIcon(t: any) {
    const s = (tag: any, attrs: any) => HT.svg(tag, attrs);
    const icon = HT.svg('svg', { width: '14', height: '14', viewBox: '0 0 14 14', 'aria-hidden': 'true', focusable: 'false' });
    if (t === 'dark') icon.appendChild(s('circle', { cx: '7', cy: '7', r: '5.5', fill: 'fg' }));
    else {
      icon.appendChild(s('circle', { cx: '7', cy: '7', r: '5.5', fill: 'none', stroke: 'fg', 'stroke-width': '1.4' }));
      if (t === 'auto') icon.appendChild(s('path', { d: 'M7 1.5a5.5 5.5 0 0 1 0 11z', fill: 'fg' }));
    }
    return icon;
  }

  function sealPill(ctx: any, seal: any) {
    const c = C().seal;
    if (!seal) return null;
    const when = seal.openingTime ? ctx.format.localTime(seal.openingTime) : '';
    const changed = seal.changedAfter.map((x: any) => (J().changedName ? J().changedName(x, ctx.snapshot.task) : x)).join(', ');
    const labels: Record<string, string> = { sealed: `🔒 ${c.sealed}`, opened: c.opened, changed: c.changed, absent: c.absent };
    const exposures = seal.exposures !== null && (seal.kind === 'opened' || seal.kind === 'changed') ? ` ${c.exposuresHover(num(ctx, seal.exposures))}` : '';
    const changedHover = [when ? c.openedHover(when) : '', changed ? c.changedHover(changed) : `${c.changed}.`].filter(Boolean).join('\n');
    const hovers: Record<string, string> = { sealed: c.sealedHover(num(ctx, seal.rows)), opened: c.openedHover(when) + exposures, changed: changedHover + exposures,
      absent: c.absentHover };
    return el('span', { className: `ht-pill ht-pill-seal ht-pill-${seal.kind}`, 'data-pill': 'seal', 'data-seal': seal.kind,
      title: hovers[seal.kind], text: `${labels[seal.kind]}${seal.demo ? c.demo : ''}` });
  }

  function defensiblePill(ctx: any, d: any) {
    const c = C().defensible;
    const open = ctx.popover() === 'def';
    return el('button', { type: 'button', className: `ht-pill ht-pill-def ht-pill-def-${d.kind}`, 'data-pill': 'defensible',
      'data-defensibility': d.kind, 'data-popover-opener': 'def', 'data-focus-id': 'pill:defensible',
      'aria-haspopup': 'dialog', 'aria-expanded': open ? 'true' : 'false', 'aria-controls': 'ht-pop-def',
      text: c[d.kind](num(ctx, d.count)), onclick: () => ctx.togglePopover('def') });
  }

  function automationPill(a: any) {
    if (!a) return null;
    const c = C().automation;
    return el('span', { className: 'ht-pill ht-pill-auto', 'data-pill': 'automation', 'data-automation': a.state,
      title: c.hover[a.variant] || '', text: c[a.state] });
  }

  /** The text of a limit item: the engine's junior text in the panel language, else the panel's words. */
  function limitWords(ctx: any, id: any) {
    const snap = ctx.snapshot || {};
    const lang = ctx.language();
    const texts = snap.texts || {};
    const own = texts[lang] && texts[lang].limits && texts[lang].limits[id];
    if (own) return { text: own, lang };
    const other = ['en', 'fr'].find((l: any) => l !== lang && texts[l] && texts[l].limits && texts[l].limits[id]);
    if (other) return { text: texts[other].limits[id], lang: other };
    const top = arr((snap.notYetDefensible || {}).top).find((i: any) => i.id === id);
    if (top && top.juniorText) return { text: top.juniorText, lang: snap.language || 'en' };
    return { text: (J().limitText && J().limitText[id]) || J().limitFallback(id), lang };
  }

  function defensibilityPopover(ctx: any, d: any) {
    const c = C().defensible;
    const texts = (ctx.snapshot || {}).texts || {};
    const lang = ctx.language();
    const note = (texts[lang] && texts[lang].defensibility_note) || null;
    const checklist = arr(d.checklist);
    return el('div', { className: 'ht-pop', id: 'ht-pop-def', role: 'dialog', tabindex: '-1', 'data-popover': 'def',
      'aria-labelledby': 'ht-pop-def-h' }, [
      el('h3', { id: 'ht-pop-def-h', text: c.headings[d.kind] }),
      // R65 (lot 2026-10-28): what "defensible" means, then the engine's list, a tick on what is
      // done when the engine says so, "not an alarm" while the study is on its way.
      // The engine's note (`texts.<lang>.defensibility_note`, CLI-CONTRACT §18.7) when it has one,
      // else the panel's words; its checklist `defensibility.checklist` ticks what is done.
      el('p', { className: 'ht-def-meaning', 'data-def-meaning': true, text: (note && note.meaning) || c.meaning }),
      checklist.length ? el('ul', { className: 'ht-def-check', 'data-defensibility-checklist': String(checklist.length) },
        checklist.map((i: any) => el('li', { 'data-check': i.id, 'data-done': String(i.done), className: i.done ? 'ht-def-done' : null }, [
          el('span', { className: 'ht-def-tick', 'aria-hidden': 'true', text: i.done ? '✓ ' : '○ ' }),
          el('span', { className: 'sr-only', text: i.done ? c.doneWord : c.todoWord }),
          (note && note.checklist[i.id]) || c.checklist[i.id] || i.id.replace(/_/g, ' '),
        ]))) : null,
      d.kind === 'pending' ? el('p', { className: 'ht-def-note', 'data-def-note': true, text: (note && note.not_alarm) || c.notAlarm }) : null,
      checklist.length ? el('p', { className: 'ht-def-lead', 'data-def-limits-lead': true, text: note?.limits_lead || c.limitsLead }) : null,
      el('ol', { 'data-defensibility-items': String(d.items.length) }, d.items.map((i: any) => el('li', { 'data-item': i.id }, [
        engine(i.text === null ? limitWords(ctx, i.id) : { text: i.text, lang }),
        i.severity ? [' ', el('span', { className: `ht-tag ht-sev-${i.severity}`, 'data-severity': i.severity, text: c.severity[i.severity] })] : null,
      ]))),
    ]);
  }

  function radioGroup(label: string, name: string, values: [string, string][], current: string, onPick: (value: string) => void, attrs = {}) {
    return el('span', { className: 'ht-rg', role: 'radiogroup', 'aria-label': label, ...attrs }, values.map(([v, text]) =>
      el('button', { type: 'button', role: 'radio', 'aria-checked': v === current ? 'true' : 'false', [`data-${name}`]: v,
        'data-focus-id': `${name}:${v}`, lang: name === 'language' ? v : null, text, onclick: () => onPick(v) })));
  }

  function morePopover(ctx: any, page: any) {
    const c = C();
    const snap = ctx.snapshot;
    const lang = ctx.language();
    const t = ctx.theme();
    const skew = ctx.init.panelContract !== null && (page ? page.header.skew !== ctx.init.panelContract : false);
    return el('div', { className: 'ht-pop ht-pop-more', id: 'ht-pop-more', role: 'dialog', tabindex: '-1', 'data-popover': 'more',
      'data-more-menu': true, 'aria-label': c.more }, [
      el('div', { className: 'ht-grp' }, [el('span', { id: 'ht-lang-l', text: c.language }),
        radioGroup(c.language, 'language', [['en', c.languageNames.en]], lang, (l: any) => ctx.setLanguage(l),
          { 'data-language-toggle': lang, 'aria-labelledby': 'ht-lang-l' })]),
      el('div', { className: 'ht-grp' }, [el('span', { id: 'ht-theme-l', text: c.theme.group }),
        radioGroup(c.theme.group, 'theme', [['auto', c.theme.options.auto], ['dark', c.theme.options.dark], ['light', c.theme.options.light]],
          t, (v: any) => ctx.setTheme(v), { 'aria-labelledby': 'ht-theme-l' })]),
      el('button', { type: 'button', className: 'ht-plain', 'data-refresh': true, 'data-focus-id': 'more:refresh', disabled: ctx.busy ? true : null,
        onclick: () => ctx.refreshAll() }, refreshText(ctx)),
      snap && ctx.init.canSwitch ? el('button', { type: 'button', className: 'ht-plain', 'data-switch-study': true, 'data-stage': 'v1',
        'data-focus-id': 'more:switch', disabled: ctx.busy ? true : null, text: c.switchStudy(folderName(snap.study)),
        onclick: () => ctx.send({ type: 'switch_study' }) }) : null,
      el('button', { type: 'button', className: 'ht-plain', 'data-how': true, 'data-focus-id': 'more:how', text: c.howItWorks,
        onclick: () => ctx.modal({ title: c.howItWorks, body: c.howIntro('v1', 'v2', 'v3').map((text: string) => el('p', { text })) }) }),
      el('p', { className: 'ht-faint ht-stageline', 'data-stage-line': ctx.stage,
        text: c.stageLine(snap && snap.task ? c.tasks[snap.task] : null, ctx.stage) }),
      skew ? el('p', { className: 'ht-faint', 'data-skew': true, text: c.skew }) : null,
    ]);
  }

  /** The age comes from the view clock and the Write sequence comes from the snapshot envelope (G-2). */
  function refreshText(ctx: any) {
    const c = C();
    const snap = ctx.snapshot;
    if (!snap) return c.reading;
    const line = c.refreshLine('\u0000', ctx.writeSequence).split('\u0000');
    return [line[0], el('span', { 'data-literal': 'age', text: ctx.ageText() }), line[1]];
  }

  /** PA-5: the progress bar's tooltip keeps the short name. */
  function segTitle(ctx: any, step: any) {
    const card = step && PARTS('stepcard').cardFor ? PARTS('stepcard').cardFor(ctx, step) : null;
    return card ? card.short : null;
  }
  /** The short name of a progress segment: the step card's, else the read's (journey `steps.list[].short`). */
  function segShort(ctx: any, segment: any) {
    return segTitle(ctx, segment.step) || segment.short || null;
  }

  function progress(ctx: any, page: any) {
    const c = C().progress;
    const p = page.progress;
    const bar = el('div', { className: 'ht-bar', 'aria-hidden': 'true' }, p.groups.map((g: any) => {
      const ph = el('span', { className: 'ht-ph', 'data-moment-bar': g.moment, css: { '--n': String(Math.max(1, g.segments.length)) } },
        g.segments.map((s: any) => el('i', { className: `ht-seg-${s.state}`, 'data-seg': s.step || s.state, title: segShort(ctx, s) })));
      return ph;
    }));
    let label;
    let sr;
    if (p.mode === 'review') {
      const [a, b] = c.review(num(ctx, p.k), num(ctx, p.n));
      label = [el('b', { text: a }), b];
      sr = c.reviewSr(num(ctx, p.k), num(ctx, p.n));
    } else if (p.mode === 'done') {
      label = [el('b', { text: c.done })];
      sr = c.done;
    } else {
      const [a, b] = c.step(num(ctx, p.index), num(ctx, p.total), p.momentTitle);
      label = [el('b', { text: a }), b];
      sr = c.stepSr(num(ctx, p.index), num(ctx, p.total), p.momentTitle);
    }
    return el('div', { className: 'ht-prog', 'data-block': 'progress', 'data-progress': p.mode }, [
      bar, el('span', { className: 'ht-plbl', 'aria-hidden': 'true' }, label), el('span', { className: 'sr-only', text: sr })]);
  }

  /** The chat's planned work while it runs (#589): the step, "command n of N" and the command, with a bar. */
  function running(ctx: any) {
    const r = ctx.progress ? ctx.progress() : null;
    if (!r || !r.total) return null;
    const c = C().running;
    const num2 = (v: any) => ctx.format.number(v, 'int');
    const step = r.stepN && r.stepsTotal ? c.step(num2(r.stepN), num2(r.stepsTotal), r.stepName || '') : (r.stepName || '');
    return el('div', { className: 'ht-running', role: 'status', 'aria-live': 'polite', 'data-running': `${r.index}/${r.total}`, 'data-owner-change': '589' }, [
      el('p', { className: 'ht-run-head', 'data-owner-change': '589' }, [el('b', { text: c.title }), step ? ` ${step}` : '']),
      el('progress', { className: 'ht-run-bar', 'data-owner-change': '589', max: String(r.total), value: String(r.index - 1), 'aria-label': c.command(num2(r.index), num2(r.total)) }),
      el('p', { className: 'ht-run-line', 'data-owner-change': '589' }, [c.command(num2(r.index), num2(r.total)), r.command ? ': ' : '',
        r.command ? el('code', { text: r.command, 'data-owner-change': '589' }) : null]),
    ]);
  }

  function header(ctx: any, page: any) {
    const c = C();
    const snap = ctx.snapshot;
    const t: "auto" | "dark" | "light" = ctx.theme();
    const hc = ctx.highContrast();
    const name = snap ? folderName(snap.study) : '';
    const themeLabel = `${c.theme.label(c.theme.states[t])}${hc ? ` · ${c.theme.highContrast}` : ''}`;
    const next = { auto: 'dark', dark: 'light', light: 'auto' }[t];
    const pop = ctx.popover();
    const h = page ? page.header : null;
    return el('header', { className: 'ht-top', 'data-block': 'header' }, [
      el('h1', { className: 'sr-only', text: c.title }),
      el('div', { className: 'ht-headrow' }, [
        el('span', { className: 'ht-studyname', title: snap ? snap.study : null, 'data-study-name': true,
          'aria-busy': snap ? null : 'true', text: name || c.reading }),
        el('span', { className: 'ht-btns' }, [
          el('button', { type: 'button', className: 'ht-ib', 'data-theme-control': t, 'data-focus-id': 'theme', 'aria-label': themeLabel,
            title: c.theme.hover, onclick: () => ctx.setTheme(next) }, [themeIcon(t)]),
          el('button', { type: 'button', className: 'ht-ib', 'data-more': true, 'data-popover-opener': 'more', 'data-focus-id': 'more',
            'aria-haspopup': 'dialog', 'aria-expanded': pop === 'more' ? 'true' : 'false', 'aria-controls': 'ht-pop-more',
            'aria-label': c.more, text: '⋯', onclick: () => ctx.togglePopover('more') }),
        ]),
        h && !ctx.loadError() ? el('div', { className: 'ht-pills' }, [
          sealPill(ctx, h.seal), defensiblePill(ctx, h.defensibility), automationPill(h.automation),
          ctx.reviewer ? el('span', { className: 'ht-pill ht-pill-reviewer', 'data-pill': 'reviewer', text: c.reviewer }) : null,
        ]) : null,
      ]),
      page && !ctx.loadError() ? progress(ctx, page) : null,
      running(ctx),
      page && !ctx.loadError() ? automaticReview(ctx) : null,
      pop === 'more' ? morePopover(ctx, page) : null,
      pop === 'def' && h ? defensibilityPopover(ctx, h.defensibility) : null,
    ]);
  }

  // --- To handle (§6.3) ---------------------------------------------------------------------------


  function activityWords(ctx: any, activity: any) {
    const a = C().activities;
    const id = String(activity || '');
    return a[id] || (id.startsWith('eda.') ? a.eda : id.startsWith('diag.') ? a.diag : a.other);
  }

  function todoBlock(ctx: any, page: any) {
    const c = C();
    const items = [...page.todo];
    const checks = ctx.atLeast('v1') ? ctx.data('check') : null;
    const findings = checks && checks.model && !checks.model.clean ? arr(checks.model.findings).filter((f: any) => f.severity === 'error') : [];
    if (findings.length) items.push({ kind: 'checks', anchor: 'todo:checks', findings });
    if (!items.length) return null;
    // The journey's plan: its steps, each by its short name (the companion's `plan` rows).
    const planIds = arr(ctx.snapshot.steps && ctx.snapshot.steps.list).map((s: any) => ({ id: s.step, title: s.short || s.name }));
    const stepTitle = (run: { step: string | null; activity: string }) => {
      const step = run.step ?? HT.pageModel.stepOf(run.activity, planIds.map((p: any) => p.id));
      const row = planIds.find((p: any) => p.id === step);
      return row ? shortName(row.id, row.title) : activityWords(ctx, run.activity);
    };
    const lis = [] as any[];
    for (const item of items) {
      if (item.kind === 'execution') {
        for (const run of item.runs) {
          const what = activityWords(ctx, run.activity);
          const body = run.state === 'late' ? c.run.lateBody(what) : c.run.body(what);
          const details = run.text && run.text !== body ? el('details', { className: 'ht-details' }, [
            el('summary', { text: c.details }), engine({ text: run.text, lang: 'en' }, 'p'),
          ]) : null;
          lis.push(el('li', { 'data-anchor': item.anchor, 'data-todo': 'execution', 'data-execution-card': run.executionId }, run.state === 'late'
            ? [el('b', { text: c.run.late(stepTitle(run)) }), el('br'), body, details]
            : [el('b', { text: c.run.interrupted(stepTitle(run)) }), el('br'), body, details,
              el('div', { className: 'ht-acts' }, [copyButton(ctx, { kind: 'execution', id: run.executionId }, c.run.question(what),
                { 'data-ask-execution': run.executionId })])]));
        }
      } else if (item.kind === 'deliverables') {
        const snap = ctx.snapshot;
        const revs = arr(item.artifacts).map((a: any) => a.revision).filter(Number.isInteger);
        const from = revs.length ? Math.min(...revs) : null;
        // R34 (lot P): only a rendered deliverable gone stale, or a failed render, is listed.
        const failed = item.status === 'failed';
        const label = failed ? (item.artifacts.length === 1 ? c.deliverablesFailedOne[item.artifacts[0].name] : c.deliverablesFailedItem)
          : item.artifacts.length === 1 ? c.deliverablesOne[item.artifacts[0].name] : c.deliverablesItem;
        const o = ctx.outcome('render');
        const working = ctx.busy && ctx.busyTarget === 'render';
        lis.push(el('li', { 'data-anchor': item.anchor, 'data-todo': 'deliverables',
          title: arr(item.artifacts).map((a: any) => str(a.juniorMessage)).filter(Boolean).join(' ') || null }, [
          el('b', { text: label }), el('br'),
          failed ? c.deliverablesFailed
            : from !== null && from < snap.write_sequence ? c.deliverablesBody(num(ctx, from), num(ctx, snap.write_sequence)) : c.deliverablesBodyUnknown,
          el('div', { className: 'ht-acts' }, [item.regenerate && !ctx.reviewer
            ? el('button', { type: 'button', className: 'ht-act', 'data-write': 'render', 'data-stage': 'v1', disabled: ctx.busy ? true : null,
              'aria-busy': working ? 'true' : null, text: working ? HT.copy.core.working : c.regenerate,
              onclick: () => { if (!ctx.busy) ctx.send({ type: 'render' }); } })
            : el('span', { className: 'ht-off', text: c.askInChat })]),
          o ? (PARTS('overview').renderOutcomeW5 ? PARTS('overview').renderOutcomeW5(o, ctx) : ctx.renderOutcome(o)) : null,
        ]));
      } else if (item.kind === 'sources' || item.kind === 'integrity') {
        const words = limitWords(ctx, item.limit.id);
        lis.push(el('li', { 'data-anchor': item.anchor, 'data-todo': item.kind }, [
          el('b', { text: c[item.kind] }), el('br'), engine(words),
          item.limit.text && item.limit.text !== words.text ? el('details', { className: 'ht-details' }, [
            el('summary', { text: c.details }), el('p', { className: 'muted', text: item.limit.text })]) : null]));
      } else if (item.kind === 'reopened') {
        lis.push(el('li', { 'data-anchor': item.anchor, 'data-todo': item.kind }, [
          el('b', { text: c.contents.reopened }),
          ...item.decisions.map((decision: any) => el('p', { text: decision.text })),
        ]));
      } else if (item.kind === 'checks') {
        lis.push(el('li', { 'data-anchor': item.anchor, 'data-todo': 'checks' }, [
          el('b', { text: c.checks }), PARTS('overview').findings ? PARTS('overview').findings(ctx, item.findings) : null]));
      }
    }
    return el('section', { className: 'ht-todo', 'data-block': 'todo', 'aria-labelledby': 'ht-todo-h' }, [
      el('h2', { id: 'ht-todo-h', text: c.todo(num(ctx, lis.length)) }), el('ul', {}, lis)]);
  }

  // --- Since your last visit (§6.4, v1) --------------------------------------------------------------

  function sinceBlock(ctx: any, page: any) {
    if (!page.since) return null;
    const c = C();
    // The read's changes since the panel's previous read (journey `since`), one per line.
    const n = arr(ctx.snapshot.since).length;
    return ctx.fold('since', { summary: [c.since, el('span', { className: 'ht-count', text: c.sinceCount(n, num(ctx, n)) })],
      className: 'ht-since ht-p', attrs: { 'data-block': 'since', 'data-stage': 'v1' } },
    () => (PARTS('overview').since ? PARTS('overview').since(ctx) : sinceLines(ctx)));
  }

  function sinceLines(ctx: any) {
    const c = C();
    const items = arr(ctx.snapshot.since);
    const record = items.flatMap((item: any, index: number) => {
      const text = str(item?.engine_text);
      return text ? [el('li', { 'data-engine-text': `digest:${index}` }, [engine({ text, lang: 'en' })])] : [];
    });
    const { GROUP_OF_KIND, GROUP_ORDER, groups } = J();
    // The pinned digest groups its lines and orders each group newest first.
    const grouped = items.map((item: any, index: number) => {
      const kind = str(item?.kind);
      const group = Object.hasOwn(GROUP_OF_KIND, kind) ? GROUP_OF_KIND[kind] : 'other';
      return { item, index, kind, group };
    }).sort((a, b) => GROUP_ORDER.indexOf(a.group) - GROUP_ORDER.indexOf(b.group) || b.index - a.index);
    const rows = grouped.map(({ item, kind, group }) => el('li', {
      className: 'ov-digest-item', 'data-digest-item': kind, 'data-group': group, 'data-text': str(item?.text),
    }, [el('span', { className: `ht-tag ht-tag-${group}`, 'data-chip': group, text: groups[group] }), ' ',
      engine({ text: str(item?.text), lang: 'en' }, 'span', { 'data-digest-text': true }),
      item?.from_panel === true ? [' · ', el('span', { 'data-from-panel': true, text: c.fromPanel })] : null]));
    const previewCount = 4;
    return el('div', { className: 'ov-since', 'data-ov': 'since' }, [
      el('ul', { className: 'ov-digest', 'data-digest': true }, rows.slice(0, previewCount)),
      rows.length > previewCount ? el('details', { className: 'ov-digest-more', 'data-digest-more': true }, [
        el('summary', { text: c.sinceShowAll(rows.length) }),
        el('ul', { className: 'ov-digest' }, rows.slice(previewCount)),
      ]) : null,
      record.length ? el('details', { className: 'ht-details', 'data-digest-details': true }, [
        el('summary', { text: c.sinceEngineRecord }), el('ul', {}, record),
      ]) : null,
    ]);
  }

  // --- Now (§6.5) -----------------------------------------------------------------------------------

  function heading(now?: any, c?: any) {
    if (now.kind === 'done') return c.claim;
    if (now.kind === 'review') return c.nowReview;
    const title = now.title || '';
    return now.first ? c.nowFirst(title) : c.now(title);
  }

  /** The question, the engine's options as plain text, their note, the copy button (parts 2-5). */
  function questionParts(ctx?: any, now?: any) {
    const c = C();
    const about = { kind: now.kind === 'review' || now.kind === 'reopened' ? 'decision' : 'step', id: now.step || 'done' };
    // The button copies the question "The chat waits for" shows, so the person answers that pause in the chat (#586); a step
    // with no pause question keeps the panel's own question for the step.
    const asked = now.question && typeof now.question.text === 'string' && now.question.text.trim() ? now.question.text : null;
    const copy = el('div', { className: 'ht-acts' }, [copyButton(ctx, about, asked ?? askQuestion(now.step, now.kind, now.title, ctx.snapshot.task))]);
    // HON-9: an engine without the question (P1 §17.2.3) still gets "Copy the question", with
    // the panel's own question for the step.
    if (!now.question && !now.options.length) return now.step || now.kind === 'done' ? [copy] : [];
    return [
      now.question ? el('p', { className: 'ht-who', text: c.waitsFor }) : null,
      now.question ? el('h3', { className: 'ht-question', 'data-question': true }, [engine(now.question)]) : null,
      now.options.length ? el('ul', { className: 'ht-opts', 'data-options': true, 'aria-label': c.optionsLead,
        lang: now.optionsLang !== ctx.language() ? now.optionsLang : null }, [
        el('li', { className: 'ht-opts-lead', 'aria-hidden': 'true', text: c.optionsLead }),
        ...now.options.map((o: any) => el('li', { 'data-option': o.id, text: o.label }))]) : null,
      now.optionsNote ? el('p', { className: 'ht-opts-note', 'data-options-note': true }, [engine(now.optionsNote)]) : null,
      copy,
    ];
  }

  function limitLine(ctx?: any, now?: any) {
    const c = C();
    if (!now.limit) return null;
    const text = now.limit.kind === 'step1' ? c.limitStep1 : now.limit.kind === 'review' ? c.limitReview
      : now.limit.kind === 'step' ? (FIG() ? FIG().limits[now.limit.step] : null) || null : null;
    if (now.limit.kind === 'step' && !text) return null;
    return el('p', { className: 'ht-limit', 'data-limit': now.limit.kind }, [text || engine({ text: now.limit.text, lang: now.limit.lang })]);
  }

  function nextLine(now?: any) {
    const c = C();
    if (!now.next) return null;
    const why = c.whyNext[now.next.id] || '';
    const [a, b] = c.next(now.next.title, why);
    return el('p', { className: 'ht-next', 'data-next': now.next.id }, [el('b', { text: a }), b]);
  }


  // The fold's body is the decisions view's preview of a proposal's effects (a later ticket); until it is ported, an open fold
  // of a proposal shows nothing rather than the sentence of a review or a reopened step.
  function effectsFold(ctx: any, now: any) {
    const c = C();
    if (!now.effects) return null;
    return ctx.fold('effects', { summary: c.effects, className: 'ht-p', attrs: { 'data-stage': 'v1' } }, () => {
      if (now.effects.proposalId && now.kind !== 'review' && PARTS('decisions').effects) return PARTS('decisions').effects(ctx, now.proposal);
      if (now.kind === 'proposal') return null;
      return el('p', { 'data-effects-fixed': now.kind, text: now.kind === 'review' ? c.effectsReview : c.effectsReopened });
    });
  }

  // Lot 2026-10-28 (PA-1, PA-2): the kinds of Now drawn as the step card's four blocks when the
  // digest carries step cards; the others (a review, a reopened step, a hold, an interrupted
  // run, the end) keep their own card.
  const CARD_KINDS = ['proposal', 'question', 'choice', 'run', 'data_card', 'blocked'];

  function nowBlock(ctx?: any, page?: any) {
    const c = C();
    const now = page.now;
    if (now.kind === 'done') {
      return PARTS('done').block ? PARTS('done').block(ctx, page, { questionParts: () => questionParts(ctx, now), engine,
        limitWords: (id: any) => limitWords(ctx, id), writeButton: (op: string, label: string, attrs?: any) => writeButton(ctx, op, label, attrs) }) : [];
    }
    const learn = PARTS('learn');
    const sc = PARTS('stepcard');
    if (ctx.atLeast('v2') && sc.now && CARD_KINDS.includes(now.kind) && sc.cardFor(ctx, now.step)) {
      const four = sc.now(ctx, page, { questionParts: () => questionParts(ctx, now), extras: [
        ctx.atLeast('v3') && ctx.learningLayer && learn.prediction ? learn.prediction(ctx, now.step) : null,
        effectsFold(ctx, now)] });
      if (four) return four;
    }
    return [el('section', { className: 'ht-now', 'data-block': 'now', 'data-anchor': 'now', 'data-now': now.kind,
      'data-now-step': now.step || '', 'aria-labelledby': 'ht-now-h' }, [
      el('h2', { id: 'ht-now-h', text: heading(now, c) }),
      ...questionParts(ctx, now),
      // §5 (lot 2026-10-28): before the figures' stage, block 2's questions as text.
      !ctx.atLeast('v2') && sc.questions ? sc.questions(ctx, now.step) : null,
      // The contexts of a review, a reopened step, a hold and an interrupted run come with later tickets (T34, wave 5).
      // R39-R45, R53 (lot P): the figures behind the step, inline, from v2.
      ctx.atLeast('v2') && PARTS('figures').nowFigures ? PARTS('figures').nowFigures(ctx, now) : null,
      // NOW-7, EV-7: at the opening of the final test, its card (sealed rows, what must be
      // confirmed first, "a chat act"), from v2; it holds no control.
      now.step === 'final_test' && ctx.atLeast('v2') && PARTS('evidence').finalTest ? PARTS('evidence').finalTest(ctx) : null,
      ctx.atLeast('v3') && ctx.learningLayer && learn.prediction ? learn.prediction(ctx, now.step) : null,
      effectsFold(ctx, now),
      ctx.atLeast('v1') && ctx.snapshot.mode && PARTS('decisions').mode && ['proposal', 'choice', 'review', 'reopened'].includes(now.kind)
        ? ctx.fold('answer-rules', { summary: c.answerRules, className: 'ht-p', attrs: { 'data-stage': 'v1' } }, () => PARTS('decisions').mode(ctx))
        : null,
      limitLine(ctx, now),
      nextLine(now),
    ])];
  }


  // --- the path (§6.6) -------------------------------------------------------------------------------

  // The ledger line as the companion composed it (media/views/page.js, ledgerLine, at 4ef4925).
  function ledgerLine(ctx: any, page: any) {
    const c = C().ledger;
    const ledger = page.path.ledger;
    if (!ledger) return [c.absent];
    const looks = ledger.targetLooks?.total ?? 0;
    const tried = ledger.configurations?.tried ?? 0;
    return [el('b', { text: c.label }),
      ledger.finalTest ? c.finalTest(num(ctx, ledger.finalTest.openings), num(ctx, ledger.finalTest.max)) : c.noFinalTest, ' · ',
      c.looks(looks, num(ctx, looks)), ledger.targetLooks?.sample > 0 && looks > 0 ? c.preview : '',
      tried > 0 ? c.tried(num(ctx, tried)) : '',
      tried > 0 && ledger.configurations.reference ? c.reference : ''];
  }

  function ledgerBlock(ctx: any, page: any) {
    return ctx.fold('ledger', { summary: ledgerLine(ctx, page), className: 'ht-ledger ht-p',
      attrs: { 'data-anchor': 'path', 'data-ledger': true }, summaryAttrs: { 'data-ledger-line': true } },
    () => el('div', { className: 'ht-ledger-body' }, [el('p', { className: 'ht-faint', text: C().ledger.split })]));
  }

  // The old engine gave Data and Models no headline, so the companion drew its fallback words for them
  // (media/views/page.js, stepValue, at 4ef4925). The core's value words carry those same words.
  const FALLBACK_HEADLINES = new Set(['discover_data', 'models']);

  // The step's line joins the value's segments as one text; their citations stay in the read.
  function stepValue(line: any) {
    const value = line.value;
    const text = Array.isArray(value) ? value.map((segment: any) => str(segment?.text)).join('') : str(value);
    if (!text) return '';
    return FALLBACK_HEADLINES.has(line.id) ? el('span', { 'data-headline-fallback': line.id, text }) : engine({ text });
  }

  // The companion's badge of a step that is not plainly done (media/views/page.js, stepBadge, at 4ef4925).
  function stepBadge(line: any) {
    const kind = ['auto', 'computed', 'again', 'stale', 'held', 'delegated'].includes(line.state) ? line.state : null;
    return kind ? el('span', { className: `ht-b ht-b-${kind}`, 'data-badge': kind, text: C().badges[kind] }) : null;
  }

  // A step's Decision history, in its review form, when the step has a recorded answer (media/views/page.js, stepExtras,
  // at 4ef4925).
  function decisionHistory(ctx: any, line: any) {
    return line.history.length && PARTS('decisions').history ? PARTS('decisions').history(ctx, line) : null;
  }

  // The review form ends with the companion's question to the agent about the step (media/views/page.js, stepExtras, at 4ef4925).
  function askAbout(ctx: any, line: any) {
    if (!ctx.atLeast('v1') || !HT.askButton) return null;
    return el('p', { className: 'ht-small-links' }, [HT.askButton(ctx, { kind: 'step', id: line.id }, line.title,
      { label: C().askStep, stage: 'v1', attrs: { 'data-ask-step': line.id } })]);
  }

  function heldConditions(line: any) {
    return line.holds.map((hold: any) => el('div', { 'data-condition': hold.declared_deviation_id }, [
      el('span', { text: C().contents.hold }), el('blockquote', { text: hold.text })]));
  }

  const drawsPath = (ctx: any, page: any) => page.path.phases.length > 0 && Boolean(PARTS('stepcard').cards?.(ctx));

  function pathBlock(ctx: any, page: any) {
    if (!drawsPath(ctx, page)) return null;
    return PARTS('stepcard').path(ctx, page, {
      stepValue,
      stepBadge,
      stepExtras: (line: any) => [decisionHistory(ctx, line), ...heldConditions(line), askAbout(ctx, line)],
      ledger: () => ledgerBlock(ctx, page),
    });
  }

  // --- the page ----------------------------------------------------------------------------------------

  function loadingMain() {
    const c = C();
    return el('main', { id: 'main', 'aria-busy': 'true' }, ['now', 'path', 'tools'].map((b: any) =>
      el('section', { className: 'ht-skeleton', 'data-block': b, 'aria-busy': 'true' }, [el('p', { className: 'muted', text: c.reading })])));
  }

  function errorMain(ctx: any) {
    const core = HT.copy.core;
    const e = ctx.loadError();
    return el('main', { id: 'main' }, [el('div', { className: 'card alert ht-error-state', role: 'alert', 'data-load-error': true }, [
      el('p', { className: 'title', text: core.loadErrorTitle }),
      el('p', { 'data-next-step': true, text: core.loadErrorNext }),
      ctx.snapshot ? el('p', { className: 'muted', 'data-last-read': true, text: core.lastRead(ctx.writeSequence) }) : null,
      el('button', { type: 'button', 'data-retry': true, text: core.retry, onclick: () => ctx.refreshAll() }),
      el('details', { className: 'ht-details' }, [el('summary', { text: core.loadErrorDetail }),
        el('p', { 'data-error-message': true, text: e.message }), e.detail ? el('pre', { text: e.detail }) : null]),
    ])]);
  }

  function footer(ctx: any, page: any) {
    const c = C();
    const skew = page && ctx.init.panelContract !== null && page.header.skew !== ctx.init.panelContract;
    return el('footer', { className: 'ht-footer' }, [el('p', { text: c.footer }),
      skew ? el('p', { className: 'ht-faint', 'data-skew': true, text: c.skew }) : null]);
  }

  function criterionRevision(ctx: any) {
    const revision = ctx.snapshot.criterion_revision;
    if (!revision || revision.status !== 'exploratory' || typeof revision.note !== 'string') return null;
    return el('table', { 'data-block': 'criterion-revision' }, [
      el('caption', { text: C().claim }),
      el('tbody', {}, [
        el('tr', {}, [el('th', { scope: 'row', text: 'Conclusion' }), el('td', { text: revision.status })]),
        el('tr', {}, [el('td', { colSpan: 2, text: revision.note })]),
        typeof revision.criterion === 'string' ? el('tr', {}, [el('td', { colSpan: 2, text: revision.criterion })]) : null,
      ]),
    ]);
  }

  function automaticReview(ctx: any) {
    const message = ctx.snapshot.automation?.message;
    return typeof message === 'string' && message
      ? el('p', { className: 'card alert', role: 'status', 'data-automation-review': true, text: message })
      : null;
  }

  // A read without moments or step cards draws no Path: delegation and held conditions are listed on their own.
  function pathConditions(ctx: any, page: any) {
    if (drawsPath(ctx, page)) return null;
    const marked = arr(ctx.snapshot.steps?.list)
      .filter((step: any) => step.decision?.basis === 'delegated' || arr(step.holds).length);
    if (!marked.length) return null;
    return el('section', { 'data-anchor': 'path', 'data-block': 'path' }, [
      el('h2', { text: C().anchors.path }),
      el('ol', {}, marked.map((step: any) => el('li', { 'data-anchor': `path:${step.step}` }, [
        el('strong', { text: step.name }),
        step.decision?.basis === 'delegated' ? el('span', { 'data-basis': 'delegated', text: C().badges.delegated }) : null,
        ...arr(step.holds).map((hold: any) => el('div', { 'data-condition': hold.declared_deviation_id }, [
          el('span', { text: C().contents.hold }), el('blockquote', { text: hold.text }),
        ])),
      ]))),
    ]);
  }

  function deliveryState(ctx: any, receipt: any) {
    const c = C();
    if (receipt.status === 'current') return c.deliveryUpToDate;
    return Number.isSafeInteger(receipt.stale_since_sequence)
      ? c.deliveryOutOfDate(ctx.format.number(receipt.stale_since_sequence, 'int')) : c.deliveryStale;
  }

  function deliveryFiles(ctx: any) {
    const receipts = Array.isArray(ctx.snapshot.deliverables) ? ctx.snapshot.deliverables : [];
    const canWrite = ctx.init.writesAvailable && !ctx.reviewer;
    const c = C();
    const drawer = ctx.fold('t-deliverables', {
      summary: c.drawers.deliverables, className: 'ht-drawer ht-p',
      attrs: { 'data-drawer': 'deliverables', 'data-anchor': 'tools:deliverables' },
    }, () => el('div', { className: 'ht-drawer-body' }, [
      receipts.length ? el('ul', {}, receipts.map((receipt: any) => el('li', { 'data-deliverable': receipt.name }, [
        ...arr(receipt.files).flatMap((file: any, index: number) => {
          const label = `t-delivery-${receipt.name}-${index}`;
          return [
            el('p', { id: label, text: file.name, title: file.sha256 }),
            typeof receipt.locator === 'string'
              ? el('button', { text: c.deliveryFileOpen, 'aria-describedby': label,
                  onclick: () => ctx.send({ type: 'open_delivery', receipt: receipt.locator, fileName: file.name }) })
              : null,
          ];
        }),
        el('p', { text: deliveryState(ctx, receipt) }),
        canWrite ? null : el('p', { text: c.askInChat }),
      ]))) : PARTS('drawers').notGenerated ? PARTS('drawers').notGenerated(ctx) : null,
      canWrite ? el('div', { className: 'ht-acts' }, [
        writeButton(ctx, 'W5', c.regenerate), writeButton(ctx, 'W7', 'Export the handoff pack'),
      ]) : null,
    ]));
    return drawer;
  }


  function writeButton(ctx: any, op: string, label: string, attrs: any = {}) {
    const outcome = ctx.outcome(op);
    return [
      el('button', { type: 'button', text: label, 'data-write': op, disabled: ctx.busy ? true : null, ...attrs,
        onclick: () => ctx.send({ type: 'run_panel_write', op, revision: ctx.snapshot.write_sequence }) }),
      op === 'W5' && outcome?.kind === 'ok'
        ? el('p', { role: 'status', 'data-outcome': 'ok', 'data-op': op, text: 'Regenerated the lesson.' })
        : ctx.renderOutcome(outcome),
    ];
  }

  // The companion's data drawer from v2 (media/views/page.js, toolsBlock): the data card (media/views/overview.ts), then
  // "Run another chart" for a panel that writes.
  function dataDrawer(ctx: any, page: any) {
    if (!ctx.atLeast('v2')) return null;
    const c = C();
    const canWrite = ctx.init.writesAvailable && !ctx.reviewer;
    const afterSplit = arr(ctx.snapshot.steps?.list).some((step: any) => step.step === 'split' && step.state === 'done');
    return ctx.fold('t-data', { summary: c.drawers.data, className: 'ht-drawer ht-p',
      attrs: { 'data-drawer': 'data', 'data-anchor': 'tools:data', 'data-stage': 'v2' } }, () => el('div', { className: 'ht-drawer-body' }, [
      ...(PARTS('drawers').data ? PARTS('drawers').data(ctx, page) : []),
      !afterSplit ? el('p', { className: 'ht-off', 'data-chart-after-split': true, text: c.anotherChartLater })
        : canWrite ? [el('div', { className: 'ht-acts' }, writeButton(ctx, 'W4', 'Run another chart')),
          el('p', { className: 'ht-faint', 'data-chart-filed': true, text: c.anotherChartFiled })] : null,
    ]));
  }

  // The companion's What if? drawer from v2, once the read holds saved predictions to replay (media/views/whatif.ts).
  function whatifDrawer(ctx: any) {
    if (!ctx.atLeast('v2') || !PARTS('whatif').available?.(ctx.snapshot)) return null;
    return ctx.fold('t-whatif', { summary: C().drawers.whatif, className: 'ht-drawer ht-p',
      attrs: { 'data-drawer': 'whatif', 'data-anchor': 'tools:whatif', 'data-stage': 'v2' } }, () => PARTS('whatif').body(ctx));
  }

  // The companion's page model lists the notions drawer from v3 with the learning layer on (lib/models/page.js).
  function notionsDrawer(ctx: any, page: any) {
    if (!ctx.atLeast('v3') || ctx.learningLayer === false) return null;
    return ctx.fold('t-notions', { summary: C().drawers.notions, className: 'ht-drawer ht-p',
      attrs: { 'data-drawer': 'notions', 'data-anchor': 'tools:notions', 'data-stage': 'v3' } },
    () => (PARTS('learn').notions ? PARTS('learn').notions(ctx, page) : null));
  }

  function howItWorks(ctx: any) {
    const c = C();
    return ctx.fold('t-how', { summary: c.howItWorks, className: 'ht-drawer ht-p', attrs: { 'data-anchor': 'tools:how', 'data-how-panel': true } },
      () => el('div', { className: 'ht-drawer-body' }, c.howIntro('v1', 'v2', 'v3').map((t: any) => el('p', { text: t }))));
  }

  // The companion's order of the drawers: The data, What if?, My notions, Deliverables, then "How this panel works".
  function toolsBlock(ctx: any, page: any) {
    const drawers = [dataDrawer(ctx, page), whatifDrawer(ctx), notionsDrawer(ctx, page), deliveryFiles(ctx), howItWorks(ctx)].filter(Boolean);
    return el('section', { className: 'ht-tools', 'data-block': 'tools', 'aria-labelledby': 'ht-tools-h' }, [
      el('h2', { id: 'ht-tools-h', text: C().tools }), ...drawers,
    ]);
  }

  function render(snapshot: any, ctx: any) {
    const page = ctx.page;
    // Lot P (R51): the read-only What if? editor tab draws What if? only.
    if (ctx.init.surface === 'whatif' && PARTS('figures').whatifTab) return PARTS('figures').whatifTab(ctx);
    if (ctx.loadError()) return [header(ctx, page), errorMain(ctx), footer(ctx, null)];
    if (!snapshot || !page) return [header(ctx, null), loadingMain(), footer(ctx, null)];
    // The blocks of `main` are added by the tickets that port them (T28, T29, T34, T38).
    const main = el('main', { id: 'main' }, PAGE_BLOCKS.map((block: any) => block(ctx, page)));
    return [header(ctx, page), main, footer(ctx, page)];
  }

  // The blocks of `main`, in the companion's order; each returns a node, a list of nodes or null.
  const PAGE_BLOCKS: any[] = [todoBlock, sinceBlock, nowBlock, criterionRevision, pathBlock, pathConditions, toolsBlock];

  HT.register('page', { stage: 'v0', outcomes: ['W4', 'W5', 'W7'], render });
})(Hypotrail);
