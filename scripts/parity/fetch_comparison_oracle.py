"""Stage one authenticated historical development aggregate before candidate execution."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_private_inputs import contents, matches, require
from verify_tabular_comparison import historical_oracle, legacy_result_id


REVISION = "9d1d2944bae8daeb5c224e24ffe1146731f9ee0c"
SNAPSHOT = "notes/vision/parity-v1/replay/snaps/14-model_choice-pause/.hypotrail"
LIMIT = 1024 * 1024


def retrieve(token, *, fetch=contents):
    require(matches(token, r"[!-~]+"))
    state = fetch(f"{SNAPSHOT}/state.json", REVISION, token, LIMIT)
    require(0 < len(state) <= LIMIT)
    identifier = legacy_result_id(state)
    entry = fetch(f"{SNAPSHOT}/registry/{identifier}.json", REVISION, token, LIMIT)
    require(0 < len(entry) <= LIMIT)
    return historical_oracle(state, entry)


def main():
    try:
        oracle = retrieve(os.environ.pop("PARITY_LEARNING_READ_TOKEN", ""))
        output = Path(os.environ["RUNNER_TEMP"]) / "parity-inputs" / "comparison_oracle"
        payload = json.dumps(oracle, allow_nan=False).encode("utf-8")
        require(0 < len(payload) <= LIMIT)
        fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
    except Exception:
        print("Private comparison aggregate verification failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
