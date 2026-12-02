import { randomBytes } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import * as path from "node:path";
import contract from "../../contract.json";
import { pageModelFactory } from "./models/page";
import { protocolFactory } from "./protocol";

const EXTENSION_FOLDER = path.resolve(__dirname, "..", "..", "..");
const MEDIA_OUT = "out/journey-media";

// The files of one folder with one extension, a to z; none when the folder is absent.
function listed(folder: string, extension: string): string[] {
  try {
    return readdirSync(path.join(EXTENSION_FOLDER, folder)).filter((name) => name.endsWith(extension)).sort();
  } catch {
    return [];
  }
}

// The companion's fixed order (lib/html.js): tokens.css and core.css, then the other style sheets; protocol, format, core,
// the components, the copy (core first), terms, then the views.
function cssFiles(): string[] {
  return ["tokens.css", "core.css", ...listed("media/css", ".css").filter((name) => name !== "tokens.css" && name !== "core.css")];
}

function scriptFiles(): string[] {
  const inside = (folder: string) => listed(`${MEDIA_OUT}/${folder}`, ".js").map((name) => `${folder}/${name}`);
  const terms = listed(MEDIA_OUT, ".js").includes("terms.js") ? ["terms.js"] : [];
  return ["protocol.js", "format.js", "core.js", ...inside("components"), "copy/core.js",
    ...inside("copy").filter((name) => name !== "copy/core.js"), ...terms, ...inside("views")];
}

function mediaFile(folder: string, name: string): string {
  const source = readFileSync(path.join(EXTENSION_FOLDER, folder, name), "utf8");
  if (/<\/(?:script|style)/i.test(source)) throw new Error("A panel asset closes its inline element.");
  return `/* ${name} */\n${source}`;
}

export function renderHtml(nonce = randomBytes(18).toString("hex")): string {
  if (!/^[A-Za-z0-9]{16,}$/.test(nonce)) throw new Error("Invalid panel nonce.");
  const policy = contract.csp_directives.map((directive) => directive.replace("{nonce}", nonce)).join("; ");
  const style = cssFiles().map((name) => mediaFile("media/css", name)).join("\n");
  const scripts = scriptFiles().map((name) => mediaFile(MEDIA_OUT, name)).join("\n");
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
    `<script nonce="${nonce}">\n"use strict";\nconst journeyPanelProtocol = (${protocolFactory.toString()})();\nconst journeyPageModel = (${pageModelFactory.toString()})();\n${scripts}\nHypotrail.start();\n</script>`,
    "</body>",
    "</html>",
  ].join("\n");
}
