// The journey document as the extension serves it, drawn in headless Chrome and joined to the stub's panel: what the page posts
// reaches the host's receiver, and what the host posts reaches the page, as VS Code carries them. The page's setState is kept in
// `window.__kept`, and a reload starts from a given kept state, as `getState` gives it back.
import type { TestContext } from "node:test";
import { openDocument, type Evaluate } from "./chrome";
import type { StubPanel } from "./vscode-stub";

export type LivePage = { evaluate: Evaluate; stop(): void };

const API = (kept: unknown) => `
  window.__posted = [];
  window.__kept = ${JSON.stringify(kept ?? null)};
  window.acquireVsCodeApi = () => ({
    postMessage: (message) => window.__posted.push(message),
    getState: () => window.__kept === null ? undefined : JSON.parse(JSON.stringify(window.__kept)),
    setState: (value) => { window.__kept = JSON.parse(JSON.stringify(value)); },
  });
`;

// Open `document` at `width` by `height`, joined to `panel` from the message it holds next; `before` runs ahead of the document.
export async function livePage(t: TestContext, address: string, panel: StubPanel, document: string, width: number, height: number, kept?: unknown, before = ""): Promise<LivePage> {
  const page = await openDocument(t, address, document, width, height, `${API(kept)}${before}`);
  const evaluate: Evaluate = async (expression) => {
    const answer = await page.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (answer.exceptionDetails) throw new Error(`${expression}: ${answer.exceptionDetails.exception?.description ?? answer.exceptionDetails.text}`);
    return answer.result.value;
  };
  let delivered = panel.updates.length;
  let stopped = false;
  const pump = async (): Promise<void> => {
    while (!stopped) {
      const posted = (await evaluate("window.__posted.splice(0)").catch(() => [])) as unknown[];
      for (const message of posted) panel.send(message);
      while (delivered < panel.updates.length) {
        const message = panel.updates[delivered++];
        await evaluate(`window.dispatchEvent(new MessageEvent("message", { data: ${JSON.stringify(message)} }))`).catch(() => undefined);
      }
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  };
  // The debugging socket does not hold the event loop open while an answer is awaited: a timer does, while the page is joined.
  const alive = setInterval(() => undefined, 1000);
  void pump();
  const stop = (): void => {
    stopped = true;
    clearInterval(alive);
  };
  t.after(stop);
  return { evaluate, stop };
}

// Wait until `expression` is true in the page; the time it took, in milliseconds.
export async function until(evaluate: Evaluate, expression: string, limitMs = 10_000): Promise<number> {
  const started = Date.now();
  while (Date.now() - started < limitMs) {
    if (await evaluate(`Boolean(${expression})`)) return Date.now() - started;
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  throw new Error(`The page did not show ${expression} within ${limitMs} ms.`);
}

// A view of the test, registered on the page: the step of the read, three folds with a button in the last, the draft of
// "Ask the agent about this", and a long body.
export const PROBE_VIEW = `
  Hypotrail.register("probe", { stage: "v0", render(snapshot, ctx) {
    const el = ctx.el;
    const step = snapshot && snapshot.steps && snapshot.steps.current ? snapshot.steps.current.step : "end";
    return el("main", { "data-block": "probe" }, [
      el("h1", { "data-probe-step": step, "data-probe-sequence": String(snapshot ? snapshot.write_sequence : -1), text: "Step " + step }),
      ["a", "b", "c"].map((id) => ctx.fold("probe-" + id, { summary: "Fold " + id }, () => el("div", { "data-probe-body": id }, [
        el("p", { text: "Body " + id }), el("button", { type: "button", "data-probe-button": id, text: "Button " + id }),
      ]))),
      ctx.wordsArea({ kind: "askDraft", "data-probe-draft": "" }),
      el("div", { css: { height: "4000px" } }),
    ]);
  } });
`;

// Open the three folds of the probe view, focus the button of fold c, and scroll to `y`.
export async function arrange(evaluate: Evaluate, y: number): Promise<void> {
  for (const id of ["a", "b", "c"]) {
    await evaluate(`document.querySelector('[data-fold-id="probe-${id}"] > summary').click()`);
    await until(evaluate, `document.querySelector('[data-probe-body="${id}"]')`);
  }
  await evaluate(`document.querySelector('[data-probe-button="c"]').focus({ preventScroll: true })`);
  await evaluate(`window.scrollTo(0, ${y})`);
  await until(evaluate, `window.__kept && window.__kept.scroll === ${y} && window.__kept.focus`);
}

// What the page keeps after a re-render: the open folds, the scroll, the focused element's focus id.
export const KEPT_VIEW = `({
  open: [...document.querySelectorAll("details[open]")].map((d) => d.getAttribute("data-fold-id")),
  scroll: Math.round(window.scrollY),
  focus: document.activeElement ? document.activeElement.getAttribute("data-focus-id") : null,
})`;
