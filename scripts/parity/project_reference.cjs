"use strict";

// Project one native screen from a pinned, trusted reference using the compiled client browser driver.
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { parseArgs } = require("node:util");
const { setTimeout: delay } = require("node:timers/promises");

const RENDER_MS = 10_000;
const SETTLE_MS = 150;
const BLOCKED_URLS = ["http://*", "https://*", "file://*", "ws://*", "wss://*"];
const IDENTITY_ATTRIBUTES = ["data-anchor", "data-block", "data-chart", "data-question", "data-frame"];

class Refusal extends Error {
  constructor(verdict, status = 1) {
    super(verdict);
    this.status = status;
  }
}

function argumentsOf(args) {
  const options = Object.fromEntries(["reference", "sha256", "screen", "output"].map((name) => [name, { type: "string" }]));
  let values;
  try {
    ({ values } = parseArgs({ args, options }));
  } catch {
    throw new Refusal("INVALID_ARGUMENTS", 2);
  }
  const screen = Number(values.screen);
  if (!values.reference || !values.output || !/^[0-9a-f]{64}$/.test(values.sha256 ?? "") ||
      !/^[1-9][0-9]*$/.test(values.screen ?? "") || !Number.isSafeInteger(screen)) {
    throw new Refusal("INVALID_ARGUMENTS", 2);
  }
  return { ...values, screen };
}

