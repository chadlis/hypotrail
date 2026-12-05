// The companion's media/components/card.js at 4ef4925, as a classic script; its texts are unchanged.
// The one card pattern of the panel (v0.3, WP-E2; docs/design/companion-v0.3-mockups):
//   card({eyebrow, title, titleId, sub, right, body, finding, why, source, className, attrs})
// an eyebrow (KIND · ROWS), a title phrased as a question, a sub-line (the column's meaning),
// the body (the figure), one sentence of finding, then a footer with "Why?" (every caveat,
// definition and provenance), and a faint "Source" line (activity and a 6-character id;
// never in the prose). Also:
//   why(children, label?)   the "one sentence + Why?" disclosure (details.ht-why)
//   source(activity, id)    the faint source line
//   chip(tone, text, attrs) a filled status chip (ok, needs, sealed, error, stale, neutral, accent)
//   lead(text)              the one lead sentence at the top of a tab (owner addition, I1)
//   engineText(text)        an engine text as sent; in a French panel an English engine text
//                           is marked "(en)" (R21)
((HT: HypotrailNamespace) => {

  function why(children: any, label?: any) {
    const list = (Array.isArray(children) ? children : [children]).filter((x: any) => x !== null && x !== undefined && x !== false && x !== '');
    if (!list.length) return null;
    return HT.el('details', { className: 'ht-why', 'data-why': true }, [
      HT.el('summary', { text: label || HT.copy.core.why }),
      HT.el('div', { className: 'ht-why-body' }, list.map((c: any) => (typeof c === 'string' ? HT.el('p', { text: c }) : c))),
    ]);
  }

  function source(activity: any, id: any) {
    const c = HT.copy.core;
    return HT.el('span', { className: 'ht-src', 'data-source': id || activity || '', title: id || null }, [
      `${c.sourceWord} · ${activity || ''}`, id ? ` · ${String(id).slice(0, 6)}` : '']);
  }

  function chip(tone: any, text: any, attrs: any) {
    return HT.el('span', { ...(attrs || {}), className: `ht-status ht-st-${tone || 'neutral'}${attrs && attrs.className ? ` ${attrs.className}` : ''}`,
      text });
  }

  function lead(text: any, attrs: any) {
    return text ? HT.el('p', { className: 'ht-lead', 'data-lead': true, ...(attrs || {}), text }) : null;
  }

  function card({ eyebrow = null, title = null, titleId = null, titleAttrs = null, sub = null, right = null, body = [],
    finding = null, why: whyItems = null, source: src = null, tools = [], className = '', attrs = {} }: any) {
    const head = title || eyebrow ? HT.el('div', { className: 'ht-card-h' }, [
      HT.el('div', {}, [
        eyebrow ? HT.el('span', { className: 'ht-cap', 'data-eyebrow': true, text: eyebrow }) : null,
        title ? HT.el('h3', { id: titleId, ...(titleAttrs || {}), text: title }) : null,
        sub ? (typeof sub === 'string' ? HT.el('p', { className: 'ht-sub', text: sub }) : sub) : null,
      ]),
      right,
    ]) : null;
    const w = whyItems ? why(whyItems) : null;
    const footer = w || src || tools.length ? HT.el('div', { className: 'ht-card-f' }, [w, ...tools,
      src ? source(src.activity, src.id) : null]) : null;
    return HT.el('section', { className: `card ${className}`.trim(), 'aria-labelledby': titleId, ...attrs }, [
      head, ...body,
      finding ? (typeof finding === 'string' ? HT.el('p', { className: 'ht-finding', text: finding })
        : HT.el('p', { className: 'ht-finding' }, Array.isArray(finding) ? finding : [finding])) : null,
      footer,
    ]);
  }

  /**
   * An engine text shown as content, as the engine sent it (two-layer copy, §15.1). In a
   * French panel, a text the engine wrote in English (the study language, or `lang`, is not
   * French) carries a faint "(en)" marker with `lang="en"`, so the switch is visible.
   */
  function engineText(text: any, { lang = null, tag = 'span', attrs = {} }: any = {}) {
    const panel = HT.language ? HT.language() : 'en';
    // L3 (D4b): an engine text is in `lang` when given, else in the language the summary's
    // texts are shown in (the panel's when the engine gave them in it, else the study's).
    const source = lang || (HT.textsLanguage ? HT.textsLanguage() : HT.studyLanguage ? HT.studyLanguage() : 'en') || 'en';
    const foreign = source !== panel;
    // An English text in a French panel is marked "(en)" (WP-E2); since L3 a French text in
    // an English panel is marked "(fr)" the same way.
    const marker = foreign && text ? (source === 'fr'
      ? HT.el('span', { className: 'ht-en-marker', 'data-fr-marker': true, text: '(fr)' })
      : HT.el('span', { className: 'ht-en-marker', 'data-en-marker': true, text: '(en)' })) : null;
    // `data-verbatim`: the panel's French typography leaves the engine's text as it came (NOW-1).
    // #589 (owner, 2026-12-05): a block text whose facts run on with « ; » shows them as a bulleted list, words unchanged.
    const items = (tag === 'p' || tag === 'div') && typeof text === 'string' && HT.listed ? HT.listed(text) : null;
    if (items) {
      return HT.el('div', { ...attrs, lang: foreign ? source : null, 'data-verbatim': '', 'data-listed': String(items.items.length) }, [
        items.lead ? HT.el('span', { className: 'ht-listlead', text: items.lead }) : null,
        HT.el('ul', { className: 'ht-listed' }, items.items.map((item: string) => HT.el('li', { text: item }))),
        items.tail ? HT.el('span', { className: 'ht-listlead', text: items.tail }) : null, marker]);
    }
    return HT.el(tag, { ...attrs, lang: foreign ? source : null, 'data-verbatim': '' }, [text, marker]);
  }

  Object.assign(HT.components, { card, why, source, chip, lead, engineText });
})(Hypotrail);
