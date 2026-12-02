// The acceptance of spec 5.3 on the real CLI: tests/test_journey_rerender.py prepares a real Auto MPG Study and runs this
// script with the workspace's folder on stdin. The extension opens the journey panel through the real bridge, the document is
// drawn in headless Chrome, three folds are opened, the page is scrolled and a control focused; then the CLI answers the
// current pause (`journey answer`, a write), and the page must show the new Write sequence within two seconds with the folds,
// the scroll and the focus where they were. It prints one JSON object: what it measured.
import Module = require("node:module");
import childProcess = require("node:child_process");
import * as path from "node:path";
import type { TestContext } from "node:test";
import contract from "../contract.json";
import type * as Extension from "../src/extension";
import type * as Chrome from "./chrome";
import type * as Live from "./journey-live";
import type * as PanelHarness from "./panel-harness";
import type * as Stub from "./vscode-stub";

type Resolver = (request: string, ...rest: unknown[]) => string;
const loader = Module as unknown as { _resolveFilename: Resolver };
const resolve = loader._resolveFilename;
loader._resolveFilename = function (this: unknown, request: string, ...rest: unknown[]): string {
  return request === "vscode" ? path.join(__dirname, "vscode-stub.js") : resolve.call(this, request, ...rest);
};
const stub: typeof Stub = require("./vscode-stub");
const { activate }: typeof Extension = require("../src/extension");
const { panelOf, runCommand }: typeof PanelHarness = require("./panel-harness");
const { startChrome }: typeof Chrome = require("./chrome");
const { KEPT_VIEW, PROBE_VIEW, arrange, livePage, until }: typeof Live = require("./journey-live");

const ROOT = path.resolve(__dirname, "..", "..", "..", "..");

function cli(args: string[]): Promise<Record<string, any>> {
  return new Promise((done, fail) => {
    childProcess.execFile(contract.program, [...contract.first_arguments, ...args], { cwd: ROOT }, (error, stdout, stderr) => {
      if (error) fail(new Error(`${args[0]} failed: ${stderr}`));
      else done(JSON.parse(stdout));
    });
  });
}

async function main(): Promise<void> {
  const chunks: Buffer[] = [];
  for await (const chunk of process.stdin) chunks.push(chunk as Buffer);
  const { folder, study } = JSON.parse(Buffer.concat(chunks).toString("utf8")) as { folder: string; study: string };
  stub.reset();
  stub.state.folders = [folder];

  // Chrome's helpers take a test context for their clean-up only; this script runs them once it has measured.
  const hooks: (() => unknown)[] = [];
  const t = { after: (hook: () => unknown) => hooks.push(hook) } as unknown as TestContext;
  try {
    activate({ subscriptions: [] } as never);
    await runCommand();
    const panel = panelOf();
    const address = await startChrome(t);
    if (!address) throw new Error("Chromium did not start.");
    const { evaluate } = await livePage(t, address, panel, panel.documents[0], 420, 700);
    await evaluate(PROBE_VIEW);
    await until(evaluate, `document.querySelector('[data-probe-sequence]') && document.querySelector('[data-probe-sequence]').dataset.probeSequence !== "-1"`, 60_000);
    const read = (panel.updates.find((message: any) => message.type === "snapshot") as { model: Record<string, any> }).model;
    await arrange(evaluate, 1200);
    const before = await evaluate(KEPT_VIEW);
    const beforeStep = await evaluate("document.querySelector('[data-probe-step]').dataset.probeStep");

    const pause = read.pause;
    const option = (pause.options as { id: string; recommended?: boolean }[]).find((each) => each.recommended) ?? pause.options[0];
    const started = Date.now();
    const answered = await cli(["journey", "answer", `--study=${study}`, `--pause=${pause.id}`, `--option=${option.id}`,
      "--channel=chat_choice", `--read-sequence=${read.write_sequence}`, "--request-id=rerender-e2e", "--json"]);
    const written = Date.now() - started;
    if (!Number.isSafeInteger(answered.write_sequence) || answered.pause?.id !== "prediction_time") {
      throw new Error("The Data answer did not reach Prediction moment.");
    }
    const next = `[data-probe-sequence="${answered.write_sequence}"][data-probe-step="prediction_time"]`;
    const shown = await until(evaluate, `document.querySelector(${JSON.stringify(next)})`, 2_000);
    const after = await evaluate(KEPT_VIEW);
    process.stdout.write(JSON.stringify({
      before, after, documents: panel.documents.length, sequence: [read.write_sequence, await evaluate(`Number(document.querySelector('[data-probe-sequence]').dataset.probeSequence)`)],
      step: [beforeStep, await evaluate("document.querySelector('[data-probe-step]').dataset.probeStep")],
      answered_sequence: answered.write_sequence,
      written_ms: written, shown_after_write_ms: shown,
    }));
  } finally {
    for (const hook of hooks.reverse()) await hook();
    for (const panel of stub.state.panels) if (!panel.disposed) panel.dispose();
  }
}

main().catch((error) => {
  process.stderr.write(String(error?.stack ?? error));
  process.exitCode = 1;
});
