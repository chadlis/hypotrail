"""Review a pull request in a fresh context with live models, along two axes, within a budget in USD.

    .claude/skills/drive/capture.sh CAPTURES fresh-review uv run python scripts/parity/fresh_review.py --live --budget-usd 20 --pr PR --head SHA --spec SPEC --out OUT

The review reads the pull request at the head it is given, through `gh api` only: its body, the diff of its base and that head, and the
head's tree. Two reviewers, each a fresh model with its own prompt and its own conversation, read it. The spec axis checks the change
against the spec (`--spec`) and the rows of `docs/parity/table.md`, with `docs/parity/README.md`; the standards axis checks it against
`AGENTS.md` and `docs/agents/domain.md`. Neither is given the other's answer. Each may read more files of the head tree with a read-only
tool. Their findings are for the owner's final review: the report is not an approval, and it signs no parity row.

The held-out wall: no reviewer is given a file that the D-459 guard names (D-459 on chadlis/hypotrail#75), by the read tool, the
listing or the diff. The guard's markers are those of `tests/test_hosted_tabular_final.py` (`FINAL_MARKERS`), read from there, and
`gh` is started with the environment the live chat demo gives its children: no provider key, and of the Track's inputs only the
development ones. The private inputs live outside the head tree, so the read tool, bounded to that tree, cannot reach them.

Each call that reaches a model is a paid call, under the conventions of `live_chat_demo.py`: the review refuses to start without
`--live`, reads the key from `HYPOTRAIL_ANTHROPIC_API_KEY` only, prices every model with the pinned price list
(`live_chat_demo_prices.json`) and refuses one it does not price (`MODEL_NOT_PRICED`). The budget is a hard cap: each axis may spend
half of it, and its reading stops at that half less the reserve of one call, priced before the first call at the axis model's whole
context window written to the prompt cache at the one-hour rate and its whole output cap. No request is retried, by Inspect or by the
provider's client: a request that fails ends the review.

Outputs, in `--out` (a new or empty folder outside the repository): `report.json`, its render `report.md`, and the Inspect log under
`inspect/`. Exit 0 when both axes ended, by an answer, the budget or the turn limit; 1 when a model call failed or an output holds the
key; 2 when an input is refused; 5 without a key.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tests"))
import live_chat_demo as demo  # noqa: E402
from test_hosted_tabular_final import FINAL_MARKERS  # noqa: E402

KEY_VARIABLE = demo.KEY_VARIABLE
REPOSITORY = "chadlis/hypotrail"
DIFF_MEDIA_TYPE = "application/vnd.github.diff"
RAW_MEDIA_TYPE = "application/vnd.github.raw+json"
DEFAULT_MODEL = "anthropic/claude-opus-5-5"
AXES = ("spec", "standards")
# The output cap of one reviewer call: its answer is one JSON object of findings.
MAX_TOKENS = 16_000
# The model generations of one axis, its reads included, before it is stopped.
AXIS_GENERATIONS = 40
# Bounds on what the review reads: the diff and the spec whole, a file of the head tree whole, and the text one read gives back.
DIFF_LIMIT = 1024 * 1024
SPEC_LIMIT = 1024 * 1024
FILE_LIMIT = 1024 * 1024
READ_LIMIT = 64 * 1024
LISTING_LIMIT = 500
SEVERITIES = ("blocker", "to_fix", "minor")
NOTICE = (
    "Findings of a fresh-context review, for the owner's final review. This report is not an approval, and it signs no parity row: "
    "only the owner's own words accept or refuse a parity difference (AGENTS.md)."
)
# The files each axis is given whole, read from the head tree.
RULES = {
    "spec": ("docs/parity/table.md", "docs/parity/README.md"),
    "standards": ("AGENTS.md", "docs/agents/domain.md"),
}

ANSWER = """Answer with one JSON object and nothing else:
{"summary": "<two sentences>", "findings": [{"severity": "blocker" | "to_fix" | "minor", "file": "<path in the head tree>",
"line": <line number in that file at the head>, "cites": "<the rule, spec section or parity table row it rests on, with its words quoted>",
"finding": "<what is wrong>", "evidence": "<the words of the diff or the file>"}]}

