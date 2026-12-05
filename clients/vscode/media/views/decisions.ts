// The companion's media/views/decisions.js at 4ef4925, as a classic script: a step's Decision history in its review form
// (`historySection` with `only`), with `quote`, `readable` and `basisChip`. Its rows come from the page model's path line
// (`line.history`, newest first), not from the companion's `decisions` read, so the read's error and loading states are
// left out. The panel records no Decision: the history is read only.
((HT: HypotrailNamespace) => {
  const el = (...a: any) => HT.el(...a);
  const C = () => HT.copy.decisions;
  const J = () => HT.copy.junior;
  const str = (x: any) => (typeof x === 'string' ? x : '');
  const raw = (x: any) => (typeof x === 'string' ? x : x === null || x === undefined ? '' : JSON.stringify(x));

  // The core's channels and bases under the companion's names: a chat option was "choice", typed words relayed from the chat
  // were "chat", and the panel was "webview"; a delegation was "delegated_default".
  const CHANNELS: Record<string, string> = { chat_choice: 'choice', chat_relayed: 'chat', panel: 'webview' };
  const BASES: Record<string, string> = { delegated: 'delegated_default' };

  /** Recorded words in quotes, as text (the quotes are part of the text, not CSS). */
  function quote(text: any) {
    return el('span', { className: 'dc-quoted' }, ['“', el('span', { 'data-quoted': true, text: str(text) }), '”']);
  }

  /** A decision value in words; the recorded value in its hover, never lost. */
  function readable(ctx: any, decisionId: any, value: any) {
    const words = J().value(decisionId, value, ctx.task);
    return el('span', { className: words ? 'ht-value-words' : 'ht-mono', 'data-value-raw': raw(value),
      title: words && raw(value) ? `${J().nextMove.engineLabel}: ${raw(value)}` : null, text: words || raw(value) });
  }

  /** The basis of a confirmation as a chip of one vocabulary, its meaning in the hover. */
  function basisChip(c: any, basis: any, scope: any, channel: any) {
    const b = str(basis) || 'explicit';
    const label = b === 'delegated_default' ? c.basis(b, scope) : (c.basisChip[b] || b);
    return el('span', { className: 'dc-basis-cell' }, [
      el('span', { className: `ht-status dc-basis ${['delegated_default', 'automatic'].includes(b) ? 'ht-st-stale dc-delegated' : 'ht-st-ok'}`,
        'data-basis': b, title: c.basisHelp[b] || null, text: label }),
      channel ? el('span', { className: 'muted dc-channel', 'data-channel': channel, text: ` ${c.channelWords(channel)}` }) : null,
    ]);
  }

  function history(ctx: any, line: any) {
    const c = C();
    const only = line.id;
    const rows = Array.isArray(line.history) ? line.history : [];
    const children: any[] = [];
    if (rows.length) {
      children.push(el('table', { className: 'dc-history', 'data-history': true }, [
        el('caption', { className: 'sr-only', text: c.historyCaption }),
        el('thead', {}, [el('tr', {}, c.columns.map((name: any) => el('th', { scope: 'col', text: name })))]),
        el('tbody', {}, rows.map((h: any, i: number) => {
          const when = Number.isInteger(h.write_sequence) ? c.atRevision(h.write_sequence) : null;
          const supersededAt = i > 0 ? rows[i - 1].write_sequence : null;
          const channel = CHANNELS[str(h.channel)] || str(h.channel);
          return el('tr', { className: h.current ? '' : 'muted dc-superseded', 'data-history-row': `${only}:${h.write_sequence}`,
            'data-current': h.current ? 'true' : 'false', 'data-nav': i === 0 ? `decision:${only}` : null }, [
            el('td', { 'data-when': when, title: when }, [el('span', { className: 'dc-decision', text: str(line.title) }), ' ',
              el('span', { className: 'dc-history-value' }, [readable(ctx, only, h.value)])]),
            el('td', { 'data-words-cell': true }, [quote(h.words)]),
            el('td', { 'data-basis-cell': true }, [basisChip(c, BASES[str(h.basis)] || h.basis, null, channel),
              h.current ? null : el('span', { className: 'muted dc-superseded-at', 'data-superseded': true,
                title: c.supersededAt(supersededAt), text: ` · ${c.superseded}` })]),
          ]);
        })),
      ]));
    } else {
      children.push(el('p', { className: 'muted', text: c.noHistory }));
    }
    children.push(el('p', { className: 'muted', 'data-not-authenticated': true, text: c.notAuthenticated }));
    return el('div', { className: 'dc-step-history', 'data-step-history': only }, children);
  }

  HT.parts = HT.parts || {};
  HT.parts.decisions = { ...(HT.parts.decisions || {}), history };
})(Hypotrail);
