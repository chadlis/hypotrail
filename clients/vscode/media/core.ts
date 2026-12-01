type JourneyAttribute = string | number | boolean | EventListener | Record<string, string | number> | null | undefined;
type JourneyAttributes = Record<string, JourneyAttribute>;
type JourneyChild = Node | string | number | false | null | undefined | JourneyChild[];

declare function acquireVsCodeApi(): { postMessage(message: unknown): void };

(() => {
  const PALETTE = ["accent", "baseline", "muted", "fg", "warn", "error", "done", "experiment", "border", "bg", "surface", "link", "none"];
  const SVG_NS = ["http:", "", "www.w3.org", "2000", "svg"].join("/");

  function setAttrs(node: HTMLElement | SVGElement, attrs: JourneyAttributes, isSvg: boolean): void {
    for (const [key, value] of Object.entries(attrs)) {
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
    for (const child of children) {
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) append(node, child);
      else node.appendChild(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
    }
    return node;
  }

  function el<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: JourneyAttributes = {}, children: JourneyChild[] = []): HTMLElementTagNameMap[K] {
    const node = document.createElement(tag);
    setAttrs(node, attrs, false);
    return append(node, children);
  }

  function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: JourneyAttributes = {}, children: JourneyChild[] = []): SVGElementTagNameMap[K] {
    const node = document.createElementNS(SVG_NS, tag) as SVGElementTagNameMap[K];
    setAttrs(node, attrs, true);
    return append(node, children);
  }

  function start(): void {
    const api = acquireVsCodeApi();
    const root = document.getElementById("app");
    if (!root) return;
    window.addEventListener("message", ({ data }: MessageEvent<unknown>) => {
      const message = Hypotrail.protocol.validateOutgoing(data);
      if (message?.type === "load_error") {
        root.replaceChildren(el("p", { role: "status", text: message.message as string }));
      } else if (message?.type === "snapshot") {
        root.replaceChildren();
      }
    });
    const ready = Hypotrail.protocol.validateIncoming(Hypotrail.protocol.envelope("ready"));
    if (ready) api.postMessage(ready);
  }

  Object.assign(Hypotrail, { el, svg, PALETTE, start });
})();
