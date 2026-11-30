// The panel's own English copy of the learning parts and of the agent bridge, ported from the companion's media/copy/learn.js
// at 4ef4925, its strings unchanged. No digit outside placeholders, except inside the engine's own instruction quoted verbatim
// (`sessionLogOff`). No word of a decision rule, and never a suggestion of confirmation words.
//
// The strings of "My notions" are in the companion's media/copy/page.js (`notionsIntro` to `inYourStudy`); until that file is
// ported whole (T27), they are set here, verbatim, and a later full `copy/page` replaces them with the same strings. Spec 5.5 adds
// one line, `inHypotrail`, shown on a hover when the entry names a term of GLOSSARY.md.
(() => {
  const HT = Hypotrail as unknown as { copy?: Record<string, any> };
  HT.copy = HT.copy || {};
  HT.copy.learn = {
    title: 'Learn & hand off',
    // Learning layer (§6.6.1)
    layerTitle: 'Concepts of this study',
    layerIntro: 'The term first, then what it means in this study. A card or a prediction is not a ',
    layerIntroTerm: 'decision',
    layerIntroEnd: '.',
    layerReading: 'Reading the concepts...',
    layerError: 'The concepts could not be read.',
    retry: 'Retry',
    cardLabel: 'Concept card, not a decision',
    cardStep: (title: string) => `Step: ${title}`,
    cardMissing: 'This text appears once the results it cites are current.',
    showConcept: (term: string) => `Show the concept: ${term}`,
    hideConcept: 'Collapse',
    hideCards: 'Hide concept cards',
    showCards: 'Show concept cards',
    cardsHidden: 'Concept cards are hidden. They stay hidden on this computer until you show them again.',
    noCards: 'No step waits for you now, so no concept card is shown.',
    exampleNeeded: 'The example of this study appears once the results it cites are current.',
    predictTag: 'Optional · before you look',
    predictionsTitle: 'Predict before you look',
    yourAnswer: (label: string) => `Your answer: ${label}`,
    revealTitle: 'What the study shows',
    revealLater: 'The answer appears once the engine has computed it.',
    keptLocal: 'Kept on this computer only. Never written to the study.',
    resetAnswers: 'Reset my answers for this study',
    noPredictions: 'No question is open for the steps reached so far.',
    // Agent bridge (§6.8)
    ask: 'Ask the agent about this',
    askTitle: 'Ask the agent',
    askAbout: 'About',
    askQuestion: 'Your question (optional)',
    askHint: 'The text names what you are asking about and your question. It is copied for you to paste; nothing is sent.',
    askCopy: 'Copy for the chat',
    askInsert: 'Insert into the chat',
    aboutLine: (kind: any, id: any, label: any) => `${kind} ${id}${label ? ` (${label})` : ''}`,
    // Hand off (§6.6.2)
    handoffTitle: 'Hand the study over',
    handoffIntro: 'A handoff pack is a folder for a reviewer: a summary, the cited results, and the report when it is current. It changes nothing in the study.',
    exportButton: 'Export a handoff pack',
    exportFolder: 'You choose a parent folder; the pack goes in a new folder named after the revision.',
    exportFiles: 'Files written:',
    exportFile: (file: any, bytes: any) => `${file} · ${bytes} bytes`,
    exportOut: (out: string) => `Folder: ${out}`,
    exportIncomplete: (words: string) => `The pack is incomplete: ${words}.`,
    exportStaleReport: 'The report was not current, so it is not in the pack. Regenerate it in Deliverables and export again if you need it.',
    openFolder: 'Open folder',
    // L7 (owner session 2026-10-26, D15): what comes after the study, read only.
    afterStudyTitle: 'After the study',
    exportPlanInChat: 'The Azure ML export plan is available for this model: ask the assistant for it in the chat. This panel exports only the handoff pack.',
    reviewerLine: 'A reviewer can open this study read-only with "Hypotrail: open the study panel (reviewer, read-only)".',
    // Session report (§6.6.3)
    reportTitle: 'Session report (for an observed session)',
    reportReading: 'Reading the session report...',
    reportError: 'The session report could not be read.',
    reportPrivacy: 'It holds no conversation content: only times, counts, and identifiers.',
    logOn: 'Session log: on',
    logOff: 'Session log: off',
    sessionLogOff: 'Start the CLI once with HYPOTRAIL_SESSION_LOG=1 to turn it on; delete .hypotrail/session-log.jsonl to turn it off.',
    spanTitle: 'Span',
    span: (first: any, last: any, seconds: any) => `From ${first} to ${last} (${seconds} s)`,
    spanNone: 'No activity recorded yet.',
    pausesTitle: 'Pauses',
    pause: (n: any, seconds: any) => `Pause ${n}: ${seconds === null ? 'still open' : `${seconds} s`}`,
    refusalsTitle: 'Refusals',
    refusal: (code: any, reason: any, count: any) => `${code}${reason ? ` (${reason})` : ''}: ${count}`,
    noRefusals: 'None recorded.',
    decisionsTitle: 'Decisions',
    decision: (d: any, p: any, outcome: any, seconds: any, refused: any) =>
      `${d} (${p}): ${outcome}${seconds === null ? '' : `, open ${seconds} s`}${refused ? `, refused confirmations ${refused}` : ''}`,
    gapsTitle: 'Gaps',
    gap: (from: any, to: any, minutes: any) => `${from} to ${to} (${minutes} min)`,
    noGaps: 'None.',
    noneYet: 'None yet.',
    // Spec 5.5: the Hypotrail term of a glossary entry, on its hover.
    inHypotrail: (term: string) => `In Hypotrail: ${term}`,
  };
  HT.copy.page = {
    ...(HT.copy.page || {}),
    notionsIntro: 'The notions met so far, with their definition and your study\'s example. At the end, it is a sheet to keep.',
    notionsNone: 'No notion met yet.',
    notionsReading: 'Reading the notions...',
    conceptCards: 'Concept cards',
    inYourStudy: 'In your study: ',
  };
})();