A finding is "blocker" when the change breaks a rule or does the opposite of what the source asks; "to_fix" when it breaks a rule
without that consequence; "minor" for wording or form. Each finding names one file and one line of the head tree; for a line the
diff removes, name the nearest line that stays. Read a file with `read_file` before you cite a line of it that the diff does not show.
A path behind the held-out wall is refused: do not ask for it again. You cannot approve the change and you sign no parity row: you list
findings for the owner, and an empty list says only that you found none."""

SYSTEMS = {
    "spec": (
        "You review a pull request of chadlis/hypotrail in a fresh context, along the spec axis: does the change do what the spec and "
        "the parity table say, no more and no less? You are given the pull request's body, its diff, the spec, the parity table and the "
        "parity reference's README. A difference that a row of the parity table declares is not a finding against the code; a "
        "difference from the reference that no row declares is one. Never accept, refuse or sign a row.\n\n" + ANSWER
    ),
    "standards": (
        "You review a pull request of chadlis/hypotrail in a fresh context, along the standards axis: does the change follow the "
        "repository's documented standards? You are given the pull request's body, its diff, AGENTS.md and docs/agents/domain.md. "
        "domain.md points to GLOSSARY.md and docs/adr/: read what the change touches. Cite each rule by its file and line, with its "
        "words quoted.\n\n" + ANSWER
    ),
}


class Refused(demo.Refused):
    """An input the review refuses before any model is built: exit 2, or the exit code given."""


def held_out(path: str) -> bool:
    """Whether `path` is behind the held-out wall: it holds one of the D-459 guard's markers."""
    return any(marker in path for marker in FINAL_MARKERS)


def parser():
    made = argparse.ArgumentParser(prog="fresh_review.py", description=__doc__.split("\n\n")[0])
    made.add_argument("--live", action="store_true", help="required: the review calls paid models")
    made.add_argument("--budget-usd", type=float, default=20.0, help="the most the review spends, in USD (default 20)")
    made.add_argument("--pr", type=int, required=True, help="the number of the pull request on chadlis/hypotrail")
    made.add_argument("--head", required=True, help="the 40-hex head the review reads; refused if the pull request's head differs")
    made.add_argument("--spec", required=True, help="the spec the spec axis checks the change against")
    made.add_argument("--out", required=True, help="a new or empty folder outside the repository for the outputs")
    made.add_argument("--price-list", default=str(demo.PRICES), help="the price list of the models (default: the live chat demo's)")
    for axis in AXES:
        made.add_argument(f"--{axis}-model", default=DEFAULT_MODEL, help=f"the {axis} axis's model (default {DEFAULT_MODEL})")
    return made


def gh_api(path: str, accept: str | None = None) -> bytes:
    """The bytes `gh api` gives for `path`: the one seam to GitHub, which the tests replace."""
    command = ["gh", "api", *(["-H", f"Accept: {accept}"] if accept else []), path]
    done = subprocess.run(command, capture_output=True, env=demo.child_environment(), cwd=ROOT)
    if done.returncode != 0:
        raise Refused("GITHUB_UNREADABLE", f"`gh api {path}` failed with exit {done.returncode}")
    return done.stdout


def live_models(ids: dict, api_key: str) -> dict:
    """{axis: Inspect model} for each axis, the key given explicitly: the one seam to the provider, which the tests replace."""
    return demo.live_models(ids, api_key)


def worst_call_usd(prices: dict) -> float:
    """The most one reviewer call can cost: its whole context window billed at the dearest input price, a one-hour cache write, and
    its whole output cap."""
    dearest = max(prices["input"], prices["input_cache_write"] * demo.CACHE_WRITE_1H)
    return (demo.CONTEXT_TOKENS * dearest + MAX_TOKENS * prices["output"]) / 1_000_000


