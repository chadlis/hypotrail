"""Check that a pull request leaves the protected parity review files as they are at its merge base.

    python3 -I scripts/parity/review_guard.py --base BASE [--head HEAD] [--labels-json JSON] [--repo DIR]

A protected file that exists at the merge base of BASE and HEAD may not be modified, renamed or deleted. A new file under a
protected path passes, unless it is a symbolic link or a gitlink. `docs/parity/table.md` may only gain new rows whose owner words are "Pending",
in the block of rows under its separator line, each with an ID in the table's format that no other row has and no backslash, "&", "<"
or ">" in any cell; none of its existing lines, compared byte for byte, may change. The label `review-layer` lets the change pass: the check then prints that the override applies and lists
what it found. Exit 0 when the change passes, 1 when it touches a protected file, 2 when an input is refused.

Standard library only: the workflow runs the merge base's copy of this file with the runner's Python.
"""

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import tomllib
import unicodedata

# The protected paths, in the order docs/parity/review-kit.md lists them. A path ending in "/**" covers every file below it; any
# other pattern covers a file or folder whose leading path segments match it, segment by segment.
PROTECTED = (
    "tests/fixtures/parity/**",
    "tests/test_parity_*.py",
    "tests/_parity_*.py",
    "clients/vscode/test/parity-*",
    "clients/vscode/test/cli/parity-*/**",
    "scripts/parity/live_chat_demo*",
    "scripts/parity/**",
    "docs/parity/**",
    "docs/parity/table.md",
    "tests/conftest.py",
    ".github/workflows/tests.yml",
    "tests/test_hosted_tabular_final.py",
    "scripts/parity/review_guard.py",
    ".github/workflows/parity-review-guard.yml",
    "**/conftest.py",
    "pytest.toml",
    ".pytest.toml",
    "pytest.ini",
    ".pytest.ini",
    "tox.ini",
    "setup.cfg",
    "uv.toml",
    ".python-version",
)
# The files through which pytest's configuration or plugins change what a run reports: any change to them fails, an addition
# included. They are conftest.py and every configuration file the pinned pytest reads by name (`CONFIG_LOADERS_BY_NAME` in
# `_pytest/config/findpaths.py`, which a test compares) except pyproject.toml, whose pytest tables are compared instead. uv.toml
# and .python-version are uv's own: through them uv installs another pytest, another plugin or another Python.
NO_CHANGE = ("**/conftest.py", "pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg", "uv.toml", ".python-version")
PYPROJECT = "pyproject.toml"
# The tables of pyproject.toml compared parsed: pytest's, its plugin entry points, and uv's, whose sources and overrides can swap
# pytest or a plugin without a change to the dependencies.
PYPROJECT_TABLES = (("tool", "pytest"), ("project", "entry-points", "pytest11"), ("tool", "uv"))
TABLE = "docs/parity/table.md"
OVERRIDE_LABEL = "review-layer"
PENDING = "Pending"
SYMLINK = "120000"
GITLINK = "160000"
# The format of every ID the table holds (G-1 to G-18), with no leading zero, so that one ID has one spelling.
ROW_ID = re.compile(r"G-[1-9][0-9]*")
# Characters through which a cell can render differently from its bytes: an escape, an entity or HTML.
RENDERED = re.compile(r"[\\&<>\[\]`!]")


class Refused(Exception):
    pass


def matches(segments, parts):
    """Whether a path's segments match a pattern's parts: "**" stands for any number of segments, one at least when it ends the
    pattern; a pattern that does not end in "**" also covers every path below the file or folder it matches."""
    if not parts:
        return True
    if parts[0] == "**":
        return bool(segments) if len(parts) == 1 else any(matches(segments[at:], parts[1:]) for at in range(len(segments)))
    return bool(segments) and fnmatch.fnmatchcase(segments[0], parts[0]) and matches(segments[1:], parts[1:])


def is_protected(path, patterns=PROTECTED):
    return any(matches(path.split("/"), pattern.split("/")) for pattern in patterns)


def git(repo, *args):
    return git_bytes(repo, *args).decode("utf-8")


def git_bytes(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(args)}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def changes(repo, merge_base, head):
    """[(status letter, old mode, new mode, old path, new path)] of the diff from the merge base to the head, renames detected."""
    words = git(repo, "diff", "--raw", "-z", "-M", "--no-ext-diff", "--no-abbrev", merge_base, head).split("\0")
    found = []
    while words and words[0]:
        old_mode, new_mode, _, _, status = words.pop(0).lstrip(":").split(" ")
        if status[0] in "RC":
            old, new = words.pop(0), words.pop(0)
        else:
            old = new = words.pop(0)
        found.append((status[0], old_mode, new_mode, old, new))
    return found


def cells(line):
    """The cells of a Markdown table row, split on the pipes that are not escaped; None for a line that is not a row."""
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")) or len(stripped) < 2:
        return None
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped[1:-1])]


def is_separator(row):
    return row is not None and all(re.fullmatch(r":?-{3,}:?", cell) for cell in row)


def added_lines(old_lines, new_lines):
    """The indexes in `new_lines` of the lines the head adds, or None when an existing line changed or went.

    The base's lines are matched in order, each to the head's earliest line equal to it: when the base is a subsequence of the head
    this finds it, and the lines left over are the same whichever equal lines are matched."""
    added, at = [], 0
    for index, line in enumerate(new_lines):
        if at < len(old_lines) and line == old_lines[at]:
            at += 1
        else:
            added.append(index)
    return added if at == len(old_lines) else None


