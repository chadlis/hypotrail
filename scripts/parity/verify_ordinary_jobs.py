"""Verify successful exact-source jobs in the admitted ordinary CI attempt."""

import json
from pathlib import Path
import sys


_EXPECTED_JOBS = {"pytest", "client"}
_LIMIT = 256 * 1024


def completed(value):
    return isinstance(value, dict) and value.get("status") == "completed" and value.get("conclusion") == "success"


def verified(data):
    if not isinstance(data, dict) or data.get("total_count") != len(_EXPECTED_JOBS):
        return False
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or len(jobs) != len(_EXPECTED_JOBS) or not all(completed(job) for job in jobs):
        return False
    if sorted(job.get("name") for job in jobs if isinstance(job.get("name"), str)) != sorted(_EXPECTED_JOBS):
        return False
    for job in jobs:
        steps = job.get("steps")
        if not isinstance(steps, list):
            return False
        checkout = [step for step in steps if isinstance(step, dict) and step.get("name") == "Verify exact source commit"]
        if len(checkout) != 1 or not completed(checkout[0]):
            return False
    return True


def main():
    try:
        path, = sys.argv[1:]
        with Path(path).open("rb") as source:
            raw = source.read(_LIMIT + 1)
        if len(raw) <= _LIMIT and verified(json.loads(raw)):
            return 0
    except (OSError, ValueError, RecursionError):
        pass
    print("Ordinary CI attempt verification failed", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
