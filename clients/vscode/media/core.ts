// Webview runtime of the journey panel, ported from the companion's media/core.js. It owns the state of the page, the render
// loop, the folds and the focus kept across re-renders (FOLD-1 to FOLD-3, FOCUS-1 to FOCUS-4), the panel theme (THEME-1 to
// THEME-5), the popovers of the sticky header (PG-14), navigation to an anchor, the live region, the modal and tooltip hosts,
// the message whitelist, and the vscode.setState helpers. Spec 5.3 adds the scroll position, the focused element and the
// "What if?" sliders to the kept state, restored after the panel is hidden or reloaded. English only (G-9): the French
// layer of the companion is not ported. Views never call acquireVsCodeApi, never parse study text as HTML, and never set a
// `style` attribute.
//
// Public API: Hypotrail.el(tag, attrs, children), Hypotrail.svg(tag, attrs, children), Hypotrail.register(name, def),
// Hypotrail.send(message), Hypotrail.modal({title, body, actions}), Hypotrail.tooltip.attach(target, contentFn),
// Hypotrail.navigate({anchor, kind?, id?}), Hypotrail.renderOutcome(outcome), Hypotrail.PALETTE, Hypotrail.start().
(() => {
  const P = () => Hypotrail.protocol;
  const C = () => Hypotrail.copy.core;
  const PALETTE = ["accent", "baseline", "muted", "fg", "warn", "error", "done", "experiment", "border", "bg", "surface", "link", "none"];
  const SVG_NS = ["http:", "", "www.w3.org", "2000", "svg"].join("/");
  const STAGES = ["v0", "v1", "v2", "v3"];
  // The only setState keys: the companion's, and the scroll, focus and "What if?" sliders of spec 5.3. An open drawer is a
  // fold (`t-<drawer>`), kept with the folds, as in the companion.
  const UI_KEYS = ["askDraft", "folds", "study", "language", "theme", "scroll", "focus", "whatif"];
  const LANGUAGES = ["en"];
  const THEMES = ["auto", "dark", "light"];
  const MAX_FOLDS = 300;
  // The keys that belong to one study (decision CR.2): dropped when `init` names another.
  const STUDY_KEYS = ["askDraft", "folds", "scroll", "focus", "whatif"];
  // Messages the frame handles itself; the others (learn_state) are only forwarded to the views' onMessage.
  const CORE_TYPES = ["init", "snapshot", "view_data", "load_error", "busy", "progress", "outcome", "notice", "navigate"];
  const FOCUSABLE = 'button, summary, select, input, textarea, [tabindex="0"], [tabindex="-1"][data-anchor]';

  type Ui = Record<string, any>;
  let api: JourneyVsCodeApi | null = null;
  const views: JourneyView[] = [];
  const diagnostics = { dropped: 0, ignored: 0 };
  const state: Record<string, any> = {
    init: { stage: "v0", reviewer: false, learningLayer: true, chatInsert: false, task: null, language: "auto", panelContract: null, surface: "panel" },
    snapshot: null, data: {}, errors: {}, busy: null, progress: null, outcomes: {}, lastOutcome: null,
    loadError: null, notice: null, lastRead: null, requested: {}, pendingNav: null, popover: null, copied: null,
    epoch: 0, loadEpoch: {},
  };
  let ui: Ui = {};
  let root: HTMLElement | null = null;
  let ageNode: Element | null = null;
  let rendering = false;
  // After a reload, the kept scroll and focus are put back once the first read is drawn.
  let initialized = false;
  let restoring = false;
  let scrollTimer: ReturnType<typeof setTimeout> | null = null;

  // --- DOM helpers ----------------------------------------------------------------------

  function setAttrs(node: HTMLElement | SVGElement, attrs: JourneyAttributes, isSvg: boolean): void {
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      const name = key.toLowerCase();
      if (["style", "innerhtml", "outerhtml", "html", "srcdoc"].includes(name)) {
        throw new Error(`Attribute ${key} is not allowed`);
      }
      if (key === "text") node.textContent = String(value);
      else if (key === "class" || key === "className") {
        for (const token of String(value).split(/\s+/).filter(Boolean)) node.classList.add(token);
      } else if (key === "css") {
        if (typeof value !== "object") throw new Error("CSS properties must be an object");
        for (const [property, propertyValue] of Object.entries(value)) node.style.setProperty(property, String(propertyValue));
      } else if (name.startsWith("on")) {
        if (typeof value !== "function") throw new Error(`${key} must be a function`);
        node.addEventListener(name.slice(2), value);
      } else if (isSvg && (key === "fill" || key === "stroke")) {
        if (typeof value === "string" && /^url\(#ht-[a-z0-9-]+\)$/.test(value)) node.setAttribute(key, value);
        else if (typeof value === "string" && PALETTE.includes(value)) node.classList.add(`ht-${key}-${value}`);
        else throw new Error(`${key} must be a palette colour`);
      } else {
        node.setAttribute(key, value === true ? "" : String(value));
      }
    }
  }

  function append<T extends Node>(node: T, children: JourneyChild[]): T {
    for (const child of children || []) {
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) append(node, child);
      else node.appendChild(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
    }
    return node;
  }

  /** An HTML element; text is always a text node (INV-9). */
  function el<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: JourneyAttributes = {}, children: JourneyChild[] = []): HTMLElementTagNameMap[K] {
    const node = document.createElement(tag);
    setAttrs(node, attrs, false);
    append(node, children);
    if (tag === "p") listParagraph(node);
    return node;
  }

  /**
   * #589 (owner, 2026-12-05): facts that run on with ";" are listed as bullets, in the same words. Splits at a ";"
   * outside brackets and quotes: the sentences before the run lead it, the sentences after its last fact follow it.
   * A run is three facts or more, or two announced by a colon.
   */
  function listed(text: string): { lead: string; items: string[]; tail: string } | null {
    const cuts: number[] = [];
    let depth = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if ("([{«“".includes(ch)) depth++;
      else if (")]}»”".includes(ch)) depth = Math.max(0, depth - 1);
      else if (depth === 0 && ch === ";" && text[i + 1] === " ") cuts.push(i);
    }
    if (!cuts.length) return null;
    const head = text.slice(0, cuts[0]);
    // The lead: the sentences before the one the run starts in, or the words before a colon of that sentence.
    const sentence = Math.max(head.lastIndexOf(". "), head.lastIndexOf("? "));
    const colon = head.indexOf(": ", sentence + 1);
    const leadEnd = colon >= 0 ? colon + 1 : sentence >= 0 ? sentence + 1 : 0;
    const pieces = [text.slice(leadEnd, cuts[0]), ...cuts.map((cut, k) => text.slice(cut + 2, k + 1 < cuts.length ? cuts[k + 1] : undefined))];
    // The tail: the sentences after the one the run ends in.
    const last = pieces[pieces.length - 1];
    const stop = last.search(/[.?] (?=[A-Z«“])/);
    const tail = stop >= 0 ? last.slice(stop + 2) : "";
    if (stop >= 0) pieces[pieces.length - 1] = last.slice(0, stop + 1);
    const items = pieces.map((piece) => piece.trim()).filter(Boolean);
    // A run: three facts or more, or two after a colon that announces them. One ";" between two clauses stays a sentence.
    return items.length >= (colon >= 0 ? 2 : 3) ? { lead: text.slice(0, leadEnd).trim(), items, tail: tail.trim() } : null;
  }

  /** A paragraph of plain text whose facts run on with ";" becomes its lead, a bulleted list and its tail. */
  function listParagraph(node: HTMLElement): void {
    if (node.childNodes.length === 0 || [...node.childNodes].some((child) => child.nodeType !== Node.TEXT_NODE)) return;
    const parts = listed(node.textContent || "");
    if (!parts) return;
    node.textContent = "";
    node.setAttribute("data-listed", String(parts.items.length));
    if (parts.lead) node.appendChild(el("span", { className: "ht-listlead", text: parts.lead }));
    node.appendChild(el("ul", { className: "ht-listed" }, parts.items.map((item) => el("li", { text: item }))));
    if (parts.tail) node.appendChild(el("span", { className: "ht-listlead", text: parts.tail }));
  }

  /** An SVG element; geometry by attributes, colour by palette name. */
  function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: JourneyAttributes = {}, children: JourneyChild[] = []): SVGElementTagNameMap[K] {
    const node = document.createElementNS(SVG_NS, tag) as SVGElementTagNameMap[K];
    setAttrs(node, attrs, true);
    return append(node, children);
  }

  const isPlain = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === "object" && !Array.isArray(value);
  const esc = (text: string): string => (typeof CSS !== "undefined" && CSS.escape ? CSS.escape(text) : text);

  // --- language (G-9: English only) -------------------------------------------------------

  function language(): string {
    return "en";
  }

  function setLanguage(lang: string): void {
    if (!LANGUAGES.includes(lang)) return;
    uiState.set("language", lang);
    render();
  }

  // --- theme (THEME-1 to THEME-5) ------------------------------------------------------------

  function theme(): string {
    return THEMES.includes(ui.theme) ? ui.theme : "auto";
  }
  /** High Contrast is the editor's (or the system's): it overrides the panel theme (THEME-4). */
  function highContrast(): boolean {
    const body = document.body;
    const forced = typeof matchMedia === "function" && matchMedia("(forced-colors: active)").matches;
    return Boolean(body && (body.classList.contains("vscode-high-contrast") || body.classList.contains("vscode-high-contrast-light"))) || forced;
  }
  function applyTheme(): void {
    if (document.body) document.body.setAttribute("data-theme", theme());
  }
  // The host keeps the choice across reloads.
  function setTheme(value: string): void {
    if (!THEMES.includes(value)) return;
    uiState.set("theme", value === "auto" ? undefined : value);
    send({ type: "set_theme", theme: value });
    applyTheme();
    render();
  }

  // --- state helpers ----------------------------------------------------------------------

  function keep(): void {
    try { api?.setState?.(ui); } catch { /* no state */ }
  }
  const uiState = {
    get: (key: string): any => (UI_KEYS.includes(key) ? ui[key] : undefined),
    set(key: string, value: unknown): void {
      if (!UI_KEYS.includes(key)) throw new Error(`setState key ${key} is not allowed`);
      if (value === undefined) delete ui[key]; else ui[key] = value;
      keep();
    },
  };

  /** Keep the setState keys only, each value of its form; other keys are dropped. */
  function sanitize(): void {
    if (!isPlain(ui)) ui = {};
    for (const key of Object.keys(ui)) if (!UI_KEYS.includes(key)) delete ui[key];
    if (typeof ui.askDraft !== "string") delete ui.askDraft;
    if (ui.study !== undefined && !(typeof ui.study === "string" && /^[0-9a-f]{16}$/.test(ui.study))) delete ui.study;
    if (ui.language !== undefined && !LANGUAGES.includes(ui.language)) delete ui.language;
    if (ui.theme !== undefined && !["dark", "light"].includes(ui.theme)) delete ui.theme;
    if (ui.scroll !== undefined && !(typeof ui.scroll === "number" && Number.isFinite(ui.scroll) && ui.scroll >= 0)) delete ui.scroll;
    if (ui.focus !== undefined && !(typeof ui.focus === "string" && ui.focus.length <= 300)) delete ui.focus;
    // "What if?" keeps its sliders by name, each a finite number (T37 draws them).
    if (ui.whatif !== undefined && !(isPlain(ui.whatif) && Object.values(ui.whatif).every((value) => typeof value === "number" && Number.isFinite(value)))) delete ui.whatif;
    if (ui.folds !== undefined) {
      if (!isPlain(ui.folds)) delete ui.folds;
      else {
        const entries = Object.entries(ui.folds).filter(([key, value]) => key.length <= 200 && typeof value === "boolean");
        ui.folds = Object.fromEntries(entries.slice(-MAX_FOLDS));
      }
    }
  }

  /** `init` names the study (CR.2): the question draft, the folds, the scroll and the focus of another study are dropped. */
  function bindStudy(study: unknown): void {
    if (typeof study !== "string" || ui.study === study) return;
    if (ui.study !== undefined) restoring = false;
    for (const key of STUDY_KEYS) delete ui[key];
    ui.study = study;
    keep();
  }

  // --- folds (FOLD-1 to FOLD-3) ---------------------------------------------------------------

  const renderedFolds = new WeakMap<HTMLDetailsElement, boolean>();
  let renderedStudy: string | undefined;

  /** The kept state of a fold, or undefined when the person never set it (its default applies). */
  function foldState(id: string): boolean | undefined {
    const folds = ui.folds;
    return folds && Object.prototype.hasOwnProperty.call(folds, id) ? folds[id] : undefined;
  }
  function setFold(id: string, open: boolean): void {
    const folds = { ...(ui.folds || {}) };
    delete folds[id];
    folds[id] = open === true;
    const keys = Object.keys(folds);
    for (const key of keys.slice(0, Math.max(0, keys.length - MAX_FOLDS))) delete folds[key];
    uiState.set("folds", folds);
  }
  const isOpen = (id: string, fallback?: boolean): boolean => {
    const kept = foldState(id);
    return kept === undefined ? Boolean(fallback) : kept;
  };

  type FoldOptions = { summary: JourneyChild; open?: boolean; className?: string; attrs?: JourneyAttributes; summaryAttrs?: JourneyAttributes };

  /**
   * A fold of the page: `<details data-fold-id>` whose open state is kept (FOLD-1). Its body (`content()`) is built only
   * while it is open, so a closed fold reads nothing; opening it re-renders the page with the body.
   */
  function fold(id: string, { summary, open = false, className = "", attrs = {}, summaryAttrs = {} }: FoldOptions, content?: (() => JourneyChild) | JourneyChild): HTMLDetailsElement {
    const opened = isOpen(id, open);
    const node = el("details", {
      className, "data-fold-id": id, "data-fold-default": open ? "open" : "closed",
      "data-lazy": typeof content === "function" ? "true" : null, open: opened ? true : null, ...attrs,
    }, [
      el("summary", { "data-focus-id": `fold:${id}`, ...summaryAttrs }, Array.isArray(summary) ? summary : [summary]),
    ]);
    if (opened && typeof content === "function") append(node, [content()]);
    else if (content && typeof content !== "function") append(node, [content]);
    return node;
  }

  function onToggle(event: Event): void {
    const details = event.target;
    if (rendering || !(details instanceof HTMLDetailsElement)) return;
    const id = details.getAttribute("data-fold-id");
    if (!id) return;
    renderedFolds.set(details, details.open);
    const fallback = details.getAttribute("data-fold-default") === "open";
    if (details.open === isOpen(id, fallback)) return;
    setFold(id, details.open);
    // A lazy fold builds its body when it opens (and drops it when it closes).
    if (details.getAttribute("data-lazy") === "true") render();
  }

  function keepPendingFolds(node: HTMLElement): void {
    if (renderedStudy !== ui.study) return;
    // A host message can repaint after a native summary click but before its toggle event. The companion's render loop
    // (media/core.js) rebuilt the fold from the kept state and lost that click. Keeping it is declared in parity table row G-37, Pending: the owner decides.
    for (const details of node.querySelectorAll<HTMLDetailsElement>("details[data-fold-id]")) {
      const before = renderedFolds.get(details);
      const id = details.getAttribute("data-fold-id");
      if (id && before !== undefined && before !== details.open && foldState(id) !== details.open) setFold(id, details.open);
    }
  }

  /**
   * Every table can turn into cards on a narrow panel (core.css, below 600 px): each body cell gets its column's head text as
   * `data-label`. A table in a region that scrolls on purpose (`data-scroll-ok`) stays a table.
   */
  function cardTables(node: HTMLElement): void {
    for (const table of node.querySelectorAll("table")) {
      if (table.closest("[data-scroll-ok]")) continue;
      const heads = [...table.querySelectorAll("thead th")].map((th) => (th.textContent || "").trim());
      table.classList.add("ht-cardable");
      for (const row of table.querySelectorAll("tbody tr")) {
        [...row.children].forEach((cell, index) => { if (heads[index] !== undefined) cell.setAttribute("data-label", heads[index]); });
      }
    }
  }

  /**
   * Every `details` of the page carries a stable fold id (FOLD-1), and every focusable element a stable focus id (FOCUS-1): the
   * ones a view did not name get one from their place, the nearest named ancestor (fold, anchor, block) and their rank inside it.
   */
  function nameRest(node: HTMLElement): void {
    const owner = (child: Element): string => {
      const named = child.parentElement && child.parentElement.closest("[data-fold-id], [data-anchor], [data-block], [data-drawer]");
      return named ? (named.getAttribute("data-fold-id") || named.getAttribute("data-anchor") || named.getAttribute("data-block")
        || named.getAttribute("data-drawer") || "page") : "page";
    };
    const ranks: Record<string, number> = {};
    for (const details of node.querySelectorAll<HTMLDetailsElement>("details:not([data-fold-id])")) {
      const key = `${owner(details)}~d`;
      ranks[key] = (ranks[key] || 0) + 1;
      const id = `${key}${ranks[key]}`;
      details.setAttribute("data-fold-id", id);
      details.setAttribute("data-fold-default", details.open ? "open" : "closed");
      const kept = foldState(id);
      if (kept !== undefined && kept !== details.open) details.open = kept;
    }
    for (const focusable of node.querySelectorAll(FOCUSABLE)) {
      if (focusable.hasAttribute("data-focus-id")) continue;
      const tag = focusable.tagName.toLowerCase();
      const hint = focusable.getAttribute("data-copy-question") || focusable.getAttribute("data-term") || focusable.getAttribute("data-write")
        || focusable.getAttribute("data-open") || focusable.getAttribute("data-marimo") || "";
      const key = `${owner(focusable)}~${tag}${hint ? `:${hint}` : ""}`;
      ranks[key] = (ranks[key] || 0) + 1;
      focusable.setAttribute("data-focus-id", `${key}${ranks[key]}`);
    }
  }

  // --- currency (decision CR.1) ---------------------------------------------------------

  function version(): string {
    const snap = state.snapshot;
    return snap ? `${state.revision}:${state.currency || ""}:${state.epoch}` : "";
  }

  function fresh(entry: any): boolean {
    if (!entry || !state.snapshot || !Number.isInteger(entry.revision)) return false;
    if (entry.revision > state.revision) return true;
    return entry.revision === state.revision && (entry.currency || "") === (state.currency || "")
      && (entry.epoch === undefined ? 0 : entry.epoch) === state.epoch;
  }

  function stamp(message: any, epoch = state.epoch): Record<string, unknown> {
    return { revision: message.revision, currency: message.currency || "", epoch };
  }

  /** The person's explicit Refresh (the "more" menu, the load-error Retry): every open block reads again. */
  function refreshAll(): void {
    state.epoch += 1;
    state.requested = {};
    delete state.errors.evidence;
    delete state.errors.whatif;
    send({ type: "refresh" });
  }

  const rank = (stage: string): number => STAGES.indexOf(stage);
  const atLeast = (stage: string): boolean => rank(state.init.stage) >= rank(stage) && rank(stage) >= 0;

  /** Send one whitelisted, validated message to the extension. */
  function send(message: Record<string, unknown> & { type: string }): boolean {
    const { type, ...fields } = message;
    if (state.init.reviewer && type === "run_panel_write") return false;
    const valid = P().validateIncoming(P().envelope(type, fields));
    if (!valid || !api) {
      diagnostics.dropped += 1;
      return false;
    }
    if (valid.type === "load") state.loadEpoch[valid.view as string] = state.epoch;
    api.postMessage(valid);
    return true;
  }

  function register(name: string, def: Omit<JourneyView, "name">): void {
    if (views.some((view) => view.name === name)) throw new Error(`view ${name} is registered twice`);
    if (rank(def.stage) < 0) throw new Error(`view ${name} has an unknown stage`);
    views.push({ name, views: [], outcomes: [], ...def });
  }

  // --- outcome rendering (INV-8) --------------------------------------------------------

  function renderOutcome(outcome: any): HTMLElement | null {
    if (!outcome) return null;
    const c = C();
    const str = (value: unknown): string => (typeof value === "string" ? value : "");
    if (outcome.kind === "refused" && outcome.refusal) {
      const refusal = outcome.refusal;
      const lines: unknown[] = refusal.details || [];
      return el("div", {
        className: "card alert", role: "alert", "data-outcome": "refused", "data-op": outcome.op,
        "data-code": str(refusal.code), "data-reason": str(refusal.reason),
      }, [
        el("p", { className: "title", text: c.refusedTitle(str(refusal.code), refusal.reason) }),
        el("p", { text: str(refusal.human), "data-human": true }),
        el("p", { className: "muted", text: c.engineVerbatim }),
        el("blockquote", { text: str(refusal.engineMessage), "data-engine-message": true }),
        lines.length ? el("ul", {}, lines.map((line) => el("li", { text: str(line) }))) : null,
        outcome.message ? el("p", { text: outcome.message }) : null,
      ]);
    }
    if (outcome.kind === "ok" || outcome.kind === "ok_with_problems" || outcome.kind === "not_promoted") {
      const recorded = outcome.recorded || {};
      const title = outcome.kind === "ok" ? c.done[outcome.op] : outcome.kind === "not_promoted" ? c.notPromotedTitle : c.problemsTitle;
      return el("div", { className: "card success", role: "status", "data-outcome": outcome.kind, "data-op": outcome.op }, [
        el("p", { className: "title", text: title }),
        typeof recorded.userWords === "string" ? el("p", {}, [c.recordedWords, el("q", { text: recorded.userWords })]) : null,
        (outcome.artifacts || []).length ? el("ul", {}, outcome.artifacts.map((artifact: any) => el("li", { text: str(artifact.message) }))) : null,
        outcome.message ? el("p", { text: outcome.message }) : null,
      ]);
    }
    const title = outcome.kind === "failed" ? c.failedTitle : outcome.kind === "cancelled" ? c.cancelledTitle : c.invalidTitle;
    return el("div", { className: "card alert", role: "alert", "data-outcome": str(outcome.kind), "data-op": outcome.op }, [
      el("p", { className: "title", text: title }),
      outcome.message ? el("p", { text: str(outcome.message) }) : null,
    ]);
  }

  // --- modal and tooltip hosts ----------------------------------------------------------------

  type ModalAction = { label: string; value: unknown; primary?: boolean };
  let modalOpen: { close(value: unknown): void } | null = null;
  function modal({ title, body, actions }: { title: string; body: JourneyChild; actions?: ModalAction[] }): Promise<unknown> {
    if (modalOpen) modalOpen.close(null);
    const opener = document.activeElement as HTMLElement | null;
    return new Promise((resolve) => {
      const id = `modal-title-${Date.now()}`;
      const buttons = (actions || []).map((action) => el("button", {
        type: "button", className: action.primary ? "" : "secondary",
        "data-modal-action": String(action.value), text: action.label, onclick: () => close(action.value),
      }));
      buttons.push(el("button", { type: "button", className: "secondary", text: C().modalCancel, onclick: () => close(null) }));
      const dialog = el("div", { className: "ht-modal", role: "dialog", "aria-modal": "true", "aria-labelledby": id }, [
        el("h2", { id, text: title }), el("div", {}, [body]), el("div", { className: "ht-actions" }, buttons)]);
      const overlay = el("div", { className: "ht-overlay" }, [dialog]);
      function close(value: unknown): void {
        overlay.remove();
        modalOpen = null;
        if (opener && typeof opener.focus === "function") opener.focus();
        resolve(value);
      }
      overlay.addEventListener("keydown", (event) => {
        if (event.key === "Escape") { event.preventDefault(); close(null); }
        if (event.key === "Tab") {
          const items = [...dialog.querySelectorAll<HTMLElement>('button, textarea, input, select, [tabindex="0"]')];
          const first = items[0];
          const last = items[items.length - 1];
          if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
          else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        }
      });
      document.body.appendChild(overlay);
      modalOpen = { close };
      (buttons[0] || dialog).focus();
    });
  }

  let tooltipCount = 0;
  const tooltip = {
    attach(target: HTMLElement, contentFn: () => JourneyChild): HTMLElement {
      tooltipCount += 1;
      const id = `ht-tooltip-${tooltipCount}`;
      let tip: HTMLElement | null = null;
      const hide = (): void => { if (tip) { tip.remove(); tip = null; } };
      const show = (): void => {
        hide();
        tip = el("div", { id, role: "tooltip", className: "ht-tooltip" }, [contentFn()]);
        target.after(tip);
      };
      target.setAttribute("aria-describedby", id);
      if (!target.hasAttribute("tabindex") && !/^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(target.tagName)) target.setAttribute("tabindex", "0");
      target.addEventListener("mouseenter", show);
      target.addEventListener("focus", show);
      target.addEventListener("mouseleave", hide);
      target.addEventListener("blur", hide);
      target.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });
      return target;
    },
  };

  // --- navigation (NAV-1, FOLD-3) --------------------------------------------------------

  /** The folds that hold an anchor: its phase, its step, its figure, or its drawer. */
  function foldsOf(anchor: string, page: any): string[] {
    const out: string[] = [];
    const step = String(anchor || "").match(/^path:([a-z_]+)(?:\/(.+))?$/);
    if (step && page) {
      const phase = (page.path?.phases || []).find((each: any) => each.steps.some((s: any) => s.id === step[1]));
      if (phase && phase.kind !== "later") out.push(`ph-${phase.moment}`);
      out.push(`st-${step[1]}`);
      if (step[2]) out.push(`fig-${step[2]}`);
    }
    if (anchor === "path" && atLeast("v2")) out.push("ledger");
    const drawer = String(anchor || "").match(/^tools:([a-z]+)$/);
    if (drawer) out.push(`t-${drawer[1]}`);
    return out;
  }

  /**
   * Go to an anchor: open every fold that holds it and record them as opened (FOLD-3), then, after the render, scroll it below
   * the sticky region, focus its own heading and highlight it for 2 s (NAV-1).
   */
  function navigate(target: { anchor: string; kind?: string; id?: string }): boolean {
    if (!target || typeof target.anchor !== "string") return false;
    const page = pageModel();
    for (const id of foldsOf(target.anchor, page)) setFold(id, true);
    state.pendingNav = target;
    state.popover = null;
    restoring = false;
    render();
    return true;
  }

  function applyNavigation(): void {
    const target = state.pendingNav;
    if (!target) return;
    state.pendingNav = null;
    let node = document.querySelector<HTMLElement>(`[data-anchor="${esc(target.anchor)}"]`);
    if (!node) node = document.querySelector<HTMLElement>('[data-anchor="path"]');
    if (!node) return;
    const own = node;
    const heading = (own.matches("h2, h3, h4, summary") ? own : null)
      || [...own.querySelectorAll<HTMLElement>("h2, h3, h4, summary")].find((h) => h.closest("[data-anchor]") === own) || own;
    if (!heading.hasAttribute("tabindex") && heading.tagName !== "SUMMARY") heading.setAttribute("tabindex", "-1");
    const top = document.querySelector('[data-block="header"]');
    const offset = top ? top.getBoundingClientRect().height + 8 : 0;
    const y = own.getBoundingClientRect().top + window.scrollY - offset;
    window.scrollTo(0, Math.max(0, y));
    heading.focus({ preventScroll: true });
    own.classList.add("ht-highlight");
    setTimeout(() => own.classList.remove("ht-highlight"), 2000);
  }

  // --- popovers of the sticky region (PG-6, PG-14, FOCUS-3) -----------------------------------

  let popoverOpened: string | null = null;
  function togglePopover(name: string): void {
    state.popover = state.popover === name ? null : name;
    render();
    if (!state.popover) focusOpener(name);
  }
  function closePopover(): void {
    const was = state.popover;
    if (!was) return;
    state.popover = null;
    render();
    focusOpener(was);
  }
  function focusOpener(name: string): void {
    const opener = document.querySelector<HTMLElement>(`[data-popover-opener="${name}"]`);
    if (opener) opener.focus();
  }

  // --- the page --------------------------------------------------------------------------------

  /** The page model of the snapshot (src/journey/models/page.ts, when the document carries it). */
  function pageModel(): any {
    if (!state.snapshot || !Hypotrail.pageModel) return null;
    return Hypotrail.pageModel.toPageModel(state.snapshot, {
      stage: state.init.stage, reviewer: state.init.reviewer, lang: language(), learningLayer: state.init.learningLayer,
    });
  }

  function ageText(): string {
    const c = Hypotrail.copy.page;
    if (state.lastRead === null || !c) return "";
    const seconds = Math.round((Date.now() - state.lastRead) / 1000);
    return seconds < 10 ? c.ageNow : seconds < 60 ? c.ageSeconds(seconds) : c.ageMinutes(Math.floor(seconds / 60));
  }

  function liveRegion(): HTMLElement {
    const owned = new Set(views.flatMap((view) => view.outcomes || []));
    const outcome = state.lastOutcome && !owned.has(state.lastOutcome.op) ? state.lastOutcome : null;
    const notice = state.notice;
    return el("div", { id: "outcome", "aria-live": "polite", className: "ht-live" }, [
      notice ? el("p", { className: "hold", role: notice.politeness === "assertive" ? "alert" : "status", "data-notice": true, text: notice.text }) : null,
      renderOutcome(outcome),
    ]);
  }

  function context(view: JourneyView | null): Record<string, any> {
    return {
      init: { ...state.init }, stage: state.init.stage, reviewer: state.init.reviewer, task: state.init.task,
      learningLayer: state.init.learningLayer, chatInsert: state.init.chatInsert,
      snapshot: state.snapshot, writeSequence: state.revision, page: null,
      data: (name: string) => state.data[name] || null,
      error: (name: string) => state.errors[name] || null,
      busy: Boolean(state.busy), busyOp: state.busy ? state.busy.op : null, busyTarget: state.busy ? state.busy.target : null,
      // The chat's planned work while it runs (#589), else null.
      progress: () => state.progress,
      send, load: (name: string, extra?: Record<string, unknown>) => send({ type: "load", view: name, ...(extra || {}) }),
      wanted: (name: string) => Boolean(state.requested[`${name}@${version()}`]) && !state.errors[name],
      /** Ask for a data view once per version (CR.1); a closed fold never calls it. */
      want: (name: string) => {
        const key = `${name}@${version()}`;
        if (fresh(state.data[name]) || state.requested[key] || state.errors[name]) return;
        state.requested[key] = true;
        send({ type: "load", view: name });
      },
      version, fresh, stamp, epoch: () => state.epoch,
      retry: (name: string) => {
        delete state.errors[name];
        for (const key of Object.keys(state.requested)) if (key.startsWith(`${name}@`)) delete state.requested[key];
      },
      ui: uiState, wordsArea,
      outcome: (target: string) => state.outcomes[target] || null,
      renderOutcome, el, svg, format: Hypotrail.format, components: Hypotrail.components, copy: Hypotrail.copy,
      gate: (stage: string, node: Element | null) => (atLeast(stage) && node ? (rank(stage) > 0 ? node.setAttribute("data-stage", stage) : null, node) : null),
      atLeast, modal, tooltip, navigate, fold, isOpen, setFold,
      language, theme, highContrast, setTheme, setLanguage, refreshAll, ageText,
      popover: () => state.popover, togglePopover, closePopover,
      copied: () => state.copied,
      loadError: () => state.loadError, lastRead: () => state.lastRead,
      placeholder: () => el("p", { className: "muted", "data-placeholder": view ? view.name : "", text: C().notAvailable }),
      rerender: () => render(),
    };
  }

  /**
   * The only textarea of the panel (INV-5): the question of "Ask the agent about this". It starts empty and is never filled by
   * the panel; the only value it ever gets is the person's own draft (`askDraft`).
   */
  function wordsArea({ kind, onInput = null, ...attrs }: { kind: string; onInput?: ((value: string) => void) | null } & JourneyAttributes): HTMLTextAreaElement {
    if (kind !== "askDraft") throw new Error("askDraft only");
    const area = el("textarea", { spellcheck: "true", autocomplete: "off", "data-words": kind, ...attrs });
    area.value = String(ui.askDraft || "");
    area.addEventListener("input", () => {
      uiState.set("askDraft", area.value || undefined);
      if (onInput) onInput(area.value);
    });
    return area;
  }

  /** Put the focus back on the element of a focus id, or on its block's heading. */
  function focusAgain(focusId: string | null, block: string | null, selection: [number, number] | null): boolean {
    if (!root || !focusId) return false;
    const again = root.querySelector<HTMLElement>(`[data-focus-id="${esc(focusId)}"]`)
      || (block ? root.querySelector<HTMLElement>(`[data-block="${esc(block)}"] h2, [data-block="${esc(block)}"] h1`) : null);
    if (!again) return false;
    if (!again.hasAttribute("tabindex") && /^H[1-6]$/.test(again.tagName)) again.setAttribute("tabindex", "-1");
    again.focus({ preventScroll: true });
    if (selection && again instanceof HTMLTextAreaElement) again.setSelectionRange(selection[0], selection[1]);
    return true;
  }

  /**
   * One render of the page: the registered views draw the sticky region and the flow. The folds, the focus (FOCUS-1, FOCUS-2)
   * and the scroll are kept; after a reload, the kept scroll and focus are put back on the first drawn read.
   */
  function render(): void {
    if (!root || rendering) return;
    rendering = true;
    try {
      keepPendingFolds(root);
      applyTheme();
      const active = document.activeElement;
      const focusHolder = active && active.closest ? active.closest("[data-focus-id]") : null;
      const focusId = focusHolder ? focusHolder.getAttribute("data-focus-id") : null;
      const blockHolder = focusHolder ? focusHolder.closest("[data-block]") : null;
      const focusBlock = blockHolder ? blockHolder.getAttribute("data-block") : null;
      const selection: [number, number] | null = active instanceof HTMLTextAreaElement || active instanceof HTMLInputElement
        ? [active.selectionStart ?? 0, active.selectionEnd ?? 0] : null;
      const scroll = window.scrollY;
      const page = pageModel();
      const out: JourneyChild[] = [];
      for (const view of initialized ? views : []) {
        if (typeof view.render !== "function" || !atLeast(view.stage)) continue;
        const ctx = context(view);
        ctx.page = page;
        try {
          out.push(view.render(state.snapshot, ctx) as JourneyChild);
        } catch (error) {
          out.push(el("p", { className: "alert", role: "alert", "data-view-error": view.name, text: `${C().viewError} ${String((error as Error)?.message || error)}` }));
        }
      }
      if (!out.length && state.loadError !== null) {
        out.push(el("p", { role: "status", text: state.loadError.message }));
      }
      root.textContent = "";
      append(root, [...out, liveRegion()]);
      if (state.init.reviewer) for (const node of root.querySelectorAll("[data-write]")) node.remove();
      nameRest(root);
      renderedStudy = ui.study;
      for (const details of root.querySelectorAll<HTMLDetailsElement>("details[data-fold-id]")) renderedFolds.set(details, details.open);
      cardTables(root);
      if (Hypotrail.terms && typeof Hypotrail.terms.place === "function") Hypotrail.terms.place(root);
      ageNode = root.querySelector('[data-literal="age"]');
      const restore = restoring && state.snapshot !== null;
      window.scrollTo(0, restore && typeof ui.scroll === "number" ? ui.scroll : scroll);
      if (state.popover && popoverOpened !== state.popover) {
        const pop = root.querySelector<HTMLElement>("[data-popover]");
        if (pop) pop.focus();
      } else if (restore) {
        focusAgain(typeof ui.focus === "string" ? ui.focus : null, null, null);
      } else {
        focusAgain(focusId, focusBlock, selection);
      }
      if (restore) restoring = false;
      popoverOpened = state.popover;
    } finally {
      rendering = false;
    }
    applyNavigation();
  }

  // --- kept scroll and focus (spec 5.3) ---------------------------------------------------------

  function onScroll(): void {
    if (rendering || restoring) return;
    if (scrollTimer) clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => {
      scrollTimer = null;
      uiState.set("scroll", Math.max(0, Math.round(window.scrollY)));
    }, 100);
  }

  // Focus that leaves the page for nothing is not kept: a reload does not put it back on a control the person left.
  function onBlur(event: FocusEvent): void {
    if (rendering || restoring || event.relatedTarget !== null) return;
    setTimeout(() => {
      if (!rendering && (document.activeElement === null || document.activeElement === document.body) && ui.focus !== undefined) uiState.set("focus", undefined);
    }, 0);
  }

  function onFocus(event: FocusEvent): void {
    if (rendering || restoring) return;
    const target = event.target instanceof Element ? event.target.closest("[data-focus-id]") : null;
    const id = target ? target.getAttribute("data-focus-id") : null;
    if (id && id !== ui.focus) uiState.set("focus", id);
  }

  // --- incoming messages ------------------------------------------------------------------

  function onSnapshot(message: JourneyPanelMessage): void {
    if (state.revision !== message.revision) {
      state.notice = null;
      state.copied = null;
      delete state.errors.evidence;
      delete state.errors.whatif;
    }
    state.snapshot = message.model;
    state.revision = message.revision;
    state.currency = message.currency || "";
    state.loadError = null;
    state.lastRead = Date.now();
  }

  function onMessage(event: MessageEvent<unknown>): void {
    const message = P().validateOutgoing(event.data);
    if (!message) { diagnostics.ignored += 1; return; }
    const m = message as Record<string, any>;
    let redraw = true;
    switch (m.type) {
      case "init":
        initialized = true;
        bindStudy(m.study);
        if (THEMES.includes(m.theme)) uiState.set("theme", m.theme === "auto" ? undefined : m.theme);
        state.init = {
          stage: m.stage, reviewer: m.reviewer, learningLayer: m.learningLayer, chatInsert: m.chatInsert, task: m.task,
          canSwitch: m.canSwitch === true,
          writesAvailable: m.writesAvailable === true,
          marimo: m.marimo || null, language: m.language || "auto",
          panelContract: Number.isInteger(m.panelContract) ? m.panelContract : null,
          surface: m.surface === "whatif" ? "whatif" : "panel",
        };
        break;
      case "snapshot": onSnapshot(message); break;
      case "view_data":
        state.data[m.view] = {
          ...stamp(m, state.loadEpoch[m.view] === undefined ? state.epoch : state.loadEpoch[m.view]),
          model: m.model, resultId: m.resultId || null,
        };
        delete state.errors[m.view];
        for (const key of Object.keys(state.requested)) {
          if (key.startsWith(`${m.view}@`) && key !== `${m.view}@${version()}`) delete state.requested[key];
        }
        break;
      case "load_error":
        if (m.view === null) {
          state.loadError = { message: m.message, detail: m.detail };
        }
        else state.errors[m.view] = { message: m.message, detail: m.detail };
        break;
      case "busy": state.busy = m.busy ? { op: m.op, target: m.target || null } : null; break;
      case "progress":
        state.progress = m.running ? { index: m.index, total: m.total, stepN: m.stepN ?? null, stepsTotal: m.stepsTotal ?? null,
          stepName: m.stepName ?? null, command: m.command || "" } : null;
        break;
      case "outcome":
        state.lastOutcome = m;
        if (m.target) state.outcomes[m.target] = m;
        state.notice = null;
        break;
      case "notice":
        state.notice = { text: m.text, politeness: m.politeness };
        state.copied = m.copied ?? null;
        break;
      case "navigate":
        // The host keeps a link's anchor until the page says it reached it.
        if (navigate(m as { anchor: string })) send({ type: "navigated", anchor: m.anchor });
        redraw = false;
        break;
      default: break;
    }
    const forwarded = !CORE_TYPES.includes(m.type);
    for (const view of views) {
      if (typeof view.onMessage !== "function") continue;
      try {
        if (view.onMessage(message, context(view)) === false && forwarded) redraw = false;
      } catch { /* a view error never breaks the page */ }
    }
    if (redraw) render();
  }

  function start(): void {
    if (api) return;
    api = acquireVsCodeApi();
    try { ui = (api.getState?.() as Ui) || {}; } catch { ui = {}; }
    sanitize();
    restoring = ui.scroll !== undefined || ui.focus !== undefined;
    keep();
    root = document.getElementById("app");
    // #589: a zoomed chart (components/interactive.ts) keeps its level when a read or a fold draws it again.
    if (root && typeof MutationObserver === "function" && Hypotrail.components && typeof Hypotrail.components.restoreZoom === "function") {
      const restore = Hypotrail.components.restoreZoom as (node: ParentNode) => void;
      new MutationObserver(() => { if (root) restore(root); }).observe(root, { childList: true, subtree: true });
    }
    window.addEventListener("message", onMessage);
    window.addEventListener("scroll", onScroll, { passive: true });
    document.addEventListener("toggle", onToggle, true);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("focusout", onBlur);
    // PG-14: Escape closes a popover (focus back on its button); a click outside closes it.
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && state.popover) { event.preventDefault(); closePopover(); } });
    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!state.popover || !target) return;
      if (target.closest("[data-popover]") || target.closest("[data-popover-opener]")) return;
      closePopover();
    });
    setInterval(() => { if (ageNode) ageNode.textContent = ageText(); }, 15000);
    render();
    send({ type: "ready" });
  }

  /** The registered views, read-only: {name, stage} (tests and diagnostics). */
  const registered = (): { name: string; stage: string }[] => views.map((view) => ({ name: view.name, stage: view.stage }));

  Object.assign(Hypotrail, {
    el, svg, listed, wordsArea, register, send, modal, tooltip, navigate, renderOutcome, start, PALETTE, SVG_NS, STAGES,
    diagnostics, registered, _state: state, fresh, version, language, LANGUAGES, THEMES,
    fold, currentPage: pageModel, theme, highContrast, foldOpen: isOpen, setFold, rerender: () => render(),
  });
})();
