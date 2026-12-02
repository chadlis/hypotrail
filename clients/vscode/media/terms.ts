// The agent bridge of the companion's media/terms.js at 4ef4925 (askAgent, copyQuestion, askButton), as a classic script; its
// texts are unchanged. The notions in place (the rest of the file) come with T35.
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
