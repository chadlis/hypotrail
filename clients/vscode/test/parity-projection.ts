// The projection of the parity fixtures (tests/fixtures/parity/reference-en/*.dom.json): each element of a subtree in document
// order, with its tag, classes, data-* names, the values of the five named data-* attributes and its own text nodes. It is the
// projection of the reference's capture-dom.js, evaluated in the page so that a component's DOM is compared element by element.
import * as fs from "node:fs";
import * as path from "node:path";

export type Projected = { tag: string; classes: string[]; data: string[]; values: Record<string, string>; text: string };

const FIXTURES = path.join(__dirname, "../../../..", "tests/fixtures/parity/reference-en");

export function fixture(screen: string): { current: Projected[]; review: Projected[] } {
  return JSON.parse(fs.readFileSync(path.join(FIXTURES, `${screen}.dom.json`), "utf8"));
}

// The tags drawn inside an SVG picture or chart; the first element of another tag ends the drawing in the flat list.
export const SVG_TAGS = new Set(["svg", "g", "defs", "pattern", "rect", "line", "circle", "path", "text", "tspan", "polyline", "polygon", "title"]);

// The elements from `start` to the end of its SVG drawing.
export function svgSlice(list: Projected[], start: number): Projected[] {
  let end = start + 1;
  while (end < list.length && SVG_TAGS.has(list[end].tag)) end += 1;
  return list.slice(start, end);
}

// The browser-side projection: `PROJECT(node)` returns the node and its descendants as the fixtures list them.
export const PROJECT = `((node) => {
  const values = ["data-anchor", "data-block", "data-chart", "data-question", "data-frame"];
  return [node, ...node.querySelectorAll("*")].map((element) => {
    const data = element.getAttributeNames().filter((name) => name.startsWith("data-")).sort();
    return {
      tag: element.localName,
      classes: Array.from(element.classList),
      data,
      values: Object.fromEntries(data.filter((name) => values.includes(name)).map((name) => [name, element.getAttribute(name)])),
      text: Array.from(element.childNodes).filter((child) => child.nodeType === Node.TEXT_NODE).map((child) => child.nodeValue).join(""),
    };
  });
})`;
