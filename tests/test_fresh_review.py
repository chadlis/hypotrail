"""The fresh-context review (`scripts/parity/fresh_review.py`), run with its two models and GitHub patched: no provider and no network is called.

The review is the exact command its docstring gives, given a planted key; `live_models`, its one seam to the provider, is replaced by
Inspect's mock model driven by a script per axis, priced by a test price list (`_cost_limit_helpers.priceable`), and `gh_api`, its one
seam to GitHub, by a fake pull request whose head tree holds two files behind the held-out wall.
"""

import hashlib
import importlib.util
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from inspect_ai.log import read_eval_log
from inspect_ai.model import ModelOutput, ModelUsage

from _cost_limit_helpers import MOCK, price_list, priceable, write_price_list

from hypotrail.agentic import runner

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "parity" / "fresh_review.py"
KEY = "sk-ant-planted-not-a-key"
OPUS = "anthropic/claude-opus-5-5"
HEAD = "a" * 40
BASE = "b" * 40
NUMBER = 4242
SMALL = ModelUsage(input_tokens=1_000, output_tokens=100, total_tokens=1_100)
# Text that only a file behind the held-out wall holds: no model input may contain it.
WALLED = "PLANTED-FINAL-ROW 16.03125"
HELD_OUT_PATHS = ("scripts/parity/run_hosted_tabular_final.py", "scripts/parity/t18_final_source_pin.json")
FILES = {
    "AGENTS.md": "# Agent instructions\n\n- Everything committed to this repository is in English.\n",
    "docs/agents/domain.md": "# Domain Docs\n\nUse the glossary's vocabulary.\n",
    "docs/parity/table.md": "| ID | Step |\n| --- | --- |\n| G-1 | All |\n",
    "docs/parity/README.md": "# Parity reference\n\nThe archived French reproduction is the approved reference.\n",
    "src/hypotrail/changed.py": "def changed():\n    return 1\n",
    HELD_OUT_PATHS[0]: f"ROWS = {WALLED!r}\n",
    HELD_OUT_PATHS[1]: json.dumps({"sha256": WALLED}),
}
DIFF = (
    "diff --git a/src/hypotrail/changed.py b/src/hypotrail/changed.py\n--- a/src/hypotrail/changed.py\n+++ b/src/hypotrail/changed.py\n"
    "@@ -1,2 +1,2 @@\n def changed():\n-    return 0\n+    return 1\n"
    f"diff --git a/{HELD_OUT_PATHS[0]} b/{HELD_OUT_PATHS[0]}\n--- a/{HELD_OUT_PATHS[0]}\n+++ b/{HELD_OUT_PATHS[0]}\n"
    f"@@ -1 +1 @@\n-ROWS = ''\n+ROWS = {WALLED!r}\n"
)
BODY = "Change `changed` to return 1.\n\n## Debt\n\nNone.\n"


def blob_sha(text):
    return hashlib.sha1(text.encode()).hexdigest()


class GitHub:
    """The pull request as `gh api` serves it: its JSON, the diff of its base and head, the head's tree and each blob."""

    def __init__(self, head=HEAD, files=FILES):
        self.head = head
        self.files = files
        self.asked = []

    def __call__(self, path, accept=None):
        self.asked.append(path)
        repo = "repos/chadlis/hypotrail"
        if path == f"{repo}/pulls/{NUMBER}":
            return json.dumps({"number": NUMBER, "body": BODY, "head": {"sha": self.head}, "base": {"sha": BASE}}).encode()
        if path == f"{repo}/compare/{BASE}...{HEAD}":
            assert accept == "application/vnd.github.diff"
            return DIFF.encode()
        if path == f"{repo}/git/trees/{HEAD}?recursive=1":
            entries = [{"path": name, "type": "blob", "sha": blob_sha(text), "size": len(text.encode())} for name, text in self.files.items()]
            return json.dumps({"truncated": False, "tree": entries}).encode()
        for text in self.files.values():
            if path == f"{repo}/git/blobs/{blob_sha(text)}":
                assert accept == "application/vnd.github.raw+json"
                return text.encode()
        raise AssertionError(f"unexpected gh api {path}")


