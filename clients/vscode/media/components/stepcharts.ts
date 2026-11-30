// The drawings of a step card, ported from the companion's media/components/stepcharts.js at 4ef4925.
//
//   Hypotrail.components.stepPicture(ctx, picture)        block 1: the step in one picture
//
// Block 1 is illustrative or structural only: a picture draws no number of the study except the development and sealed row
// counts of `partition_strip` and `sealed_once`, read from the step card's `picture.data`. A kind the panel does not know
// gives no drawing; the caption stays.
//
// SVG colours are classes (`sc-f-<role>` fill, `sc-s-<role>` stroke) mapped to the theme's tokens in media/css/stepcard.css, which
// lands with the step card view (T29): until then a drawing has its marks but not their colours;
// sizes are attributes; study text is a text node.
type StepchartsAttributes = Record<string, string | number | boolean | null | undefined>;
type StepchartsChild = Node | string | number | null | undefined | false | StepchartsChild[];
type StepchartsContext = { format: { number(value: unknown, format?: string): string } };
type StepchartsPicture = { kind?: string; data?: Record<string, unknown> | null } | null | undefined;
type StepchartsNamespace = {
  svg(tag: string, attrs?: StepchartsAttributes, children?: StepchartsChild[]): SVGElement;
  copy: { stepcard: { pictures: Record<string, string & ((n: string) => string)> } };
  components?: Record<string, unknown>;
};