def output_folder(out: Path) -> Path:
    out = Path(out).resolve()
    if out == ROOT or ROOT in out.parents:
        raise Refused("OUTPUT_IN_REPOSITORY", f"the output folder is inside the repository: {out}")
    return demo.output_folder(out)


def spec_text(path: Path) -> str:
    try:
        data = Path(path).read_bytes()
        if len(data) > SPEC_LIMIT:
            raise ValueError
        return data.decode("utf-8")
    except (OSError, ValueError):
        raise Refused("SPEC_NOT_READABLE", f"the spec {path} is not a UTF-8 file of at most {SPEC_LIMIT} bytes") from None


def checked(args) -> dict:
    """Every check that needs no key and no network, in order; then the key. Nothing is fetched, built or sent before all pass."""
    from hypotrail.agentic import prices
    from hypotrail.core import live
    from hypotrail.core.errors import HypotrailError

    if not args.live:
        raise Refused("LIVE_REQUIRED", "this review calls paid models: give --live to run it")
    if not re.fullmatch(r"[0-9a-f]{40}", args.head):
        raise Refused("HEAD_INVALID", f"--head is a full 40-hex commit, not {args.head!r}")
    ids = {axis: getattr(args, f"{axis}_model") for axis in AXES}
    try:
        price_list = prices.read_price_list(Path(args.price_list))
        for model in ids.values():
            live.require_model(model)
            prices.require_priced(price_list, model)
        budget = prices.require_cost_limit(args.budget_usd)
    except HypotrailError as error:
        raise Refused(error.code, error.message) from None
    priced = prices.models_of(price_list)
    limits = {axis: budget / len(AXES) - worst_call_usd(priced[ids[axis]]) for axis in AXES}
    if min(limits.values()) <= 0:
        raise Refused("BUDGET_TOO_SMALL", f"a budget of USD {budget} leaves an axis nothing once the reserve of one call is kept")
    spec = spec_text(Path(args.spec))
    out = output_folder(Path(args.out))
    try:
        key = live.read_api_key(os.environ)
    except HypotrailError as error:
        raise Refused(error.code, error.message, error.exit_code) from None
    return {"ids": ids, "price_list": price_list, "budget": budget, "limits": limits, "spec": spec, "out": out, "key": key}


# --- The pull request and its head tree ---------------------------------------------------------------------------------------------


def numbered(text: str, first: int = 1) -> str:
    return "\n".join(f"{number}\t{line}" for number, line in enumerate(text.splitlines(), start=first))


class HeadTree:
    """The files of the head tree, by path, each read from its blob. A held-out path is never fetched."""

    def __init__(self, entries: list, fetch):
        self.blobs = {entry["path"]: entry for entry in entries if entry.get("type") == "blob"}
        self.fetch = fetch

    def text(self, path: str) -> str:
        """The UTF-8 text of `path`, or the code of a refusal as a `Refused`."""
        if held_out(path):
            raise Refused("HELD_OUT", f"{path} is behind the held-out wall")
        entry = self.blobs.get(path)
        if entry is None:
            raise Refused("NOT_IN_HEAD_TREE", f"{path} is not a file of the head tree")
        if entry.get("size", 0) > FILE_LIMIT:
            raise Refused("FILE_TOO_LARGE", f"{path} holds more than {FILE_LIMIT} bytes")
        try:
            return self.fetch(f"repos/{REPOSITORY}/git/blobs/{entry['sha']}", RAW_MEDIA_TYPE).decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("NOT_TEXT", f"{path} is not UTF-8 text") from None

    def listing(self, directory: str) -> list:
        prefix = directory.strip("/") + "/" if directory.strip("/") else ""
        return sorted(path for path in self.blobs if path.startswith(prefix) and not held_out(path))