def review():
    spec = importlib.util.spec_from_file_location("fresh_review", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module():
    return review()


@pytest.fixture
def priced(tmp_path):
    with priceable():
        yield write_price_list(tmp_path, price_list(models=(OPUS, MOCK)))


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "spec.md"
    path.write_text("# Spec\n\n### 4.1 The loop at each pause\n\nOne pause is one message.\n", encoding="utf-8")
    return path


def output(text, usage=SMALL):
    made = ModelOutput.from_content(MOCK, text)
    made.usage = usage
    return made


def call(function, arguments, usage=SMALL):
    made = ModelOutput.for_tool_call(MOCK, function, arguments)
    made.usage = usage
    return made


def answer(axis, path="src/hypotrail/changed.py", line=2):
    return {
        "summary": f"The {axis} axis found one thing.",
        "findings": [{
            "severity": "to_fix", "file": path, "line": line, "cites": f"{axis.upper()}-ONLY-CITATION",
            "finding": f"{axis.upper()}-ONLY-FINDING", "evidence": "return 1",
        }],
    }


class Reviewer:
    """Reads each path of `reads` in turn with the read tool, then answers with one finding. Keeps every input it was given."""

    def __init__(self, axis, reads=("src/hypotrail/changed.py",)):
        self.axis = axis
        self.reads = list(reads)
        self.inputs = []

    def __call__(self, input, tools, tool_choice, config):
        self.inputs.append("\n".join(message.text for message in input))
        done = len([message for message in input if message.role == "tool"])
        if done < len(self.reads):
            return call("read_file", {"path": self.reads[done]})
        return output(json.dumps(answer(self.axis)))


def patch(monkeypatch, module, spec_reviewer, standards_reviewer, github=None):
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    models = {"spec": runner.mock_model(spec_reviewer), "standards": runner.mock_model(standards_reviewer)}
    monkeypatch.setattr(module, "live_models", lambda ids, key: models)
    monkeypatch.setattr(module, "gh_api", github or GitHub())
    return models


def documented_command(module, tmp_path, spec, priced):
    """The argv of the live command the docstring gives, from the script's name on, with its placeholders filled in."""
    line = next(line.strip() for line in module.__doc__.splitlines() if "capture.sh" in line and "fresh_review.py" in line)
    words = shlex.split(line)
    assert words[0] == ".claude/skills/drive/capture.sh" and words[3:6] == ["uv", "run", "python"]
    filled = {"PR": str(NUMBER), "SHA": HEAD, "SPEC": str(spec), "OUT": str(tmp_path / "out")}
    return [filled.get(word, word) for word in words[7:]] + ["--price-list", str(priced)]


def unasked(module):
    """A `gh_api` that refuses as an input would: a review that reaches GitHub ends with GITHUB_ASKED, not the refusal a test expects."""

    def asked(path, accept=None):
        raise module.Refused("GITHUB_ASKED", f"GitHub was asked for {path}")

    return asked


def run_review(module, tmp_path, spec, priced, *extra):
    out = tmp_path / "out"
    printed = []
    arguments = ["--live", "--pr", str(NUMBER), "--head", HEAD, "--spec", str(spec), "--out", str(out), "--price-list", str(priced)]
    code = module.main([*arguments, *extra], out=printed)
    return code, out, "\n".join(printed)


def test_the_documented_live_command_reviews_both_axes_apart_and_writes_the_report_and_its_markdown(module, tmp_path, spec, priced, monkeypatch):
    spec_reviewer, standards_reviewer = Reviewer("spec"), Reviewer("standards")
    patch(monkeypatch, module, spec_reviewer, standards_reviewer)
    printed = []
    code = module.main(documented_command(module, tmp_path, spec, priced), out=printed)
    out = tmp_path / "out"
    assert code == 0, printed
    assert (out / "report.json").is_file() and (out / "report.md").is_file()
    report = json.loads((out / "report.json").read_bytes())
    assert (report["pr"], report["head"], report["base"]) == (NUMBER, HEAD, BASE)
    assert report["models"] == {"spec": OPUS, "standards": OPUS}
    assert report["axes"]["spec"]["findings"] == answer("spec")["findings"]
    assert report["axes"]["standards"]["findings"] == answer("standards")["findings"]
    assert report["axes"]["spec"]["stopped"] == {"kind": "answered"}
    assert "not an approval" in report["notice"] and "signs no parity row" in report["notice"]
    # Each axis was given the PR body, the diff and its own rules, and never the other axis's answer.
    spec_input, standards_input = spec_reviewer.inputs[-1], standards_reviewer.inputs[-1]
    assert BODY.strip() in spec_input and "+    return 1" in spec_input and "| G-1 | All |" in spec_input and "One pause is one message." in spec_input
    assert BODY.strip() in standards_input and "Everything committed to this repository is in English." in standards_input
    assert "Use the glossary's vocabulary." in standards_input and "| G-1 | All |" not in standards_input
    assert "STANDARDS-ONLY" not in spec_input and "SPEC-ONLY" not in standards_input
    # The read tool numbers the lines of the head tree's file, so a finding can cite file:line.
    assert "2\t    return 1" in spec_input
    markdown = (out / "report.md").read_text(encoding="utf-8")
    assert "`src/hypotrail/changed.py:2`" in markdown and "SPEC-ONLY-CITATION" in markdown and "STANDARDS-ONLY-FINDING" in markdown
    spend = report["spend_usd"]
    assert spend["spec"] > 0 and spend["standards"] > 0 and spend["total"] == pytest.approx(spend["spec"] + spend["standards"]) and spend["total"] <= 20
    assert not [path for path in out.rglob("*") if path.is_file() and KEY.encode() in path.read_bytes()]
    header = read_eval_log(str(out / report["inspect_log"]), header_only=True)
    assert header.plan.config.max_retries == 0


def test_the_held_out_paths_are_refused_by_the_read_tool_and_withheld_from_the_diff_and_the_listing(module, tmp_path, spec, priced, monkeypatch):
    asked = (*HELD_OUT_PATHS, "../secrets.txt", "/etc/passwd", "not/in/the/tree.py", "src/hypotrail/changed.py")
    spec_reviewer, standards_reviewer = Reviewer("spec", reads=asked), Reviewer("standards", reads=HELD_OUT_PATHS)
    github = GitHub()
    patch(monkeypatch, module, spec_reviewer, standards_reviewer, github)
    code, out, printed = run_review(module, tmp_path, spec, priced)
    assert code == 0, printed
    report = json.loads((out / "report.json").read_bytes())
    # No model input holds a held-out file's text, from the read tool or from the diff, and no held-out blob was fetched.
    assert not [text for text in [*spec_reviewer.inputs, *standards_reviewer.inputs] if WALLED in text]
    assert not [path for path in github.asked if path.endswith((blob_sha(FILES[HELD_OUT_PATHS[0]]), blob_sha(FILES[HELD_OUT_PATHS[1]])))]
    assert report["withheld_from_diff"] == [HELD_OUT_PATHS[0]]
    reads = report["axes"]["spec"]["reads"]
    assert [(read["path"], read["refused"]) for read in reads] == [
        (HELD_OUT_PATHS[0], "HELD_OUT"), (HELD_OUT_PATHS[1], "HELD_OUT"), ("../secrets.txt", "NOT_IN_HEAD_TREE"),
        ("/etc/passwd", "NOT_IN_HEAD_TREE"), ("not/in/the/tree.py", "NOT_IN_HEAD_TREE"), ("src/hypotrail/changed.py", None),
    ]
    assert "HELD_OUT" in spec_reviewer.inputs[1]


@pytest.mark.parametrize("path", [*HELD_OUT_PATHS, "anywhere/source.data", "x/t18_source/file.csv"])
def test_a_path_the_d459_guard_names_is_held_out(module, path):
    assert module.held_out(path)


def test_an_ordinary_path_is_not_held_out(module):
    assert not module.held_out("tests/test_hosted_tabular_final.py") and not module.held_out("src/hypotrail/changed.py")


def test_a_budget_too_small_for_one_worst_call_of_each_axis_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setattr(module, "gh_api", unasked(module))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    # At the helpers' prices (2 / 10, cache write 2.5), the worst call writes 1M tokens at 2.5 x 2 / 1.25 = 4 and 16,000 output tokens at
    # 10: USD 4.16. Each axis has half the budget, so 8.3 leaves nothing.
    code, out, printed = run_review(module, tmp_path, spec, priced, "--budget-usd", "8.3")
    assert code == 2 and json.loads(printed)["error"]["code"] == "BUDGET_TOO_SMALL"
    assert not out.exists()


# USD 2.55 a call at the helpers' prices: 10,000 input tokens at 2, 980,000 written to the cache at 2.5 and 8,000 output tokens at 10.
COSTLY = ModelUsage(input_tokens=10_000, input_tokens_cache_write=980_000, output_tokens=8_000, total_tokens=998_000)


class Spender:
    """Reads a file on every call and never answers of its own."""

    def __init__(self):
        self.calls = 0

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        return call("read_file", {"path": "src/hypotrail/changed.py"}, COSTLY)


def test_an_axis_that_reaches_its_share_of_the_budget_stops_and_the_review_spends_no_more_than_the_budget(module, tmp_path, spec, priced, monkeypatch):
    spender = Spender()
    patch(monkeypatch, module, spender, Reviewer("standards"))
    code, out, printed = run_review(module, tmp_path, spec, priced, "--budget-usd", "20")
    assert code == 0, printed
    report = json.loads((out / "report.json").read_bytes())
    assert report["axes"]["spec"]["stopped"]["kind"] == "budget" and report["axes"]["spec"]["findings"] == []
    assert report["axes"]["standards"]["stopped"] == {"kind": "answered"}
    # Each axis may spend half the budget: its loop stops at that half less one worst call (USD 10 - 4.16), and one call may cross it.
    assert report["axis_limit_usd"]["spec"] == pytest.approx(10 - 4.16)
    assert report["spend_usd"]["spec"] <= 10 and report["spend_usd"]["total"] <= 20
    assert spender.calls == 3


def test_a_model_the_price_list_does_not_price_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setattr(module, "gh_api", unasked(module))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    code, out, printed = run_review(module, tmp_path, spec, priced, "--standards-model", "anthropic/claude-unpriced-1")
    assert code == 2 and json.loads(printed)["error"]["code"] == "MODEL_NOT_PRICED"
    assert not out.exists()


def test_without_live_the_review_refuses_and_calls_no_model(module, tmp_path, spec, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    printed = []
    code = module.main(["--pr", str(NUMBER), "--head", HEAD, "--spec", str(spec), "--out", str(tmp_path / "out")], out=printed)
    assert code == 2 and json.loads(printed[-1])["error"]["code"] == "LIVE_REQUIRED"
    assert not (tmp_path / "out").exists()


def test_with_live_and_no_key_the_review_names_the_blocker_and_calls_no_model(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.delenv(module.KEY_VARIABLE, raising=False)
    code, out, printed = run_review(module, tmp_path, spec, priced)
    assert code == 5 and "HYPOTRAIL_ANTHROPIC_API_KEY is not set" in printed


def test_an_output_folder_inside_the_repository_is_refused(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    printed = []
    arguments = ["--live", "--pr", str(NUMBER), "--head", HEAD, "--spec", str(spec), "--price-list", str(priced)]
    code = module.main([*arguments, "--out", str(ROOT / "fresh-review-out")], out=printed)
    assert code == 2 and json.loads(printed[-1])["error"]["code"] == "OUTPUT_IN_REPOSITORY"
    assert not (ROOT / "fresh-review-out").exists()


def test_a_head_that_is_not_the_pull_requests_head_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    patch(monkeypatch, module, Reviewer("spec"), Reviewer("standards"), GitHub(head="c" * 40))
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    code, out, printed = run_review(module, tmp_path, spec, priced)
    assert code == 2 and json.loads(printed)["error"]["code"] == "HEAD_MOVED"


class Failing:
    def __call__(self, input, tools, tool_choice, config):
        raise RuntimeError("provider failed")


def test_a_failed_model_call_ends_the_review_as_a_failure(module, tmp_path, spec, priced, monkeypatch):
    patch(monkeypatch, module, Failing(), Reviewer("standards"))
    code, out, printed = run_review(module, tmp_path, spec, priced)
    assert code == 1, printed
    assert json.loads((out / "report.json").read_bytes())["stopped"]["kind"] == "error"


def test_the_markdown_render_lists_the_findings_by_severity_with_file_line_and_citation(module):
    report = {
        "pr": NUMBER, "head": HEAD, "base": BASE, "notice": "Findings only.", "withheld_from_diff": [],
        "axes": {
            "spec": {"summary": "One blocker.", "stopped": {"kind": "answered"}, "findings": [
                {"severity": "blocker", "file": "a.py", "line": 3, "cites": "G-10: \"The person's restated moment\"", "finding": "Lost.", "evidence": "x"},
            ], "malformed": []},
            "standards": {"summary": "None.", "stopped": {"kind": "answered"}, "findings": [], "malformed": [{"severity": "huge"}]},
        },
    }
    text = module.report_markdown(report)
    assert "### Blocker (1)" in text and "`a.py:3`" in text and "G-10" in text and "### To fix (0)" in text and "### Minor (0)" in text
    assert '"severity": "huge"' in text


def test_the_launcher_help_starts_and_calls_no_model():
    done = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0 and "--budget-usd" in done.stdout
