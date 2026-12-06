// The person's answers to the extension's modals in a scripted walk: the final test's opening as the walk gives it, and the
// Decision of Model choice or Conclusion recorded. Any other modal is unexpected: it throws, and the walk fails.
const OPEN_FINAL_TEST = "Open the final test";
const RECORD = "Record";
const OPENING = /^Open the final test once, for \S+\?$/;
const PERSON_ONLY = /^Record your Decision at Step \d+\/\d+ · (?:Model choice|Conclusion)\?$/;

export function modalAnswers(opening: string | undefined): (...args: unknown[]) => string | undefined {
  return (message, _options, ...buttons) => {
    const one = (button: string) => buttons.length === 1 && buttons[0] === button;
    if (typeof message === "string" && OPENING.test(message) && one(OPEN_FINAL_TEST)) return opening;
    if (typeof message === "string" && PERSON_ONLY.test(message) && one(RECORD)) return RECORD;
    throw new Error(`An unexpected modal: ${JSON.stringify([message, ...buttons])}`);
  };
}
