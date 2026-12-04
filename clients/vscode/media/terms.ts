// Glossary terms of the panel's copy and their hovers, ported from the companion's media/terms.js at 4ef4925. Loaded
// after the components and the copy and before the views (src/journey/html.ts), so that every view can use:
//
//   Hypotrail.terms.MAP                  {glossary id: [places where the copy marks it]}, the companion's map unchanged
//   Hypotrail.terms.mark(text, id)       a glossary-marked word of the copy, with its hover, else plain text
//   Hypotrail.terms.entry(id)            the journey's glossary entry of an id, or null
//
// The glossary is the read's `journey.glossary`: `{id: {term, definition, cited_example?, hypotrail_term?}}`, served for
// the terms the returned texts use. With the learning layer on (`init.learningLayer`), a term the copy marks and the glossary holds
// is a button: on hover and on focus it shows, beside itself, the term, its definition, this Study's cited example when the engine
// has filled it, and "In Hypotrail: {term}" when the entry names one. Escape or leaving it hides the hover. With the layer off, or
// for an id the glossary does not hold, the word is the companion's plain `span[data-term-text]`, and no hover exists.
//
// Where the companion expanded a pressed term in place (`term-<id>` folds and `place`), the journey panel shows the hover alone; the hover
// host is the companion's `Hypotrail.tooltip` of media/core.js, used from the core when it has one.
(() => {
  type Child = Node | string | null | undefined | false | Child[];
  type Entry = { term: string; definition: string; cited_example?: unknown; hypotrail_term?: unknown };
  type Namespace = {
    el(tag: string, attrs?: Record<string, unknown>, children?: Child[]): HTMLElement;
    copy: Record<string, any>;
    components: { cited(text: string, citation: { resultId: string; path: string; value: unknown }): HTMLElement };
    tooltip?: { attach(target: HTMLElement, content: () => Child): HTMLElement };
    terms?: unknown;
  };
  const HT = Hypotrail as unknown as Namespace;

  // Every id is a glossary id of at least one task, and is marked in the views (the companion's test/learn.test.js).
  const MAP = Object.freeze({
    final_test: ['now data card'],
    development_rows: ['now data card'],
    proposal: ['page proposal card'],
    base_rate: ['eda target card'],
    class_imbalance: ['eda target card'],
    distribution: ['eda distribution card'],
    target_distribution: ['eda target card'],
    exposure: ['evidence ledger'],
    stale_result: ['page waiting card'],
    validation_partition: ['evidence ledger'],
    selection_on_validation: ['evidence ledger'],
    paired_difference: ['evidence intervals'],
    confidence_interval: ['evidence intervals'],
    mae: ['evidence intervals'],
    rmse: ['evidence intervals'],
    extrapolation: ['what if residual explorer'],
  });

  const state: { layer: boolean; glossary: Record<string, Entry> } = { layer: false, glossary: {} };

  const isEntry = (value: unknown): value is Entry => Boolean(value) && typeof value === 'object'
    && typeof (value as Entry).term === 'string' && typeof (value as Entry).definition === 'string';

  /**
   * A text of the read as it is shown: a string with no number, or segments whose `text` the panel joins. A template
   * the core has not filled (a `{{…}}` slot or a `<placeholder>`) is not a text yet: null.
   */
  function shown(value: unknown): string | null {
    const text = typeof value === 'string' ? value
      : Array.isArray(value) && value.every((s) => s && typeof s === 'object' && typeof s.text === 'string') ? value.map((s) => s.text).join('')
        : null;
    if (text === null || !text.trim() || /\{\{|<[a-z_]+>/.test(text)) return null;
    return text;
  }

  function segments(value: unknown): Child[] | null {
    const text = shown(value);
    if (text === null) return null;
    if (!Array.isArray(value)) return [text];
    return value.map(({ text, record_id, path, value }) =>
      typeof record_id === 'string' && record_id && typeof path === 'string' && path
        ? HT.components.cited(text, { resultId: record_id, path, value })
        : text);
  }

  function entry(id: string): Entry | null {
    if (!state.layer || !Object.hasOwn(state.glossary, id)) return null;
    const found = state.glossary[id];
    return isEntry(found) ? found : null;
  }

  // The companion's tooltip host (media/core.js), for a core that has none yet.
  let tooltipCount = 0;
  const host = {
    attach(target: HTMLElement, contentFn: () => Child): HTMLElement {
      tooltipCount += 1;
      const id = `ht-tooltip-${tooltipCount}`;
      let tip: HTMLElement | null = null;
      const hide = () => { if (tip) { tip.remove(); tip = null; } };
      const show = () => {
        hide();
        tip = HT.el('div', { id, role: 'tooltip', className: 'ht-tooltip' }, [contentFn()]);
        target.after(tip);
      };
      target.setAttribute('aria-describedby', id);
      if (!target.hasAttribute('tabindex') && !/^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(target.tagName)) target.setAttribute('tabindex', '0');
      target.addEventListener('mouseenter', show);
      target.addEventListener('focus', show);
      target.addEventListener('mouseleave', hide);
      target.addEventListener('blur', hide);
      target.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
      return target;
    },
  };

  /** The hover of a term: the term first, its definition, then this Study's example and the Hypotrail term. */
  function hover(t: Entry): Child {
    const example = segments(t.cited_example);
    const hypotrail = typeof t.hypotrail_term === 'string' && t.hypotrail_term ? t.hypotrail_term : null;
    return HT.el('span', { 'data-term-hover': true }, [
      HT.el('strong', { text: t.term }),
      HT.el('p', { text: t.definition }),
      example ? HT.el('p', { className: 'ht-here', 'data-here': true }, [HT.el('b', { text: HT.copy.page.inYourStudy }), example]) : null,
      hypotrail ? HT.el('p', { 'data-hypotrail-term': true, text: HT.copy.learn.inHypotrail(hypotrail) }) : null,
    ]);
  }

  /** A term of the panel's copy: with the learning layer on and an entry in the glossary, a button with its hover; else plain text. */
  function mark(text: string, id: string): HTMLElement {
    const t = entry(id);
    if (!t) return HT.el('span', { 'data-term-text': id, text });
    const button = HT.el('button', { type: 'button', className: 'ht-term', 'data-term': id, text });
    return (HT.tooltip ?? host).attach(button, () => hover(t));
  }

  HT.terms = {
    MAP,
    mark,
    entry,
    shown,
    segments,
    /** From the `init` message: the learning-layer setting. */
    configure({ learningLayer }: { learningLayer?: unknown }) {
      state.layer = learningLayer === true;
      if (!state.layer) state.glossary = {};
    },
    /** From each `snapshot`: the read's glossary, kept only while the layer is on. */
    setGlossary(glossary: unknown) {
      state.glossary = state.layer && glossary && typeof glossary === 'object' && !Array.isArray(glossary) ? glossary as Record<string, Entry> : {};
    },
    glossary: () => state.glossary,
    active: () => state.layer,
  };
})();

// The agent bridge of the companion's media/terms.js at 4ef4925 (askAgent, copyQuestion, askButton), as a classic script; its
// texts are unchanged. The glossary terms and their hovers (T35) are above.
((HT: HypotrailNamespace) => {

  // --- agent bridge (§6.8) ------------------------------------------------------------------

  /**
   * The modal of "Ask the agent about this". `about` is {kind, id} (§4.2 kinds); `shown`
   * is the label the junior reads in "About" (the extension builds its own from the
   * snapshot). The question field starts empty, may stay empty, and is not the words of a
   * decision card. Only {about, question, mode} is sent; the extension copies the text.
   * `question` is sent when the field stays empty (What if?: "Could you evaluate ...").
   */
  async function askAgent(ctx: any, about: { kind: string; id: string }, shown: string, { question: fallback = '' } = {}) {
    const L = HT.copy.learn;
    const area = HT.wordsArea({ kind: 'askDraft', id: 'ht-ask-question', 'aria-describedby': 'ht-ask-hint', maxlength: '2000' });
    const body = HT.el('div', { 'data-ask-modal': true }, [
      HT.el('p', {}, [HT.el('strong', { text: `${L.askAbout}: ` }),
        HT.el('span', { 'data-ask-about': `${about.kind}:${about.id}`, text: L.aboutLine(about.kind, about.id, shown || '') })]),
      HT.el('label', { for: 'ht-ask-question', text: L.askQuestion }),
      area,
      HT.el('p', { id: 'ht-ask-hint', className: 'muted', text: L.askHint }),
    ]);
    const actions: any[] = [{ label: L.askCopy, value: 'copy', primary: true }];
    if (ctx.chatInsert === true) actions.push({ label: L.askInsert, value: 'insert' });
    const mode = await HT.modal({ title: L.askTitle, body, actions });
    if (mode !== 'copy' && mode !== 'insert') return false;
    const question = String(area.value.trim() ? area.value : fallback || '').slice(0, 2000);
    const sent = HT.send({ type: 'ask_agent', about: { kind: about.kind, id: String(about.id).slice(0, 100) }, question, mode });
    if (sent && ctx.ui) ctx.ui.set('askDraft', undefined);
    return sent;
  }

  /**
   * WP-E1 (v0.3): a ready question, copied at once (no modal, no field). The extension
   * builds the text from the fixed template of lib/bridge.js and puts it on the clipboard;
   * nothing is sent and nothing is written to the study.
   */
  function copyQuestion(about?: any, question?: any) {
    return HT.send({ type: 'ask_agent', about: { kind: about.kind, id: String(about.id).slice(0, 100) },
      question: String(question || '').slice(0, 2000), mode: 'copy' });
  }

  function askButton(ctx: any, about: { kind: string; id: string }, shown: string, { label = null, attrs = {}, question = '', stage = 'v2', direct = false } = {}) {
    if (!ctx.atLeast(stage)) return null;
    return HT.el('button', { type: 'button', className: 'secondary', 'data-ask': `${about.kind}:${about.id}`, ...attrs,
      // A v0 control is gated by nothing: it carries no data-stage (a later-stage marker).
      'data-stage': stage === 'v0' ? null : stage,
      'data-ask-direct': direct ? 'true' : null, text: label || HT.copy.learn.ask,
      onclick: () => { if (direct) copyQuestion(about, question); else askAgent(ctx, about, shown, { question }); } });
  }

  HT.askAgent = askAgent;
  HT.askButton = askButton;
})(Hypotrail);
