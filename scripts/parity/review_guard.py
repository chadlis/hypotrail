"""Check that a pull request leaves the protected parity review files as they are at its merge base.

    python3 -I scripts/parity/review_guard.py --base BASE [--head HEAD] [--labels-json JSON] [--repo DIR]

A protected file that exists at the merge base of BASE and HEAD may not be modified, renamed or deleted. A new file under a
protected path passes. `docs/parity/table.md` may only gain new rows whose owner words are "Pending", inside its table; none of its
existing lines may change. The label `review-layer` lets the change pass: the check then prints that the override applies and lists
what it found. Exit 0 when the change passes, 1 when it touches a protected file, 2 when an input is refused.

Standard library only: the workflow runs the merge base's copy of this file with the runner's Python.
"""

import argparse
import fnmatch
import json
import re
import subprocess
import sys

# The protected paths, in the order docs/parity/review-kit.md lists them. A path ending in "/**" covers every file below it; any
# other pattern covers a file or folder whose leading path segments match it, segment by segment.
PROTECTED = (
    "tests/fixtures/parity/**",
    "tests/test_parity_*.py",
    "tests/_parity_*.py",
    "clients/vscode/test/parity-*",
    "clients/vscode/test/cli/parity-*/**",
    "scripts/parity/live_chat_demo*",
    "docs/parity/table.md",
    "scripts/parity/review_guard.py",
    ".github/workflows/parity-review-guard.yml",
)
TABLE = "docs/parity/table.md"
OVERRIDE_LABEL = "review-layer"
PENDING = "Pending"


class Refused(Exception):
    pass


def is_protected(path):
    segments = path.split("/")
    for pattern in PROTECTED:
        parts = pattern.split("/")
        if parts[-1] == "**":
            parts = parts[:-1]
            if len(segments) <= len(parts):
                continue
        elif len(segments) < len(parts):
            continue
        if all(fnmatch.fnmatchcase(segment, part) for segment, part in zip(segments, parts)):
            return True
    return False


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def changes(repo, merge_base, head):
    """[(status letter, old path, new path)] of the diff from the merge base to the head, renames detected."""
    words = git(repo, "diff", "--name-status", "-z", "-M", "--no-ext-diff", merge_base, head).split("\0")
    found = []
    while words and words[0]:
        status = words.pop(0)
        if status[0] in "RC":
            old, new = words.pop(0), words.pop(0)
        else:
            old = new = words.pop(0)
        found.append((status[0], old, new))
    return found


def cells(line):
    """The cells of a Markdown table row, split on the pipes that are not escaped; None for a line that is not a row."""
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")) or len(stripped) < 2:
        return None
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped[1:-1])]


def table_problems(repo, merge_base, head):
    """Why the table's change is not only new Pending rows inside its table; [] when it is."""
    diff = git(repo, "diff", "-U0", "--no-color", "--no-ext-diff", merge_base, head, "--", TABLE)
    old_lines = git(repo, "show", f"{merge_base}:{TABLE}").splitlines()
    new_lines = git(repo, "show", f"{head}:{TABLE}").splitlines()
    rows = [row for row in map(cells, old_lines) if row]
    width = len(rows[0]) if rows else 0
    ids = {row[0] for row in rows}
    problems, added = [], []
    at = None
    for line in diff.splitlines():
        hunk = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if hunk:
            at = int(hunk[1])
        elif line.startswith("-") and not line.startswith("---"):
            problems.append(f"an existing line changes: {line[1:]!r}")
        elif line.startswith("\\"):
            problems.append("the end of the file changes")
        elif line.startswith("+") and not line.startswith("+++") and at is not None:
            added.append((at, line[1:]))
            at += 1
    for number, line in added:
        row = cells(line)
        if row is None or len(row) != width:
            problems.append(f"an added line is not a row of {width} cells: {line!r}")
            continue
        if row[-1] != PENDING:
            problems.append(f"the added row {row[0]} is not {PENDING}: {row[-1]!r}")
        if row[0] in ids:
            problems.append(f"the added row reuses the ID {row[0]}")
        ids.add(row[0])
        if number < 2 or cells(new_lines[number - 2]) is None:
            problems.append(f"the added row {row[0]} is outside the table")
    return problems


def findings(repo, merge_base, head):
    found = []
    for status, old, new in changes(repo, merge_base, head):
        if status == "A" or not is_protected(old):
            continue
        if status == "M" and old == TABLE:
            found += [f"PROTECTED_FILE_CHANGED {TABLE}: {problem}" for problem in table_problems(repo, merge_base, head)]
        elif status == "R":
            found.append(f"PROTECTED_FILE_CHANGED {old}: renamed to {new}")
        elif status == "D":
            found.append(f"PROTECTED_FILE_CHANGED {old}: deleted")
        elif status != "C":
            found.append(f"PROTECTED_FILE_CHANGED {old}: modified ({status})")
    return found


def build_parser():
    made = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    made.add_argument("--base", required=True, help="the base branch's commit; the check compares HEAD with its merge base")
    made.add_argument("--head", default="HEAD", help="the pull request's head commit (default HEAD)")
    made.add_argument("--labels-json", default="[]", help="the pull request's label names, as a JSON list")
    made.add_argument("--repo", default=".", help="the checkout (default the current folder)")
    return made


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        labels = json.loads(args.labels_json)
        if not isinstance(labels, list):
            raise Refused("--labels-json is not a JSON list")
        merge_base = git(args.repo, "merge-base", args.base, args.head).strip()
        found = findings(args.repo, merge_base, args.head)
    except (Refused, ValueError) as error:
        print(f"REFUSED {error}")
        return 2
    print(f"Merge base {merge_base}")
    for line in found:
        print(line)
    if found and OVERRIDE_LABEL in labels:
        print(f"OVERRIDE {OVERRIDE_LABEL}: this pull request carries the label {OVERRIDE_LABEL}, so the changes above pass. "
              "The freeze binds the implementer's product pull requests, not the ones that build the review layers.")
        return 0
    if found:
        return 1
    print("PROTECTED_FILES_UNCHANGED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