def without_held_out(diff: str) -> tuple:
    """The diff without the section of any file behind the held-out wall, and the paths withheld."""
    sections = re.split(r"(?m)^(?=diff --git )", diff)
    kept, withheld = [], []
    for section in sections:
        header = re.match(r"diff --git a/(\S+) b/(\S+)", section)
        if header and (held_out(header.group(1)) or held_out(header.group(2))):
            withheld.append(header.group(2))
            kept.append(f"diff --git (withheld: {header.group(2)} is behind the held-out wall)\n")
        else:
            kept.append(section)
    return "".join(kept), withheld


def pull_request(number: int, head: str, fetch) -> dict:
    """The pull request at `head`: its body, its base, the diff of its base and head without held-out files, and the head tree."""
    try:
        found = json.loads(fetch(f"repos/{REPOSITORY}/pulls/{number}"))
        if found["head"]["sha"] != head:
            raise Refused("HEAD_MOVED", f"the head of #{number} is {found['head']['sha']}, not {head}")
        base = found["base"]["sha"]
        diff = fetch(f"repos/{REPOSITORY}/compare/{base}...{head}", DIFF_MEDIA_TYPE)
        tree = json.loads(fetch(f"repos/{REPOSITORY}/git/trees/{head}?recursive=1"))
    except (ValueError, KeyError, TypeError):
        raise Refused("GITHUB_UNREADABLE", f"GitHub's answer for #{number} is not the expected JSON") from None
    if len(diff) > DIFF_LIMIT:
        raise Refused("DIFF_TOO_LARGE", f"the diff of #{number} holds more than {DIFF_LIMIT} bytes")
    if tree.get("truncated"):
        raise Refused("TREE_TRUNCATED", f"GitHub gave a truncated tree for {head}")
    text, withheld = without_held_out(diff.decode("utf-8", errors="replace"))
    files = HeadTree(tree["tree"], fetch)
    rules = {}
    for axis, paths in RULES.items():
        for path in paths:
            try:
                rules[path] = files.text(path)
            except Refused as refused:
                raise Refused("RULES_NOT_READABLE", f"{path} at {head}: {refused.message}") from None
    return {"number": number, "head": head, "base": base, "body": found.get("body") or "", "diff": text, "withheld": withheld, "tree": files, "rules": rules}


def axis_prompt(axis: str, given: dict, spec: str) -> str:
    parts = [
        f"## Pull request #{given['number']}, head {given['head']}, base {given['base']}",
        "## Its body\n\n" + given["body"],
        "## Its diff\n\n" + given["diff"],
    ]
    if axis == "spec":
        parts.append("## The spec\n\n" + spec)
    for path in RULES[axis]:
        parts.append(f"## {path} at the head, with its line numbers\n\n" + numbered(given["rules"][path]))
    return "\n\n".join(parts)


# --- The reviewers --------------------------------------------------------------------------------------------------------------------

READ_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "The file's path in the head tree, from the repository root."},
        "start_line": {"type": "integer", "description": "The first line to give back (default 1)."},
        "end_line": {"type": "integer", "description": "The last line to give back (default: the end of the file)."},
    },
    "required": ["path"],
}
LIST_SCHEMA = {
    "type": "object",
    "properties": {"directory": {"type": "string", "description": "A directory of the head tree; empty for the root."}},
    "required": ["directory"],
}


