import { randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import * as path from "node:path";
import contract from "../../contract.json";
import { protocolFactory } from "./protocol";

const EXTENSION_FOLDER = path.resolve(__dirname, "..", "..", "..");
const CSS = ["tokens.css", "core.css"];
const SCRIPTS = ["protocol.js", "format.js", "core.js"];

function mediaFile(folder: string, name: string): string {
  const source = readFileSync(path.join(EXTENSION_FOLDER, folder, name), "utf8");
  if (/<\/(?:script|style)/i.test(source)) throw new Error("A panel asset closes its inline element.");
  return `/* ${name} */\n${source}`;
}

export function renderHtml(nonce = randomBytes(18).toString("hex")): string {
  if (!/^[A-Za-z0-9]{16,}$/.test(nonce)) throw new Error("Invalid panel nonce.");
  const policy = contract.csp_directives.map((directive) => directive.replace("{nonce}", nonce)).join("; ");
  const style = CSS.map((name) => mediaFile("media/css", name)).join("\n");
  const scripts = SCRIPTS.map((name) => mediaFile("out/journey-media", name)).join("\n");
  return [
    "<!DOCTYPE html>",
    '<html lang="en">',
    "<head>",
    '<meta charset="utf-8">',
    `<meta http-equiv="Content-Security-Policy" content="${policy}">`,
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    "<title>Hypotrail study</title>",
    `<style nonce="${nonce}">\n${style}\n</style>`,
    "</head>",
    "<body>",
    '<div id="app"></div>',
    `<script nonce="${nonce}">\n"use strict";\nconst journeyPanelProtocol = (${protocolFactory.toString()})();\n${scripts}\nHypotrail.start();\n</script>`,
    "</body>",
    "</html>",
  ].join("\n");
}
