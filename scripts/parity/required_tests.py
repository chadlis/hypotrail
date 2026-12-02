"""Write the manifest of the protected parity tests, or check that a CI job's JUnit report passed its share of them.

    python3 -I scripts/parity/required_tests.py write [--out FILE]
    python3 -I scripts/parity/required_tests.py check --share "not branch_walk"|branch_walk --junit FILE [--manifest FILE]

`write` collects, with pytest, the node IDs of every test in the protected test files that Git tracks (the test files that
`review_guard.PROTECTED` covers) and writes them one per line. `check` reads the manifest's share of one CI job, the nodes whose file the
branch walk runs or the others, and requires each of them in the job's JUnit report as passed: a node that is missing, skipped,
xfailed, failed or in error fails the job. A test added later in a new file is not in the manifest, so it is not required; the
manifest is protected and does not grow. Exit 0 when the share passed, 1 when it did not, 2 when an input is refused.

`check` uses the standard library only.
"""

import argparse
import fnmatch
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

SHARES = ("not branch_walk", "branch_walk")
# The rule of tests/conftest.py (BRANCH_WALK_FILES) for the test files the job branch-walk runs; a test checks that both agree.
BRANCH_WALK_FILES = "test_parity_branch_*.py"
ROOT = Path(__file__).resolve().parents[2]


def share_of(node):
    return "branch_walk" if fnmatch.fnmatch(Path(node.split("::")[0]).name, BRANCH_WALK_FILES) else "not branch_walk"


def read_manifest(path):
    return [line for line in Path(path).read_text(encoding="utf-8").splitlines() if line]


def junit_key(node):
    """(classname, name) of a node ID as pytest's JUnit report writes them. A parametrize ID, after the first "[", may hold "::"."""
    path_part, bracket, params = node.partition("[")
    file, *rest = path_part.split("::")
    return ".".join([file[: -len(".py")].replace("/", "."), *rest[:-1]]), rest[-1] + bracket + params


def outcomes(report):
    """{(classname, name): [the outcome of each testcase of that key]}, each outcome PASSED, SKIPPED, XFAILED or FAILED."""
    found = {}
    for case in ElementTree.parse(report).getroot().iter("testcase"):
        outcome = "PASSED"
        for child in case:
            if child.tag in ("failure", "error"):
                outcome = "FAILED"
            elif child.tag == "skipped" and outcome == "PASSED":
                outcome = "XFAILED" if child.get("type") == "pytest.xfail" else "SKIPPED"
        found.setdefault((case.get("classname"), case.get("name")), []).append(outcome)
    return found


def check(args):
    try:
        nodes = [node for node in read_manifest(args.manifest) if share_of(node) == args.share]
        reported = outcomes(args.junit)
    except (OSError, ElementTree.ParseError) as error:
        print(f"REFUSED {error}")
        return 2
    bad = []
    for node in nodes:
        seen = reported.get(junit_key(node), [])
        if not seen:
            bad.append(f"REQUIRED_TEST_MISSING {node}")
        for outcome in sorted(set(seen) - {"PASSED"}):
            bad.append(f"REQUIRED_TEST_{outcome} {node}")
    for line in bad:
        print(line)
    if bad:
        return 1
    print(f"REQUIRED_TESTS_PASSED {len(nodes)}")
    return 0


def write(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from review_guard import is_protected

    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "tests"], capture_output=True, text=True, check=True).stdout
    files = sorted(name for name in tracked.split("\0") if Path(name).name.startswith("test_") and name.endswith(".py") and is_protected(name))
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *files],
        cwd=ROOT, capture_output=True, text=True,
    )
    nodes = [line for line in collected.stdout.splitlines() if "::" in line]
    if collected.returncode != 0 or not nodes:
        print(collected.stdout + collected.stderr)
        return 2
    (ROOT / args.out).write_text("".join(f"{node}\n" for node in nodes), encoding="utf-8")
    print(f"WROTE {len(nodes)} nodes from {len(files)} files to {args.out}")
    return 0


def build_parser():
    made = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = made.add_subparsers(dest="command", required=True)
    written = commands.add_parser("write", help="collect the node IDs of the protected test files into the manifest")
    written.add_argument("--out", default="tests/fixtures/parity/required-tests.txt", help="the manifest to write")
    checked = commands.add_parser("check", help="check a JUnit report against the manifest's share of one CI job")
    checked.add_argument("--share", required=True, choices=SHARES, help="the job's pytest -m expression")
    checked.add_argument("--junit", required=True, help="the job's JUnit XML report")
    checked.add_argument("--manifest", default="tests/fixtures/parity/required-tests.txt", help="the manifest of node IDs")
    return made


def main(argv=None):
    args = build_parser().parse_args(argv)
    return check(args) if args.command == "check" else write(args)


if __name__ == "__main__":
    sys.exit(main())