def reviewer_tools(tree: HeadTree, reads: list):
    """The read-only tools of one axis, each read noted in `reads`."""
    from inspect_ai.tool import ToolDef, ToolParams

    async def read_file(path: str, start_line: int = 1, end_line: int | None = None):
        entry = {"path": path, "refused": None}
        reads.append(entry)
        try:
            lines = tree.text(path).splitlines()
        except Refused as refused:
            entry["refused"] = refused.code
            return f"{refused.code}: {refused.message}"
        first = max(1, start_line)
        last = len(lines) if end_line is None else min(len(lines), end_line)
        shown = numbered("\n".join(lines[first - 1 : last]), first)
        if len(shown.encode("utf-8")) > READ_LIMIT:
            shown = shown.encode("utf-8")[:READ_LIMIT].decode("utf-8", errors="ignore").rsplit("\n", 1)[0]
            shown += f"\n(cut at {READ_LIMIT} bytes: ask for the lines after the last one shown)"
        return shown

    async def list_files(directory: str):
        found = tree.listing(directory)
        more = f"\n(and {len(found) - LISTING_LIMIT} more)" if len(found) > LISTING_LIMIT else ""
        return "\n".join(found[:LISTING_LIMIT]) + more

    return [
        ToolDef(read_file, name="read_file", description="Read a file of the pull request's head tree, its lines numbered.",
                parameters=ToolParams.model_validate(READ_SCHEMA)),
        ToolDef(list_files, name="list_files", description="List the files of the head tree under a directory.",
                parameters=ToolParams.model_validate(LIST_SCHEMA)),
    ]


def checked_findings(found) -> tuple:
    """The findings of an answer that have the report's shape, and those that do not, kept apart."""
    if not isinstance(found, dict) or not isinstance(found.get("findings"), list):
        return [], []
    good, malformed = [], []
    for each in found["findings"]:
        shaped = (
            isinstance(each, dict) and each.get("severity") in SEVERITIES and isinstance(each.get("file"), str) and each["file"]
            and isinstance(each.get("line"), int) and not isinstance(each.get("line"), bool) and each["line"] >= 1
            and isinstance(each.get("cites"), str) and each["cites"].strip() and isinstance(each.get("finding"), str)
        )
        (good if shaped else malformed).append(each)
    return good, malformed


def review_solver(*, given: dict, spec: str, limits: dict):
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser, GenerateConfig, get_model
    from inspect_ai.solver import solver
    from inspect_ai.util import LimitExceededError, cost_limit, store, turn_limit

    @solver
    def fresh_review():
        async def solve(state, generate):
            for axis in AXES:
                model, reads = get_model(role=axis), []
                messages = [ChatMessageSystem(content=SYSTEMS[axis]), ChatMessageUser(content=axis_prompt(axis, given, spec))]
                result = {"reads": reads}
                store().set(f"review:{axis}", result)
                try:
                    with cost_limit(limits[axis]), turn_limit(AXIS_GENERATIONS):
                        _, output = await model.generate_loop(messages, tools=reviewer_tools(given["tree"], reads), config=GenerateConfig(max_tokens=MAX_TOKENS))
                    result.update(stopped={"kind": "answered"}, answer=demo.first_object(output.completion), text=output.completion)
                except LimitExceededError as error:
                    result.update(stopped=demo.stopped_by(error), answer=None, text=None)
                store().set(f"review:{axis}", result)
            return state

        return solve

    return fresh_review()


# --- The report -----------------------------------------------------------------------------------------------------------------------


def axis_report(stored: dict | None) -> dict:
    stored = stored or {}
    answer = stored.get("answer")
    findings, malformed = checked_findings(answer)
    made = {
        "stopped": stored.get("stopped"),
        "summary": answer.get("summary", "") if isinstance(answer, dict) else "",
        "findings": findings,
        "malformed": malformed,
        "reads": stored.get("reads", []),
    }
    if stored.get("text") is not None and not isinstance(answer, dict):
        made["unreadable"] = stored["text"]
    return made


