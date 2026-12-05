// Interactive charts (#589, owner decision of 2026-12-05 on chadlis/hypotrail#589, point 5), over the drawn step charts.
// Like a chart library's hover bar, the controls appear only while the pointer or the focus is on a chart:
//   - hover: a mark that stepcharts.ts gave values (`htTip`, a property, not markup) shows them in a floating title;
//   - zoom: a slider (100% to 400%) in the floating bar, Ctrl or Cmd with the wheel on the chart, and a drag to move
//     within the enlarged chart; the bar's "Reset" goes back to 100%.
// At rest the page is the drawn page: nothing is added to it, and a chart at 100% keeps its own size. The floating bar
// and title belong to the document's body, as a popover does. A zoom level is kept per chart for the panel session.
(() => {
  const HT: any = Hypotrail;
  HT.components = HT.components || {};
  const ZOOM = { min: 100, max: 400, step: 25 };
  const levels = new Map<string, number>();
  const sizes = new WeakMap<SVGSVGElement, { w: number; h: number }>();
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  const r2 = (v: number) => Math.round(v * 100) / 100;
  let bar: HTMLElement | null = null;
  let tip: HTMLElement | null = null;
  let current: SVGSVGElement | null = null;
  let hideTimer: ReturnType<typeof setTimeout> | null = null;

  const copy = () => HT.copy.stepcard && HT.copy.stepcard.zoom;
  const chartOf = (node: EventTarget | null): SVGSVGElement | null =>
    node instanceof Element ? node.closest<SVGSVGElement>("svg.sc-svg") : null;

  /** The chart's key: its accessible name and its rank among the charts of that name, stable across reads. */
  function keyOf(svg: SVGSVGElement): string {
    const name = svg.getAttribute("aria-label") || "";
    const same = [...document.querySelectorAll<SVGSVGElement>("svg.sc-svg")].filter((each) => (each.getAttribute("aria-label") || "") === name);
    return `${name}|${same.indexOf(svg)}`;
  }

  function sizeOf(svg: SVGSVGElement): { w: number; h: number } | null {
    const known = sizes.get(svg);
    if (known) return known;
    const w = Number(svg.getAttribute("width"));
    const h = Number(svg.getAttribute("height"));
    if (!ok(w) || !ok(h) || w <= 0 || h <= 0) return null;
    sizes.set(svg, { w, h });
    return { w, h };
  }

  function apply(svg: SVGSVGElement, next: number): number {
    const size = sizeOf(svg);
    if (!size) return ZOOM.min;
    const level = Math.min(ZOOM.max, Math.max(ZOOM.min, Math.round(next / ZOOM.step) * ZOOM.step));
    levels.set(keyOf(svg), level);
    svg.setAttribute("width", String(r2((size.w * level) / 100)));
    svg.setAttribute("height", String(r2((size.h * level) / 100)));
    // A zoomed chart keeps its size and scrolls in its own place; at 100% the page's own style applies again.
    svg.style.maxWidth = level > ZOOM.min ? "none" : "";
    const holder = svg.parentElement;
    if (holder) holder.style.overflow = level > ZOOM.min ? "auto" : "";
    if (holder) holder.style.maxHeight = level > ZOOM.min ? "70vh" : "";
    svg.style.cursor = level > ZOOM.min ? "grab" : "";
    if (svg === current) syncBar(level);
    return level;
  }

  function syncBar(level: number): void {
    const c = copy();
    if (!bar || !c) return;
    const input = bar.querySelector<HTMLInputElement>("input");
    const shown = bar.querySelector<HTMLElement>("output");
    if (input) {
      input.value = String(level);
      input.setAttribute("aria-valuetext", c.value(level));
    }
    if (shown) shown.textContent = c.value(level);
  }

  function place(element: HTMLElement, x: number, y: number): void {
    element.style.left = `${Math.max(4, Math.min(x, window.scrollX + document.documentElement.clientWidth - element.offsetWidth - 4))}px`;
    element.style.top = `${Math.max(4, y)}px`;
  }

  function showBar(svg: SVGSVGElement): void {
    const c = copy();
    if (!c || !sizeOf(svg)) return;
    if (hideTimer) clearTimeout(hideTimer);
    if (!bar) {
      const input = HT.el("input", { type: "range", min: String(ZOOM.min), max: String(ZOOM.max), step: String(ZOOM.step), "aria-label": c.label });
      input.addEventListener("input", () => { if (current) apply(current, Number((input as HTMLInputElement).value)); });
      const reset = HT.el("button", { type: "button", text: c.reset });
      reset.addEventListener("click", () => { if (current) apply(current, ZOOM.min); });
      const made: HTMLElement = HT.el("div", { className: "ht-chartbar", role: "toolbar", "aria-label": c.toolbar }, [input, HT.el("output", {}), reset]);
      made.addEventListener("pointerenter", () => { if (hideTimer) clearTimeout(hideTimer); });
      made.addEventListener("pointerleave", () => scheduleHide());
      made.addEventListener("focusout", (event: FocusEvent) => { if (!made.contains(event.relatedTarget as Node)) scheduleHide(); });
      document.body.appendChild(made);
      bar = made;
    }
    const shown: HTMLElement = bar;
    current = svg;
    shown.hidden = false;
    syncBar(levels.get(keyOf(svg)) || ZOOM.min);
    const box = (svg.parentElement || svg).getBoundingClientRect();
    place(shown, window.scrollX + box.left, window.scrollY + box.top - shown.offsetHeight - 2);
  }

  function scheduleHide(): void {
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (bar && !bar.contains(document.activeElement)) bar.hidden = true;
    }, 400);
  }

  function showTip(target: Element, x: number, y: number): void {
    const words = (target as Element & { htTip?: unknown }).htTip;
    if (typeof words !== "string" || words === "") {
      if (tip) tip.hidden = true;
      return;
    }
    if (!tip) {
      const made: HTMLElement = HT.el("div", { className: "ht-charttip", role: "tooltip" });
      document.body.appendChild(made);
      tip = made;
    }
    const shown: HTMLElement = tip;
    shown.textContent = words;
    shown.hidden = false;
    place(shown, window.scrollX + x + 12, window.scrollY + y + 12);
  }

  let drag: { svg: SVGSVGElement; x: number; y: number; left: number; top: number } | null = null;

  function listen(): void {
    document.addEventListener("pointerover", (event) => {
      const svg = chartOf(event.target);
      if (svg) showBar(svg);
    });
    document.addEventListener("pointerout", (event) => {
      if (chartOf(event.target) && !chartOf(event.relatedTarget)) {
        scheduleHide();
        if (tip) tip.hidden = true;
      }
    });
    document.addEventListener("pointermove", (event) => {
      if (drag) {
        const holder = drag.svg.parentElement;
        if (holder) {
          holder.scrollLeft = drag.left - (event.clientX - drag.x);
          holder.scrollTop = drag.top - (event.clientY - drag.y);
        }
        return;
      }
      if (chartOf(event.target) && event.target instanceof Element) showTip(event.target, event.clientX, event.clientY);
    });
    document.addEventListener("pointerdown", (event) => {
      const svg = chartOf(event.target);
      if (!svg || event.button !== 0 || (levels.get(keyOf(svg)) || ZOOM.min) === ZOOM.min || !svg.parentElement) return;
      drag = { svg, x: event.clientX, y: event.clientY, left: svg.parentElement.scrollLeft, top: svg.parentElement.scrollTop };
    });
    for (const end of ["pointerup", "pointercancel"]) document.addEventListener(end, () => { drag = null; });
    document.addEventListener("wheel", (event) => {
      const svg = chartOf(event.target);
      if (!svg || (!event.ctrlKey && !event.metaKey)) return;
      event.preventDefault();
      showBar(svg);
      apply(svg, (levels.get(keyOf(svg)) || ZOOM.min) + (event.deltaY < 0 ? ZOOM.step : -ZOOM.step));
    }, { passive: false });
    // A chart reached with the keyboard shows the same bar.
    document.addEventListener("focusin", (event) => {
      const svg = chartOf(event.target) || (event.target instanceof Element ? event.target.querySelector<SVGSVGElement>(":scope > svg.sc-svg") : null);
      if (svg) showBar(svg);
    });
  }

  /** After a render: a chart keeps the zoom level it had in the previous read. Nothing changes a chart at 100%. */
  function restoreZoom(root: ParentNode | null): void {
    if (!root || !levels.size) return;
    for (const svg of root.querySelectorAll<SVGSVGElement>("svg.sc-svg")) {
      const level = levels.get(keyOf(svg));
      if (level && level > ZOOM.min && !sizes.has(svg)) apply(svg, level);
    }
  }

  if (typeof document !== "undefined") listen();
  HT.components.restoreZoom = restoreZoom;
})();