function pinnedHtml(reference, sha256) {
  try {
    const bytes = fs.readFileSync(reference);
    if (createHash("sha256").update(bytes).digest("hex") !== sha256) {
      throw new Refusal("REFERENCE_PIN_MISMATCH");
    }
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch (error) {
    if (error instanceof Refusal) throw error;
    throw new Refusal("REFERENCE_INVALID");
  }
}

function selectNative(ordinal) {
  // This function executes inside the trusted browser's reference page.
  const steps = [...document.querySelectorAll(".seg.steps > button")];
  const data = document.querySelector('script#d-main[type="application/json"]');
  let screens;
  try {
    screens = JSON.parse(data?.textContent ?? "").screens;
  } catch {
    return "invalid";
  }
  const selected = screens?.[ordinal - 1];
  if (!Array.isArray(screens) || steps.length !== screens.length || selected?.n !== ordinal ||
      selected.kind !== "step" || typeof selected.step !== "string" || !/^[a-z_]+$/.test(selected.step)) {
    return "invalid";
  }
  const button = steps[ordinal - 1];
  if (button.disabled || !button.hasAttribute("aria-pressed")) return "invalid";
  const frame = document.querySelector("#screen iframe");
  const before = frame?.contentDocument;
  const initialApp = before?.getElementById("app");
  if (before?.readyState !== "complete" || !initialApp?.isConnected ||
      !initialApp.querySelector('[data-anchor="now"]')) return "waiting";

  const changed = button.getAttribute("aria-pressed") !== "true";
  window.hypotrailReferenceProjection = {
    ordinal, frame, before, changed, step: selected.step,
    review: Boolean(selected.navAlways || selected.defaultMode === "review"),
  };
  if (changed) button.click();
  return "selected";
}

function projectSelected({ identityAttributes, settleMs }) {
  // Read readiness and the projection in the same browser turn.
  const selection = window.hypotrailReferenceProjection;
  const { ordinal, frame, before, changed, step, review } = selection;
  const button = document.querySelectorAll(".seg.steps > button")[ordinal - 1];
  const pressed = document.querySelectorAll('.seg.steps > button[aria-pressed="true"]');
  const current = document.querySelector("#screen iframe");
  const doc = current?.contentDocument;
  const app = doc?.getElementById("app");
  const now = app?.querySelector('[data-anchor="now"]');
  if (!button?.isConnected || pressed.length !== 1 || pressed[0] !== button ||
      (changed && current === frame && doc === before) || !current?.isConnected ||
      doc?.readyState !== "complete" || !doc.body?.classList.contains("vscode-dark") ||
      !app?.isConnected || !now) return null;
  if (!review && now.getAttribute("data-now-step") !== step) {
    return null;
  }
  const currentTarget = () => {
    const target = app.querySelector(`[data-anchor="path:${step}"]`);
    if (selection.target !== target) {
      selection.target = target;
      selection.highlighted = false;
    }
    return target;
  };
  if (selection.current !== current || selection.document !== doc || selection.app !== app) {
    selection.observer?.disconnect();
    selection.current = current;
    selection.document = doc;
    selection.app = app;
    selection.target = null;
    selection.highlighted = false;
    selection.lastMutation = performance.now();
    selection.observer = new MutationObserver((records) => {
      selection.lastMutation = performance.now();
      if (!review) return;
      const target = currentTarget();
      // The native navigation can replace the Path card before adding the highlight.
      // Its class mutation must belong to the card now attached to the selected app.
      if (target?.classList.contains("ht-highlight") && records.some((record) =>
        record.target === target && record.attributeName === "class" &&
        !(record.oldValue ?? "").split(/\s+/).includes("ht-highlight"))) {
        selection.highlighted = true;
      }
    });
    selection.observer.observe(app, {
      subtree: true, childList: true, attributes: true, characterData: true, attributeOldValue: review,
    });
    return null;
  }
  if (review) {
    const target = currentTarget();
    if (!selection.highlighted || !target?.querySelector(".sc-rv") || target.classList.contains("ht-highlight")) return null;
  }
  if (performance.now() - selection.lastMutation < settleMs) return null;
  selection.observer.disconnect();
  return [app, ...app.querySelectorAll("*")].map((element) => {
    const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
    return {
      tag: element.localName,
      classes: [...element.classList],
      data,
      values: Object.fromEntries(identityAttributes.filter((name) => data.includes(name))
        .map((name) => [name, element.getAttribute(name)])),
      text: [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE)
        .map((node) => node.nodeValue).join(""),
    };
  });
}

async function bounded(operation) {
  let timer;
  try {
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Refusal("REFERENCE_BROWSER_FAILED")), RENDER_MS);
    });
    return await Promise.race([operation, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

async function poll(operation) {
  const deadline = Date.now() + RENDER_MS;
  do {
    const result = await operation();
    if (result) return result;
    await delay(30);
  } while (Date.now() < deadline);
  throw new Refusal("REFERENCE_SCREEN_NOT_READY");
}

async function project(html, screen) {
  const cleanup = [];
  const lifecycle = { after: (callback) => cleanup.push(callback) };
  try {
    const chrome = require("../../clients/vscode/out/test/chrome.js");
    const address = await chrome.startChrome(lifecycle);
    if (!address) throw new Refusal("REFERENCE_BROWSER_FAILED");
    const session = await bounded(chrome.pageOf(lifecycle, address));
    const send = (method, params) => bounded(session.send(method, params));
    const evaluate = async (fn, arg) => {
      const answer = await send("Runtime.evaluate", {
        expression: `(${fn})(${JSON.stringify(arg)})`, returnByValue: true, awaitPromise: true,
      });
      if (answer.exceptionDetails) throw new Refusal("REFERENCE_BROWSER_FAILED");
      return answer.result.value;
    };
    await send("Network.enable");
    await send("Network.setBlockedURLs", { urls: BLOCKED_URLS });
    await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
    const { frameTree } = await send("Page.getFrameTree");
    await send("Page.setDocumentContent", { frameId: frameTree.frame.id, html });
    await poll(async () => {
      const selected = await evaluate(selectNative, screen);
      if (selected === "invalid") throw new Refusal("REFERENCE_CONTROLS_INVALID");
      return selected === "selected";
    });
    return await poll(() => evaluate(projectSelected, { identityAttributes: IDENTITY_ATTRIBUTES, settleMs: SETTLE_MS }));
  } catch (error) {
    if (error instanceof Refusal) throw error;
    throw new Refusal("REFERENCE_BROWSER_FAILED");
  } finally {
    for (const callback of cleanup.reverse()) {
      try {
        await callback();
      } catch {
        // Browser cleanup diagnostics may include profile paths.
      }
    }
  }
}

function publish(output, elements) {
  let scratch;
  try {
    scratch = fs.mkdtempSync(path.join(path.dirname(output), ".hypotrail-reference-"));
    const temporary = path.join(scratch, "evidence.json");
    fs.writeFileSync(temporary, JSON.stringify(elements) + "\n", { mode: 0o600 });
    fs.linkSync(temporary, output);
  } catch {
    throw new Refusal("REFERENCE_OUTPUT_FAILED");
  } finally {
    if (scratch) fs.rmSync(scratch, { recursive: true, force: true });
  }
}

async function main(args) {
  try {
    const { reference, sha256, screen, output } = argumentsOf(args);
    const elements = await project(pinnedHtml(reference, sha256), screen);
    publish(output, elements);
    console.log("REFERENCE_PROJECTED", elements.length);
  } catch (error) {
    console.log(error instanceof Refusal ? error.message : "REFERENCE_PROJECTION_FAILED");
    process.exitCode = error instanceof Refusal ? error.status : 1;
  }
}

void main(process.argv.slice(2));
