"""Run one reviewed component inside the offline hosted replay container."""

import copy
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path


TRUSTED = Path("/trusted")
CANDIDATE = Path("/candidate")
INPUTS = Path("/inputs")
SCREENS = {1: ("01-discover_data", "current"), 7: ("07-structural_eda", "review")}
LIMIT = 32 * 1024 * 1024


class Mismatch(ValueError):
    """A trusted comparison reported a fixed mismatch verdict."""


def check(condition):
    if not condition:
        raise ValueError


def bounded(path):
    check(path.is_file() and not path.is_symlink())
    with path.open("rb") as source:
        data = source.read(LIMIT + 1)
    check(0 < len(data) <= LIMIT)
    return data


def run(args, *, output=subprocess.DEVNULL):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                          cwd="/tmp", timeout=55, check=False)


def replay(project, expected_vector, compare, screens=SCREENS):
    expected, actual = {}, {}
    for screen, (name, mode) in screens.items():
        french = project("french", screen)
        check(isinstance(french, list) and french and all(isinstance(el, dict) for el in french))
        scenario = f"{name}/{mode}"
        expected[scenario] = expected_vector(screen)
        actual[scenario] = project("english", screen)
    compare(expected, actual, False)
    changed = copy.deepcopy(actual)
    next(iter(changed.values()))[0]["text"] += "x"
    compare(expected, changed, True)


def projector(sha, scratch, *, driver_root=CANDIDATE, screens=SCREENS):
    pins = json.loads(bounded(INPUTS / "reference_pins.json"))
    refs = {"french": INPUTS / "french_reference", "english": INPUTS / "english_twin"}
    for language, path in refs.items():
        check(hashlib.sha256(bounded(path)).hexdigest() == pins[f"{language}_sha256"])

    def project(language, screen):
        output = scratch / f"{language}-{screen}.json"
        result = run(["node", driver_root / "scripts/parity/project_reference.cjs",
                      "--reference", refs[language], "--sha256", pins[f"{language}_sha256"],
                      "--screen", str(screen), "--output", output])
        check(result.returncode == 0)
        return json.loads(bounded(output))

    def expected_vector(screen):
        name, mode = screens[screen]
        path = TRUSTED / "tests/fixtures/parity/reference-en" / f"{name}.dom.json"
        return json.loads(bounded(path))[mode]

    def compare(expected, actual, negative):
        args = [sys.executable, "-I", TRUSTED / "scripts/parity/check_evidence.py",
                "--french-reference", refs["french"], "--english-reference", refs["english"]]
        for key, value in (("manifest", dict(pins, candidate_sha=sha, scenario_ids=list(expected))),
                           ("expected", {"scenarios": expected}),
                           ("candidate", {"candidate_sha": sha, "scenarios": actual})):
            path = scratch / f"{key}.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            args.extend([f"--{key}", path])
        result = run(args, output=subprocess.PIPE)
        if not negative and (result.returncode, result.stdout) == (1, b"DOM_MISMATCH\n"):
            raise Mismatch("DOM_MISMATCH")
        check((result.returncode, result.stdout) ==
              ((1, b"DOM_MISMATCH\n") if negative else (0, f"PARITY_MATCH {len(screens)}\n".encode())))

    replay(project, expected_vector, compare, screens)


def cli_discover(sha, scratch):
    projector(sha, scratch, driver_root=TRUSTED, screens={1: SCREENS[1]})
    result = run(
        [sys.executable, "-I", TRUSTED / "scripts/parity/verify_hosted_journey.py",
         "--reference", TRUSTED / "tests/fixtures/parity/reference-en/01-discover_data.json",
         "--candidate", INPUTS / "candidate_pause", "--probe-mismatch"],
        output=subprocess.PIPE,
    )
    if (result.returncode, result.stdout) == (1, b"JOURNEY_MISMATCH\n"):
        raise Mismatch("JOURNEY_MISMATCH")
    check(result.returncode == 0 and result.stdout == b"JOURNEY_MATCH\nJOURNEY_MISMATCH_DETECTED\n")


def assignment():
    # Isolated Python imports only the reviewed candidate package closure.
    code = """
import json
from pathlib import Path
import runpy
import sys

source, workload, assignment = (Path(p) for p in sys.argv[1:])
sys.path.insert(0, str(source.parents[3]))
with assignment.open('rb') as stream:
    raw = stream.read(32 * 1024 * 1024 + 1)
if not 0 < len(raw) <= 32 * 1024 * 1024:
    raise ValueError
pin = json.loads(workload.read_bytes())['memberships']
check = runpy.run_path(str(source))['validate_memberships']
if check(raw, pin) is not None:
    raise ValueError
"""
    result = run([sys.executable, "-I", "-B", "-c", code, CANDIDATE / "src/hypotrail/ml/tabular/memberships.py",
                  CANDIDATE / "examples/auto_mpg/workload.json", INPUTS / "t11_assignment"])
    check(result.returncode == 0)


def main(argv):
    profile = None
    try:
        profile, sha = argv
        check(re.fullmatch("[0-9a-f]{40}", sha))
        if profile == "assignment":
            assignment()
        elif profile in ("projector", "cli-discover"):
            verify = {"projector": projector, "cli-discover": cli_discover}[profile]
            with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
                verify(sha, Path(scratch))
        else:
            raise ValueError
    except Mismatch as issue:
        print(str(issue) if profile == "cli-discover" else "COMPONENT_REFUSED")
        return 1
    except Exception:
        print("COMPONENT_REFUSED")
        return 1
    print("COMPONENT_VERIFIED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
