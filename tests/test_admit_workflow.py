import io
import json
from pathlib import Path
import runpy

import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/parity/admit_workflow.py"
SHA = "f" * 40


def setup(tmp_path):
    repo = {"id": 17}
    pull = {"number": 24, "state": "open", "head": {"sha": SHA, "repo": repo},
            "base": {"repo": repo}}
    run = {"workflow_id": 61, "status": "completed", "conclusion": "success",
           "event": "pull_request", "head_sha": SHA, "head_repository": repo,
           "pull_requests": [pull]}
    event = {"action": "completed", "repository": repo, "workflow_run": run}
    source = tmp_path / "event"
    output = tmp_path / "output"
    output.touch()
    env = {"TRUSTED_REPOSITORY_ID": "17", "TRUSTED_WORKFLOW_ID": "61",
           "GITHUB_EVENT_NAME": "workflow_run", "GITHUB_EVENT_PATH": str(source),
           "GITHUB_TOKEN": "synthetic-token", "GITHUB_OUTPUT": str(output)}
    requests = []

    def execute(status=200, body=None):
        class Connection:
            def __init__(self, host, *, timeout):
                assert host == "api.github.com" and timeout > 0

            def request(self, method, path, *, headers):
                requests.append(path)
                assert method == "GET" and headers["Authorization"] == "Bearer synthetic-token"

            def getresponse(self):
                data = json.dumps(pull).encode() if body is None else body
                response = io.BytesIO(data)
                response.status = status
                return response

            def close(self):
                pass

        source.write_text(json.dumps(event))
        return runpy.run_path(str(SCRIPT))["main"](env, Connection)

    return execute, run, output, requests


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.setup = setup(Path(directory.name))

    def test_internal_pull(self):
        execute, _, output, requests = self.setup
        assert execute() == 0
        assert requests == ["/repos/chadlis/hypotrail/pulls/24"]
        assert output.read_text() == f"candidate_sha={SHA}\npull_request=24\n"


    def test_push_uses_no_transport(self):
        execute, run, output, requests = self.setup
        run["event"] = "push"
        assert execute() == 0
        assert not requests
        assert output.read_text() == f"candidate_sha={SHA}\n"


    def test_invalid_source_uses_no_transport(self):
        execute, run, output, requests = self.setup
        run["workflow_id"] = 62
        assert execute() == 0
        assert not requests and not output.read_text()


    def test_live_refusal_and_errors_emit_no_sha(self):
        execute, _, output, requests = self.setup
        for status, body, expected in [
            (200, b'{"state":"closed"}', 0), (302, b"", 1), (403, b"", 1),
            (200, b"{", 1), (200, b" " * 1048577, 1),
        ]:
            with self.subTest(status=status, expected=expected):
                requests.clear()
                self.assertEqual(execute(status, body), expected)
                self.assertEqual(len(requests), 1)
                self.assertEqual(output.read_text(), "")