(() => {
  const HT = Hypotrail as unknown as StepchartsNamespace;
  const S = (tag: string, attrs: StepchartsAttributes, kids: StepchartsChild[] = []) => HT.svg(tag, attrs, kids);
  const C = () => HT.copy.stepcard;
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

  // --- SVG helpers --------------------------------------------------------------------------

  type TextOptions = { fs?: number; a?: string; c?: string; w?: number; st?: string; op?: number; tr?: string };
  type ShapeOptions = { s?: string; rx?: number; op?: number; sw?: number; da?: string; mark?: string };

  const r2 = (v: number) => Math.round(v * 100) / 100;
  function T(x: number, y: number, s: string, o: TextOptions = {}): SVGElement {
    return S("text", { x: r2(x), y: r2(y), "font-size": o.fs || 11, "text-anchor": o.a || "start", className: `sc-f-${o.c || "muted"}`,
      "font-weight": o.w || null, "font-style": o.st || null, opacity: o.op || null, transform: o.tr || null }, [String(s)]);
  }
  function Ln(x1: number, y1: number, x2: number, y2: number, c = "muted", w = 1, da: string | null = null): SVGElement {
    return S("line", { x1: r2(x1), y1: r2(y1), x2: r2(x2), y2: r2(y2), className: `sc-s-${c}`, "stroke-width": w, "stroke-dasharray": da });
  }
  function Rc(x: number, y: number, w: number, h: number, c: string, o: ShapeOptions = {}): SVGElement {
    return S("rect", { x: r2(x), y: r2(y), width: r2(Math.max(0, w)), height: r2(Math.max(0, h)),
      className: `sc-f-${c}${o.s ? ` sc-s-${o.s}` : ""}`, rx: o.rx || null, opacity: o.op || null,
      "stroke-width": o.sw || null, "stroke-dasharray": o.da || null, "data-mark": o.mark || null });
  }
  function Ci(cx: number, cy: number, r: number, c: string, o: ShapeOptions = {}): SVGElement {
    return S("circle", { cx: r2(cx), cy: r2(cy), r, className: `sc-f-${c}${o.s ? ` sc-s-${o.s}` : ""}`, opacity: o.op || null,
      "stroke-width": o.sw || null, "data-mark": o.mark || null });
  }
  function P(d: string, c: string, o: { fill?: string; w?: number; da?: string } = {}): SVGElement {
    return S("path", { d, className: `sc-f-${o.fill || "none"} sc-s-${c}`, "stroke-width": o.w || 1.5, "stroke-dasharray": o.da || null });
  }
  function box(w: number, h: number, label: string | undefined, kids: StepchartsChild[], attrs: StepchartsAttributes = {}): SVGElement {
    // One unit per CSS pixel (as values-table): the 11 px text is never scaled up by a wide card.
    return S("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, role: "img", "aria-label": label, className: "sc-svg", ...attrs }, kids);
  }

  // --- block 1: the step in one picture (illustrative or structural only) ----------------------

  function rowsPic(kids: StepchartsChild[], label?: string): SVGElement {
    return box(130, 90, label, kids, { "aria-hidden": "true", role: null, className: "sc-svg sc-pic" });
  }

  const PICTURES: Record<string, (ctx: StepchartsContext, d: Record<string, unknown> | null | undefined) => SVGElement[]> = {
    row_card: () => {
      const p = C().pictures;
      return [Rc(4, 4, 122, 82, "none", { s: "faint", rx: 4 }), T(10, 17, p.oneRow, { fs: 9, c: "now" }),
        T(10, 32, "…  …  …  …", { fs: 9, c: "ink" }), T(10, 46, "…  …", { fs: 9, c: "ink" }), T(10, 60, "…  …  …", { fs: 9, c: "ink" }),
        Rc(8, 66, 114, 15, "nowtint", { rx: 2 }), T(10, 77, p.target, { fs: 8, c: "now" }), T(110, 77, "…", { fs: 9, c: "now" })];
    },
    moment_timeline: () => {
      const p = C().pictures;
      return [Ln(8, 50, 124, 50, "faint", 1.5), ...[14, 46, 78, 112].map((x, i) => Ci(x, 50, i === 3 ? 4 : 3, i === 3 ? "warn" : "ink")),
        Ln(62, 24, 62, 72, "now", 2, "3 2"), T(62, 18, p.moment, { fs: 9, a: "middle", c: "now" }),
        T(14, 66, p.knownBefore, { fs: 8, a: "start", c: "faint" }), T(124, 66, p.measured, { fs: 8, a: "end", c: "warn" }),
        T(4, 88, p.scenario, { fs: 7.5, c: "faint", st: "italic" })];
    },
    variables_board: () => {
      const p = C().pictures;
      const cols: [string, number, string, string | undefined][] = [["✓", 3, "ok", undefined], ["✕", 1, "warn", "2 2"], ["—", 2, "faint", undefined]];
      const out: SVGElement[] = [];
      cols.forEach(([s, n, c, da], i) => {
        const x = 6 + i * 42;
        out.push(T(x, 14, s, { fs: 10, c }));
        for (let k = 0; k < n; k++) out.push(Rc(x, 20 + k * 11, 36, 8, "none", { s: c, rx: 2, da }));
      });
      out.push(T(6, 86, p.board, { fs: 7.5, c: "faint" }));
      return out;
    },
    partition_strip: (ctx, d) => {
      const p = C().pictures;
      const dev = d && ok(d.development) ? d.development : null;
      const sealed = d && ok(d.sealed) ? d.sealed : null;
      const n = (v: number | null) => (v === null ? "…" : ctx.format.number(v, "int"));
      return [Rc(4, 34, 92, 22, "none", { s: "faint", rx: 3 }), T(50, 49, p.development(n(dev)), { fs: 8.5, a: "middle", c: "ink" }),
        Rc(100, 34, 26, 22, "seal", { rx: 3 }), T(113, 49, n(sealed), { fs: 9, a: "middle", c: "board" }),
        T(113, 26, p.sealed, { fs: 8.5, a: "middle", c: "seal" }), T(65, 74, p.countsOnly, { fs: 8, a: "middle", c: "faint" })];
    },
    error_gap: () => {
      const p = C().pictures;
      return [Ln(10, 78, 124, 78, "faint"), Ln(10, 78, 10, 8, "faint"), Ci(66, 22, 4, "ink"), T(74, 25, p.observed, { fs: 9, c: "ink" }),
        Ci(66, 60, 4, "none", { s: "now", sw: 1.8 }), T(74, 63, p.predicted, { fs: 9, c: "now" }),
        Ln(60, 24, 60, 58, "warn", 1.6), Ln(56, 24, 64, 24, "warn", 1.2), Ln(56, 58, 64, 58, "warn", 1.2),
        T(54, 44, p.error, { fs: 9, a: "end", c: "warn" }), T(14, 88, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    criterion_bar: () => {
      const p = C().pictures;
      return [T(6, 14, p.referenceError, { fs: 8.5, c: "faint" }), Rc(6, 18, 112, 14, "none", { s: "faint", rx: 2 }),
        T(6, 50, p.aimedError, { fs: 8.5, c: "now" }), Rc(6, 54, 100, 14, "nowtint", { s: "now", rx: 2 }),
        Ln(106, 14, 106, 74, "ok", 1.5, "3 2"), T(104, 84, p.lower, { fs: 8, a: "middle", c: "ok" }), T(6, 84, "✎", { fs: 9, c: "faint" })];
    },
    quality_checks: () => {
      const p = C().pictures;
      return [Rc(8, 8, 22, 16, "none", { s: "faint" }), T(19, 20, "?", { fs: 11, a: "middle", c: "warn" }), T(38, 20, p.emptyCell, { fs: 8.5, c: "ink" }),
        ...[10, 6, 2].map((h, i) => Rc(8 + i * 8, 48 - h * 1.6, 6, h * 1.6, "faint")), T(38, 46, p.rareCategory, { fs: 8.5, c: "ink" }),
        P("M8,72 C14,56 18,56 22,66 S28,72 32,72", "faint"), T(38, 70, p.longTail, { fs: 8.5, c: "ink" }),
        T(38, 86, p.outOfRange, { fs: 8.5, c: "ink" }), Ln(8, 82, 30, 82, "faint"), Ci(34, 82, 2, "warn")];
    },
    log_before_after: () => {
      const p = C().pictures;
      return [...[20, 26, 16, 9, 6, 4, 3, 2].map((h, i) => Rc(4 + i * 6, 66 - h * 2, 5, h * 2, "faint")),
        T(26, 80, p.before, { fs: 8.5, a: "middle", c: "faint" }), T(64, 46, p.toLog, { fs: 9, a: "middle", c: "now" }),
        ...[4, 9, 15, 19, 15, 9, 4, 2].map((h, i) => Rc(80 + i * 6, 66 - h * 2, 5, h * 2, "now", { op: 0.85 })),
        T(104, 80, p.after, { fs: 8.5, a: "middle", c: "now" }), T(4, 10, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    trend_reading: () => {
      const p = C().pictures;
      return [Ln(10, 80, 125, 80, "faint"), Ln(10, 80, 10, 6, "faint"),
        ...[[20, 18], [30, 26], [38, 24], [50, 38], [60, 44], [72, 52], [84, 58], [96, 62], [108, 64], [118, 66]].map(([x, y]) => Ci(x, y, 2.6, "ink")),
        P("M18,20 C50,40 80,58 120,66", "now", { w: 2 }), T(70, 22, p.trend, { fs: 9, c: "now" }), T(14, 90, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    mean_vs_line: () => {
      const p = C().pictures;
      return [Ln(10, 80, 125, 80, "faint"), Ln(10, 80, 10, 6, "faint"),
        ...[[18, 70], [28, 62], [36, 66], [48, 52], [58, 50], [68, 44], [80, 36], [92, 34], [104, 24], [116, 18]].map(([x, y]) => Ci(x, y, 2.6, "ink")),
        Ln(12, 46, 124, 46, "faint", 2, "4 3"), T(124, 58, p.mean, { fs: 8.5, a: "end", c: "faint" }),
        Ln(14, 72, 122, 16, "now", 2), T(14, 14, p.line, { fs: 9, c: "now" }), T(14, 90, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    line_misses_curve: () => {
      const p = C().pictures;
      return [Ln(10, 80, 125, 80, "faint"),
        ...[[18, 22], [30, 40], [42, 54], [54, 62], [66, 66], [78, 64], [90, 58], [102, 48], [114, 34]].map(([x, y]) => Ci(x, y, 2.6, "ink")),
        Ln(14, 40, 120, 50, "faint", 2, "4 3"), P("M16,22 Q66,96 116,32", "now", { w: 2 }),
        T(18, 12, p.line, { fs: 9, c: "faint" }), T(80, 12, p.curve, { fs: 9, c: "now" }), T(14, 90, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    one_se_rule: () => {
      const p = C().pictures;
      const dots: [string, number, number][] = [[p.simple, 56, 26], [p.middle, 50, 42], [p.flexible, 22, 58]];
      return [Rc(20, 14, 44, 50, "nowtint"), Ln(20, 14, 20, 64, "now", 1), Ln(64, 14, 64, 64, "now", 1, "3 2"),
        T(42, 10, p.bestPlusSe, { fs: 7.5, a: "middle", c: "now" }),
        ...dots.flatMap(([n, x, y]) => [Ci(x, y, 3.2, "ink"), T(72, y + 3, n, { fs: 8.5, c: "faint" })]),
        T(6, 80, p.simplestInBand, { fs: 8, c: "now" }), T(6, 89, p.madeUp, { fs: 7.5, c: "faint", st: "italic" })];
    },
    sealed_once: (ctx, d) => {
      const p = C().pictures;
      const n = (v: unknown) => (ok(v) ? ctx.format.number(v, "int") : "…");
      return [Rc(4, 30, 86, 22, "none", { s: "faint", rx: 3 }), T(47, 45, p.usedToChoose(n(d && d.development)), { fs: 8, a: "middle", c: "faint" }),
        Rc(94, 30, 32, 22, "seal", { rx: 3 }), T(110, 45, n(d && d.sealed), { fs: 9, a: "middle", c: "board" }),
        Ln(110, 58, 110, 70, "now", 2), T(110, 82, p.readOnce, { fs: 8.5, a: "middle", c: "now" }), T(110, 22, p.sealed, { fs: 8, a: "middle", c: "seal" })];
    },
    dev_vs_final: () => {
      const p = C().pictures;
      return [T(6, 16, p.devFrame, { fs: 9, c: "ink" }), T(6, 28, p.optimistic, { fs: 8, c: "faint" }),
        T(6, 54, p.finalTest, { fs: 9, c: "seal" }), T(6, 66, p.independent, { fs: 8, c: "faint" }), Ln(6, 38, 124, 38, "line", 1),
        T(6, 86, p.twoFrames, { fs: 8, c: "faint" })];
    },
  };

  /** Block 1's drawing, or null for a kind the panel does not draw (the caption stays). */
  function stepPicture(ctx: StepchartsContext, picture: StepchartsPicture): SVGElement | null {
    const fn = picture && picture.kind !== undefined && Object.hasOwn(PICTURES, picture.kind) ? PICTURES[picture.kind] : null;
    if (!fn || !picture) return null;
    return rowsPic(fn(ctx, picture.data));
  }

  HT.components = HT.components || {};
  Object.assign(HT.components, { stepPicture, STEP_PICTURE_KINDS: Object.keys(PICTURES) });
})();