def report_markdown(report: dict) -> str:
    lines = [f"# Fresh-context review of #{report['pr']}", "", f"Head `{report['head']}`, base `{report['base']}`.", "", report["notice"], ""]
    if report.get("withheld_from_diff"):
        lines += ["Withheld from the diff (held-out wall): " + ", ".join(f"`{path}`" for path in report["withheld_from_diff"]), ""]
    for axis, found in report["axes"].items():
        stopped = (found.get("stopped") or {}).get("kind", "not reached")
        lines += [f"## {axis.capitalize()} axis", "", f"Stopped: {stopped}.", "", str(found.get("summary", "")), ""]
        for severity in SEVERITIES:
            rows = [each for each in found["findings"] if each["severity"] == severity]
            lines += [f"### {severity.replace('_', ' ').capitalize()} ({len(rows)})", ""]
            for each in rows:
                lines.append(f"- `{each['file']}:{each['line']}`: {each['finding']} Cites: {each['cites']}. Evidence: {each.get('evidence', '')}")
            lines.append("")
        if found.get("malformed"):
            lines += ["### Answers without the report's shape", "", "```json", json.dumps(found["malformed"], ensure_ascii=False, indent=1), "```", ""]
        if "unreadable" in found:
            lines += ["The answer was not one JSON object of findings; its text is in report.json.", ""]
    return "\n".join(lines)


def run(args, given: dict, say) -> int:
    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.log import read_eval_log
    from inspect_ai.model import ModelCost

    from hypotrail.agentic import live
    from hypotrail.core.errors import HypotrailError

    pull = pull_request(args.pr, args.head, gh_api)
    out = given["out"]
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    models = live_models(given["ids"], given["key"])
    costs = {name: ModelCost(**each) for name, each in given["price_list"]["content"]["models"].items()}
    logs = eval(
        Task(dataset=[Sample(input="the fresh-context review", id=f"pr-{args.pr}")], solver=review_solver(given=pull, spec=given["spec"], limits=given["limits"]), name="fresh-review"),
        model=models[AXES[0]], model_roles=models, model_cost_config=costs, cost_limit=given["budget"],
        retry_on_error=0, fail_on_error=True, max_retries=demo.TRANSPORT_RETRIES, max_samples=1, display="none",
        log_dir=str(out / "inspect"),
    )
    log = read_eval_log(logs[0].location)
    sample = (log.samples or [None])[0]
    store = sample.store if sample is not None else {}
    spend = {axis: (sample.role_usage[axis].total_cost or 0.0) if sample is not None and axis in sample.role_usage else 0.0 for axis in AXES}
    spend["total"] = sum(spend.values())
    failed = sample is None or sample.error is not None
    report = {
        "pr": args.pr,
        "head": args.head,
        "base": pull["base"],
        "notice": NOTICE,
        "models": given["ids"],
        "budget_usd": given["budget"],
        "axis_limit_usd": given["limits"],
        "spend_usd": spend,
        "stopped": {"kind": "error", "detail": sample.error.message if sample is not None and sample.error else "no sample"} if failed else {"kind": "ended"},
        "withheld_from_diff": pull["withheld"],
        "axes": {axis: axis_report(store.get(f"review:{axis}")) for axis in AXES},
        "price_list": {key: given["price_list"][key] for key in ("sha256", "url", "read_on")},
        "inspect_log": str(Path(logs[0].location).resolve().relative_to(out)),
    }
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report_markdown(report), encoding="utf-8")
    try:
        leaked = live.scan_for_secret(out, given["key"])
    except HypotrailError as error:
        say({"ok": False, "error": {"code": error.code, "message": error.message}})
        return 1
    if leaked:
        say({"ok": False, "error": {"code": "KEY_IN_OUTPUT", "message": f"the key is in {leaked}: do not keep or share the output"}})
        return 1
    say({"ok": not failed, "stopped": report["stopped"], "spend_usd": spend, "out": str(out)})
    return 1 if failed else 0


def main(argv=None, out=None) -> int:
    def say(message: dict) -> None:
        text = json.dumps(message, ensure_ascii=False)
        if out is None:
            print(text)
        else:
            out.append(text)

    args = parser().parse_args(argv)
    try:
        given = checked(args)
        return run(args, given, say)
    except demo.Refused as refused:
        say({"ok": False, "error": {"code": refused.code, "message": refused.message}})
        return refused.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
