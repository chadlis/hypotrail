"""Serve the candidate's first journey pause in the offline hosted worker."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


TRUSTED = Path("/trusted")
CANDIDATE = Path("/candidate")
PAUSE_LIMIT = 6000
MEMBERSHIPS = (
    b"row_id,partition,fold\n"
    b"synthetic-dev-a,dev,1\n"
    b"synthetic-dev-b,dev,2\n"
    b"synthetic-private-key,public_check,\n"
)
BOOTSTRAP = """
import resource
import sys

source = sys.argv.pop(1)
limit = int(sys.argv.pop(1))
if limit:
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
sys.path.insert(0, source)
from hypotrail.cli import main

raise SystemExit(main())
"""


def _run(scratch, *args, stdout=subprocess.DEVNULL, limit=0):
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", BOOTSTRAP, CANDIDATE / "src", str(limit), *args],
        cwd=scratch, env={"HOME": str(scratch), "LANG": "C.UTF-8"},
        stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.DEVNULL, timeout=30, check=True,
    )


def _read_candidate(scratch):
    examples = scratch / "examples"
    workload = examples / "auto_mpg" / "workload.json"
    workload.parent.mkdir(parents=True)
    declaration = json.loads((TRUSTED / "examples" / "auto_mpg" / "workload.json").read_bytes())
    declaration["memberships"] = {
        "sha256": hashlib.sha256(MEMBERSHIPS).hexdigest(),
        "dev": 2, "public_check": 1, "folds": 2,
    }
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    assignment = scratch / "assignment.csv"
    assignment.write_bytes(MEMBERSHIPS)
    study = scratch / "study"
    _run(scratch, "init", "--workload", "auto_mpg", "--examples-dir", examples, "--study", study,
         "--memberships-file", assignment, "--json")
    with tempfile.TemporaryFile(dir=scratch) as output:
        _run(scratch, "journey", "--study", study, "--part=pause", "--step=current", "--lang=en", "--json",
             stdout=output, limit=PAUSE_LIMIT + 1)
        output.seek(0)
        raw = output.read(PAUSE_LIMIT + 1)
    if len(raw) > PAUSE_LIMIT:
        raise ValueError
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or data.get("ok") is not True or not isinstance(data.get("pause"), dict):
        raise ValueError
    return raw


def main():
    try:
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            raw = _read_candidate(Path(directory))
    except (OSError, RecursionError, ValueError, subprocess.SubprocessError):
        print("JOURNEY_CANDIDATE_REFUSED", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