def table_problems(repo, merge_base, head):
    """Why the table's change is not only new Pending rows in its block of rows; [] when it is. The blobs are compared as bytes split
    on b"\\n" alone, so a changed line ending is a changed line."""
    old_lines = git_bytes(repo, "show", f"{merge_base}:{TABLE}").split(b"\n")
    raw_lines = git_bytes(repo, "show", f"{head}:{TABLE}").split(b"\n")
    added = added_lines(old_lines, raw_lines)
    if added is None:
        return ["an existing line changes or is removed"]
    try:
        new_lines = [line.decode("utf-8") for line in raw_lines]
    except UnicodeDecodeError:
        return ["the table is not UTF-8"]
    rows = [cells(line) for line in new_lines]
    header = next((i for i in range(len(rows) - 1) if rows[i] is not None and is_separator(rows[i + 1]) and i not in added), None)
    if header is None:
        return ["the table has no header and separator line"]
    end = header + 2
    while end < len(rows) and rows[end] is not None:
        end += 1
    width = len(rows[header])
    ids = {rows[i][0] for i in range(header + 2, end) if i not in added}
    problems = []
    for index in added:
        row, line = rows[index], new_lines[index]
        if row is None or len(row) != width:
            problems.append(f"an added line is not a row of {width} cells: {line!r}")
            continue
        if not header + 2 <= index < end:
            problems.append(f"the added row {row[0]!r} is not in the block of rows under the separator line")
        if row[-1] != PENDING:
            problems.append(f"the added row {row[0]!r} is not {PENDING}: {row[-1]!r}")
        if RENDERED.search(line) or any(unicodedata.category(char) in ("Cc", "Cf") for char in line):
            problems.append(f"the added row {row[0]!r} holds a character outside plain text (\\ & < > [ ] ` ! or a control or format character)")
        if not ROW_ID.fullmatch(row[0]):
            problems.append(f"the added row's ID {row[0]!r} is not in the format {ROW_ID.pattern}")
        if row[0] in ids:
            problems.append(f"the added row's ID {row[0]!r} is the ID of another row")
        ids.add(row[0])
    return problems


def frozen_tables(repo, rev):
    """{the dotted name of each table of PYPROJECT_TABLES: its value} in pyproject.toml at `rev`, None for a missing table."""
    try:
        text = git(repo, "show", f"{rev}:{PYPROJECT}")
    except Refused:
        text = ""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return {"the file": f"unreadable: {error}"}
    found = {}
    for keys in PYPROJECT_TABLES:
        value = data
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        found[".".join(keys)] = value
    return found


def findings(repo, merge_base, head):
    found = []
    for status, old_mode, new_mode, old, new in changes(repo, merge_base, head):
        for path in sorted({old, new}):
            if is_protected(path, NO_CHANGE):
                found.append(f"PROTECTED_FILE_CHANGED {path}: a pytest or uv configuration file, where any change fails ({status})")
        if PYPROJECT in (old, new):
            before, after = frozen_tables(repo, merge_base), frozen_tables(repo, head)
            for name in sorted(set(before) | set(after)):
                if before.get(name) != after.get(name):
                    found.append(f"PROTECTED_FILE_CHANGED {PYPROJECT}: the table {name} changes")
        if new_mode in (SYMLINK, GITLINK) and status != "D" and is_protected(new):
            kind = "a symbolic link" if new_mode == SYMLINK else "a gitlink"
            found.append(f"PROTECTED_FILE_CHANGED {new}: {kind} under a protected path")
        if status == "A" or not is_protected(old):
            continue
        if status == "M" and old == TABLE and old_mode == new_mode:
            found += [f"PROTECTED_FILE_CHANGED {TABLE}: {problem}" for problem in table_problems(repo, merge_base, head)]
        elif status == "R":
            found.append(f"PROTECTED_FILE_CHANGED {old}: renamed to {new}")
        elif status == "D":
            found.append(f"PROTECTED_FILE_CHANGED {old}: deleted")
        elif status != "C":
            found.append(f"PROTECTED_FILE_CHANGED {old}: modified ({status}, mode {old_mode} to {new_mode})")
    return found


def table_ids(repo):
    """Print each ID that more than one row of HEAD's table holds; exit 1 when there is one, as rows Pending in two merged pull
    requests can each pass the guard and still clash."""
    try:
        lines = git(repo, "show", f"HEAD:{TABLE}").split("\n")
    except Refused as error:
        print(f"REFUSED {error}")
        return 2
    rows = [cells(line) for line in lines]
    ids = [row[0] for at, row in enumerate(rows) if row and not is_separator(row) and not (at + 1 < len(rows) and is_separator(rows[at + 1]))]
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    for name in duplicates:
        print(f"DUPLICATE_ROW_ID {name}")
    if duplicates:
        return 1
    print(f"ROW_IDS_UNIQUE {len(ids)}")
    return 0


def build_parser():
    made = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    made.add_argument("--base", help="the base branch's commit; the check compares HEAD with its merge base")
    made.add_argument("--table-ids", action="store_true", help="instead, check that no ID appears twice in HEAD's table")
    made.add_argument("--head", default="HEAD", help="the pull request's head commit (default HEAD)")
    made.add_argument("--labels-json", default="[]", help="the pull request's label names, as a JSON list")
    made.add_argument("--repo", default=".", help="the checkout (default the current folder)")
    return made


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.table_ids:
        return table_ids(args.repo)
    if args.base is None:
        parser.error("--base is required")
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
