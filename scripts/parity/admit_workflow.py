"""Emit the admitted SHA for a job running from a trusted workflow checkout."""

import http.client
import json
import os
from pathlib import Path
import runpy
import sys


# Isolated Python omits the script directory from the import path.
gate = runpy.run_path(str(Path(__file__).resolve().with_name("admit_run.py")))
MAX_BYTES = 1024 * 1024


def read_json(stream):
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("oversized metadata")
    return json.loads(data)


def main(env, connect=http.client.HTTPSConnection):
    try:
        if env["GITHUB_EVENT_NAME"] != "workflow_run":
            return 0
        repository_id = int(env["TRUSTED_REPOSITORY_ID"])
        workflow_id = int(env["TRUSTED_WORKFLOW_ID"])
        if min(repository_id, workflow_id) <= 0:
            return 1
        with open(env["GITHUB_EVENT_PATH"], "rb") as stream:
            event = read_json(stream)
        head = gate["admit_run"](event, repository_id=repository_id, workflow_id=workflow_id)
        if head is None:
            return 0
        sha, number = head
        if number is not None:
            token = env["GITHUB_TOKEN"]
            if not token:
                return 1
            conn = connect("api.github.com", timeout=15)
            try:
                conn.request("GET", f"/repos/chadlis/hypotrail/pulls/{number}", headers={
                    "Authorization": f"Bearer {token}",
                    "User-Agent": "hypotrail-parity",
                    "Accept": "application/vnd.github+json",
                })
                with conn.getresponse() as response:
                    if response.status != 200:
                        return 1
                    pull = read_json(response)
            finally:
                conn.close()
            if not gate["confirmed_pull"](pull, repository_id=repository_id, head=head):
                return 0
        result = f"candidate_sha={sha}\n"
        if number is not None:
            result += f"pull_request={number}\n"
        with open(env["GITHUB_OUTPUT"], "a", encoding="ascii") as stream:
            stream.write(result)
        return 0
    except (http.client.HTTPException, OSError, ValueError, KeyError, RecursionError):
        return 1


if __name__ == "__main__":
    sys.exit(main(os.environ))
