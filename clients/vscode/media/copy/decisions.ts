// The companion's media/copy/decisions.js at 4ef4925, as a classic script: the texts of a step's Decision history in its
// review form. Only the history's texts are ported; they are unchanged except the counter in a hover, which follows G-2.
((HT: HypotrailNamespace) => {
  HT.copy.decisions = {
    historyCaption: 'Confirmations recorded in the study, newest first. The revision and the time are in the hover of each decision.',
    columns: ['Decision', 'Your words', 'How'],
    basis: (basis: any, scope: any) => (basis === 'delegated_default'
      ? (scope === 'standing' ? 'delegated (standing)' : scope === 'this_decision' ? 'delegated (this decision)' : 'delegated')
      : basis === 'explicit' ? 'explicit' : basis),
    basisChip: {
      restated: 'restated', endorsed: 'endorsed', delegated_default: 'delegated', explicit: 'your words',
      automatic: 'automatic, to review',
    } as Record<string, string>,
    basisHelp: {
      restated: 'Your words repeat what the proposal says: you restated it.',
      endorsed: 'Your words agree with the proposal without repeating it: you endorsed it.',
      delegated_default: 'You handed this choice to the assistant\'s recommended default, in the chat.',
      automatic: 'The automatic mode chosen at launch recorded the engine\'s value, without your words. Adopt it or change it in your own words, in the chat.',
      explicit: 'Recorded in your own words before the guided rule named the kinds of answer.',
    } as Record<string, string>,
    channelWords: (channel: any) => (channel === 'webview' ? 'in this panel' : channel === 'chat' ? 'in the chat'
      : channel === 'choice' ? 'chosen as an option in the chat' : channel),
    // G-2: the counter is the Write sequence, "write N (Write sequence)", not the companion's "revision N".
    atRevision: (n: any) => `write ${n} (Write sequence)`,
    superseded: 'superseded',
    supersededAt: (n: any) => (n === null || n === undefined ? 'superseded' : `superseded at write ${n} (Write sequence)`),
    noHistory: 'No confirmation is recorded yet.',
    notAuthenticated: 'Recorded words, not an authenticated signature.',
  };
})(Hypotrail);
