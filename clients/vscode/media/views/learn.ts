// The learning parts of the page, ported from the companion's media/views/learn.js at 4ef4925, placed by the page view through
// `Hypotrail.parts.learn`:
//
// - notions(ctx, page): the body of the "My notions" drawer, the notions met so far (the term first, then what it means in this
//   Study), then the concept card of the step that waits, collapsed after its second sighting ("Show the concept"), and the
//   "Hide concept cards" control. The sightings and that preference live in the extension's globalState through `learn_set`.
// - prediction(ctx, step): "Predict before you look" in Now at the step it belongs to, from the read's `predictions` (`learn.json`
//   with the core's filled reveal): the question, its choices, then after an answer "What the study shows" beside it. The answer
//   is kept on this computer only (`learn_set` to the extension's globalState), never sent to the CLI, the chat or the Study.
//
// The data is the read itself, no other load: the panel's read lists `journey.notions` in the order the core met them, and a read
// without them falls back to `journey.glossary`, the terms of the current screen. The concept card is the pause's `explain`. No
// card or notion is ever shown as a decision, and every study text is set as text. With the learning layer off, none of these
// parts is drawn.
(() => {
  type Child = Node | string | null | undefined | false | Child[];
  type Ctx = {
    el?: (tag: string, attrs?: Record<string, unknown>, children?: Child[]) => HTMLElement;
    send?: (message: Record<string, unknown> & { type: string }) => boolean;
    rerender?: () => void;
  };
  type Namespace = {
    el(tag: string, attrs?: Record<string, unknown>, children?: Child[]): HTMLElement;
    copy: Record<string, any>;
    protocol: { validateOutgoing(value: unknown): (Record<string, unknown> & { type: string }) | null };
    terms: {
      mark(text: string, id: string): HTMLElement;
      shown(value: unknown): string | null;
      segments(value: unknown): Child[] | null;
      configure(init: { learningLayer?: unknown }): void;
      setGlossary(glossary: unknown): void;
      glossary(): Record<string, { term: string; definition: string; cited_example?: unknown }>;
      active(): boolean;
    };
    register?: (name: string, def: Record<string, unknown>) => void;
    askButton?: (ctx: Ctx, about: { kind: string; id: string }, shown: string) => HTMLElement | null;
    parts?: Record<string, unknown>;
  };
  const HT = Hypotrail as unknown as Namespace;
  const SEEN_AFTER_MS = 2000;
  const COLLAPSE_AFTER = 2;

  const local = {
    learn: { prefs: { hideCards: false } as { hideCards?: boolean }, seen: {} as Record<string, number>, predictions: {} as Record<string, string> },
    journey: null as Record<string, any> | null,
    task: 'regression',
    counted: new Set<string>(),       // cards counted in this panel session
    expanded: new Set<string>(),      // collapsed cards the person opened again in this session
    observer: null as IntersectionObserver | null,
    timers: new Map<string, ReturnType<typeof setTimeout>>(),
    watched: new Map<string, Element>(), // the card node each id is observed on (one per id)
    ctx: null as Ctx | null,
  };

  const L = () => HT.copy.learn;
  const P = () => HT.copy.page;
  const el = (tag: string, attrs: Record<string, unknown> = {}, children: Child[] = []) => HT.el(tag, attrs, children);
  const send = (ctx: Ctx, message: Record<string, unknown> & { type: string }) => (ctx.send ? ctx.send(message) : false);
  const rerender = (ctx: Ctx) => { if (ctx.rerender) ctx.rerender(); };

  // --- concept cards ------------------------------------------------------------------------

  /**
   * The concept card of the step that waits, from the pause's `explain`: segments whose parts the core joins with a "\n\n"
   * segment. The first part is the step's glossary entry, "**{term}**: {definition}"; the others are the step's own texts.
   */
  function concept(journey: Record<string, any>) {
    const pause = journey.pause;
    const step = pause && pause.position ? pause.position.step_id : null;
    const explain: unknown[] = pause && Array.isArray(pause.explain) ? pause.explain : [];
    const parts: unknown[][] = [[]];
    for (const segment of explain) {
      if (segment && typeof segment === 'object' && (segment as { text?: unknown }).text === '\n\n') parts.push([]);
      else parts[parts.length - 1].push(segment);
    }
    const entry = /^\*\*(.+?)\*\*: ([\s\S]+)$/.exec(HT.terms.shown(parts[0]) ?? '');
    if (!step || !entry) return null;
    const [, term, definition] = entry;
    const line = ((journey.steps && journey.steps.list) || []).find((s: any) => s.step === step);
    const id = Object.entries(HT.terms.glossary()).find(([, t]) => t.term === term)?.[0] ?? null;
    const texts = parts.slice(1).map((part) => HT.terms.segments(part));
    return { step, title: line && typeof line.title === 'string' ? line.title : step, term, definition, id, texts };
  }

  function watchSeen(ctx: Ctx, node: Element, cardId: string) {
    if (local.counted.has(cardId) || typeof IntersectionObserver !== 'function') return;
    if (!local.observer) {
      local.observer = new IntersectionObserver((entries) => {
        for (const e of entries) {
          const id = e.target.getAttribute('data-concept-card')!;
          const fully = e.isIntersecting && e.intersectionRatio >= 0.99;
          if (fully && !local.timers.has(id) && !local.counted.has(id)) {
            // Test hook: the card is being seen; its two seconds are running.
            e.target.setAttribute('data-seen-timing', 'true');
            local.timers.set(id, setTimeout(() => {
              local.timers.delete(id);
              // The page re-renders whole: the card on screen now is the one that counts.
              const live = document.querySelector(`[data-concept-card="${id}"]`);
              if (live) live.removeAttribute('data-seen-timing');
              if (local.counted.has(id) || !live) return;
              local.counted.add(id);
              send(local.ctx ?? ctx, { type: 'learn_set', key: 'seen', id });
            }, SEEN_AFTER_MS));
          } else if (!fully && local.timers.has(id) && e.target.isConnected) {
            e.target.removeAttribute('data-seen-timing');
            clearTimeout(local.timers.get(id));
            local.timers.delete(id);
          }
        }
      }, { threshold: [0, 0.99, 1] });
    }
    const previous = local.watched.get(cardId);
    if (previous && previous !== node) local.observer.unobserve(previous);
    local.watched.set(cardId, node);
    local.observer.observe(node);
  }

  function card(ctx: Ctx, c: NonNullable<ReturnType<typeof concept>>) {
    const t = L();
    const cardId = `${local.task}:${c.step}`;
    const count = local.learn.seen[cardId] || 0;
    if (count >= COLLAPSE_AFTER && !local.expanded.has(cardId)) {
      return el('p', { 'data-concept-card-link': cardId, 'data-nav': `step:${c.step}` }, [
        el('button', { type: 'button', className: 'ht-link', text: t.showConcept(c.term),
          onclick: () => { local.expanded.add(cardId); rerender(ctx); } })]);
    }
    const node = el('article', { className: 'card ht-concept', 'data-concept-card': cardId, 'data-nav': `step:${c.step}`,
      'data-seen-timing': local.timers.has(cardId) ? 'true' : null,
      'aria-label': `${t.cardLabel}: ${c.term}` }, [
      el('p', { className: 'ht-tag', text: t.cardLabel }),
      el('h3', {}, [c.id ? HT.terms.mark(c.term, c.id) : c.term]),
      el('p', { className: 'ht-concept-definition', text: c.definition }),
      el('p', { className: 'muted', text: t.cardStep(c.title) }),
      ...c.texts.map((s) => (s ? el('p', {}, s) : null)),
      c.texts.some((s) => !s) ? el('p', { className: 'muted', text: t.cardMissing }) : null,
      el('div', { className: 'ht-row' }, [
        HT.askButton ? HT.askButton(ctx, { kind: 'step', id: c.step }, c.title) : null,
        local.expanded.has(cardId) ? el('button', { type: 'button', className: 'ht-link', text: t.hideConcept,
          onclick: () => { local.expanded.delete(cardId); rerender(ctx); } }) : null,
      ]),
    ]);
    watchSeen(ctx, node, cardId);
    return node;
  }

  function cards(ctx: Ctx, journey: Record<string, any>): Child[] {
    const t = L();
    const hidden = local.learn.prefs.hideCards === true;
    const toggle = el('button', { type: 'button', className: 'secondary', 'data-hide-cards': hidden ? 'false' : 'true',
      'aria-pressed': hidden ? 'true' : 'false', text: hidden ? t.showCards : t.hideCards,
      onclick: () => {
        local.learn.prefs = { hideCards: !hidden };
        send(ctx, { type: 'learn_set', key: 'prefs', id: 'prefs', value: local.learn.prefs });
        rerender(ctx);
      } });
    if (hidden) return [el('p', { className: 'muted', 'data-cards-hidden': true, text: t.cardsHidden }), toggle];
    const c = concept(journey);
    return [c ? card(ctx, c) : el('p', { className: 'muted', text: t.noCards }), toggle];
  }

  // --- predict before you look ----------------------------------------------------------------

  type Prediction = { id: string; step: string; question: string; choices: { id: string; label: string }[]; reveal?: unknown; available?: boolean };

  /**
   * The read's predictions, each with an id, a step, a question and two to four choices, one of them "Not sure" (spec 5.6);
   * anything else is not drawn.
   */
  function predictionsOf(journey: Record<string, any>): Prediction[] {
    return (Array.isArray(journey.predictions) ? journey.predictions : []).filter((q: any) => q && typeof q.id === 'string'
      && typeof q.step === 'string' && typeof q.question === 'string' && Array.isArray(q.choices)
      && q.choices.length >= 2 && q.choices.length <= 4 && q.choices.some((c: any) => c && c.id === 'not_sure')
      && q.choices.every((c: any) => c && typeof c.id === 'string' && typeof c.label === 'string'));
  }

  function predictions(ctx: Ctx, items: Prediction[]): Child[] {
    const c = L();
    const answers = local.learn.predictions || {};
    if (!items.length) return [el('p', { className: 'muted', text: c.noPredictions })];
    const boxes = items.map((q) => {
      const answer = answers[q.id];
      const chosen = q.choices.find((x) => x.id === answer);
      const reveal = q.available === true ? HT.terms.segments(q.reveal) : null;
      return el('section', { className: 'ht-predict', 'data-prediction': q.id, 'aria-label': c.predictTag }, [
        el('p', { className: 'ht-tag', text: c.predictTag }),
        el('p', { className: 'ht-question', text: q.question }),
        // A choice's focus id, which the webview keeps across reloads, names the question and never the choice.
        answer ? el('p', { 'data-answer': answer, text: c.yourAnswer(chosen ? chosen.label : answer) })
          : el('div', { className: 'ht-row', role: 'group', 'aria-label': q.question }, q.choices.map((x) => el('button', {
            type: 'button', className: 'secondary', 'data-choice': x.id, 'data-focus-id': `predict:${q.id}`, text: x.label,
            onclick: () => send(ctx, { type: 'learn_set', key: 'prediction', id: q.id, value: x.id }) }))),
        answer ? el('div', { className: 'ht-reveal', 'data-reveal': reveal ? 'shown' : 'later' }, [
          el('p', { className: 'ht-tag', text: c.revealTitle }),
          reveal ? el('p', {}, reveal) : el('p', { text: c.revealLater }),
        ]) : null,
        el('p', { className: 'muted', 'data-kept-local': true, text: c.keptLocal }),
      ]);
    });
    const any = items.some((q) => answers[q.id]);
    return [...boxes, any ? el('button', { type: 'button', className: 'secondary', 'data-reset-predictions': true,
      text: c.resetAnswers, onclick: () => send(ctx, { type: 'learn_set', key: 'reset_predictions', id: 'study' }) }) : null];
  }

  /** Predict before you look, in Now at the step it belongs to: kept on this computer only. */
  function predictionFor(ctx: Ctx, journey: Record<string, any>, step: string | null) {
    if (!step) return null;
    const items = predictionsOf(journey).filter((q) => q.step === step);
    if (!items.length) return null;
    return el('div', { className: 'ht-predict-now', 'data-predict-now': step }, predictions(ctx, items));
  }

  // --- the one page: My notions -------------------------------------------------------------------

  /** My notions: the notions met so far, then the concept card of the step that waits. */
  function notionsDrawer(ctx: Ctx, journey: Record<string, any>) {
    // An entry without a term and a definition is not a notion.
    const scoped = Object.entries(HT.terms.glossary());
    const entries: [string, { term: string; definition: string; cited_example?: unknown }][] = Array.isArray(journey.notions)
      ? journey.notions.filter((t) => t && typeof t.id === 'string').map((t) => [t.id, t])
      : scoped;
    const terms = entries.filter(([, t]) => Boolean(t) && typeof t.term === 'string' && typeof t.definition === 'string');
    return el('div', { className: 'ht-drawer-body', 'data-learning-layer': true }, [
      el('p', { className: 'ht-faint', text: P().notionsIntro }),
      terms.length ? el('ol', { className: 'ht-notions-list', 'data-my-notions': String(terms.length) }, terms.map(([id, t]) => {
        const example = HT.terms.segments(t.cited_example);
        return el('li', { 'data-notion': id }, [
          el('p', {}, [el('dfn', { text: t.term }), ': ', t.definition]),
          example ? el('p', { className: 'ht-here', 'data-here': true }, [el('b', { text: P().inYourStudy }), example]) : null,
        ]);
      })) : el('p', { className: 'muted', text: P().notionsNone }),
      el('h3', { id: 'ht-concepts-h', text: P().conceptCards }),
      ...cards(ctx, journey),
    ]);
  }

  /** Every validated message of the host: the setting, each read, the learning store's state. */
  function onMessage(m: Record<string, any>) {
    if (m.type === 'init') {
      HT.terms.configure(m);
      HT.terms.setGlossary(local.journey?.glossary);
      if (m.task === 'regression' || m.task === 'binary') local.task = m.task;
    } else if (m.type === 'snapshot') {
      local.journey = m.model && typeof m.model === 'object' ? m.model : null;
      HT.terms.setGlossary(local.journey ? local.journey.glossary : null);
    } else if (m.type === 'learn_state') {
      local.learn = { prefs: m.prefs || {}, seen: m.seen || {}, predictions: m.predictions || {} };
    }
    return undefined;
  }

  if (typeof HT.register === 'function') HT.register('learn', { stage: 'v0', onMessage });
  else {
    window.addEventListener('message', ({ data }: MessageEvent<unknown>) => {
      const message = HT.protocol.validateOutgoing(data);
      if (message) onMessage(message);
    });
  }

  HT.parts = HT.parts || {};
  HT.parts.learn = {
    notions: (ctx: Ctx) => {
      if (!HT.terms.active() || !local.journey) return null;
      local.ctx = ctx;
      return notionsDrawer(ctx, local.journey);
    },
    prediction: (ctx: Ctx, step: string | null) => {
      if (!HT.terms.active() || !local.journey) return null;
      local.ctx = ctx;
      return predictionFor(ctx, local.journey, step);
    },
  };
})();
