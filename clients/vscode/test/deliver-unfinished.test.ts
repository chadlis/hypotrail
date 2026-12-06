import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import { DELIVER } from "../src/deliverable-tool";
import { FIRST, invoke, workspace } from "./tools-harness";

const STATUS = { ok: true, write_sequence: 7, attempts: [], assessments: [] };

// The CLI's answer when the notebook was written but its Write did not finish: the error names the written file and, when there was
// one, where the replaced file is kept.
function unfinished(out: string, kept?: string): Record<string, unknown> {
  return {
    ok: false,
    error: {
      code: "INFRASTRUCTURE_FAILURE", message: "The Write did not finish.", stage: "infrastructure",
      details: { type: "OSError", written: out, ...(kept ? { kept_edits: kept } : {}) },
    },
  };
}

for (const kept of [true, false]) {
  test(`a notebook written by a Write that did not finish is said to be written${kept ? ", with where the replaced file is kept" : ""}`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const out = `${study} deliverables/notebook.py`;
    const copy = `${study} deliverables/notebook.user-edits-1.py`;
    t.mock.method(childProcess, "execFile", (_program: string, args: string[], _options: unknown, callback: (error: unknown, stdout: string, stderr: string) => void) => {
      const status = args.slice(FIRST.length)[0] === "status";
      const error = status ? null : { code: 4, killed: false, signal: null };
      setImmediate(() => callback(error, JSON.stringify(status ? STATUS : unfinished(out, kept ? copy : undefined)), ""));
      return {};
    });
    const text = await invoke(DELIVER, { study, deliverable: "notebook", read_sequence: STATUS.write_sequence });
    assert.doesNotMatch(text, /refused/, text);
    assert.match(text, new RegExp(`^The Study notebook \\(Marimo\\) is written at ${out.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}, but the Write did not finish: it is not recorded as completed, so the Study does not list this file as delivered\\.`), text);
    assert.equal(text.includes(`The file it replaced is kept at ${copy}.`), kept, text);
  });
}

test("a Write that ended with a technical error and names no written file is not said to be refused", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const out = `${study} deliverables/notebook.py`;
  const error = { ok: false, error: { code: "INFRASTRUCTURE_FAILURE", message: "OSError", stage: "infrastructure", details: { type: "OSError" } } };
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], _options: unknown, callback: (error: unknown, stdout: string, stderr: string) => void) => {
    const status = args.slice(FIRST.length)[0] === "status";
    setImmediate(() => callback(status ? null : { code: 4, killed: false, signal: null }, JSON.stringify(status ? STATUS : error), ""));
    return {};
  });
  const text = await invoke(DELIVER, { study, deliverable: "notebook", read_sequence: STATUS.write_sequence });
  assert.doesNotMatch(text, /refused/, text);
  assert.ok(text.startsWith(`The Write of the Study notebook (Marimo) did not finish: whether the file at ${out} was replaced is not known. `
    + "A file it replaced, if any, is kept beside it as notebook.user-edits-N.py. Read the Study again before any other write."), text);
});

test("a refusal of the CLI is still said to be a refusal", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const error = { ok: false, error: { code: "STUDY_CHANGED", message: "changed", stage: "sequence", details: {} } };
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], _options: unknown, callback: (error: unknown, stdout: string, stderr: string) => void) => {
    const status = args.slice(FIRST.length)[0] === "status";
    setImmediate(() => callback(status ? null : { code: 6, killed: false, signal: null }, JSON.stringify(status ? STATUS : error), ""));
    return {};
  });
  const text = await invoke(DELIVER, { study, deliverable: "notebook", read_sequence: STATUS.write_sequence });
  assert.match(text, /^The CLI refused to write the Study notebook \(Marimo\), with exit code 6\./, text);
});
