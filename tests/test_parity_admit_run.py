from copy import deepcopy
import runpy
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "admit_run.py"
REPOSITORY = 17
WORKFLOW = 61
HEAD = "149b3acc65dfd3f38f0885a73f71b41d12e7041a"
STALE = "9" * 40


@pytest.fixture
def gate():
    return runpy.run_path(str(SCRIPT))


def pull():
    return {
        "number": 24,
        "state": "open",
        "head": {"sha": HEAD, "repo": {"id": REPOSITORY}},
        "base": {"repo": {"id": REPOSITORY}},
    }


def event(source):
    return {
        "action": "completed",
        "repository": {"id": REPOSITORY},
        "workflow_run": {
            "workflow_id": WORKFLOW,
            "event": source,
            "status": "completed",
            "conclusion": "success",
            "head_sha": HEAD,
            "head_repository": {"id": REPOSITORY},
            "pull_requests": [pull()] if source == "pull_request" else [],
        },
    }


def select(gate, payload):
    return gate["admit_run"](payload, repository_id=REPOSITORY, workflow_id=WORKFLOW)


def test_internal_push_uses_the_source_sha(gate):
    assert select(gate, event("push")) == (HEAD, None)


def test_internal_pull_uses_the_source_sha_and_number(gate):
    payload = event("pull_request")
    assert select(gate, payload) == (HEAD, 24)
    assert gate["confirmed_pull"](pull(), repository_id=REPOSITORY, head=(HEAD, 24))


@pytest.mark.parametrize("source", ["pull_request_target", "workflow_dispatch", "schedule", None])
def test_other_triggers_have_no_admitted_head(gate, source):
    assert select(gate, event(source)) is None


@pytest.mark.parametrize(("field", "value"), [
    ("workflow_id", 62),
    ("workflow_id", str(WORKFLOW)),
    ("status", "in_progress"),
    ("conclusion", "failure"),
    ("head_sha", "A" * 40),
    ("head_sha", HEAD[:12]),
    ("head_repository", {"id": 18}),
    ("head_repository", None),
])
def test_source_run_must_be_completed_and_identified(gate, field, value):
    payload = event("pull_request")
    payload["workflow_run"][field] = value
    assert select(gate, payload) is None


def test_event_repository_must_match(gate):
    payload = event("push")
    payload["repository"]["id"] = 18
    assert select(gate, payload) is None


def test_in_progress_workflow_event_is_not_admitted(gate):
    payload = event("push")
    payload["action"] = "in_progress"
    assert select(gate, payload) is None


@pytest.mark.parametrize("relation", [[], None, "24", [None]])
def test_pull_relation_must_identify_one_head(gate, relation):
    payload = event("pull_request")
    payload["workflow_run"]["pull_requests"] = relation
    assert select(gate, payload) is None


def test_multiple_pull_relations_refuse_ambiguous_admission(gate):
    payload = event("pull_request")
    second = deepcopy(pull())
    second["number"] = 25
    payload["workflow_run"]["pull_requests"].append(second)
    assert select(gate, payload) is None


@pytest.mark.parametrize("field", ["head", "base"])
def test_neither_side_of_the_pull_may_be_external(gate, field):
    payload = event("pull_request")
    payload["workflow_run"]["pull_requests"][0][field]["repo"]["id"] = 18
    assert select(gate, payload) is None


def test_pull_relation_does_not_substitute_a_merge_or_stale_sha(gate):
    payload = event("pull_request")
    payload["workflow_run"]["pull_requests"][0]["head"]["sha"] = STALE
    assert select(gate, payload) is None


@pytest.mark.parametrize(("field", "value"), [
    ("number", 25),
    ("state", "closed"),
    ("head", {"sha": STALE, "repo": {"id": REPOSITORY}}),
    ("head", {"sha": HEAD, "repo": {"id": 18}}),
    ("base", {"repo": {"id": 18}}),
])
def test_trusted_live_pull_metadata_must_still_match(gate, field, value):
    payload = pull()
    payload[field] = value
    assert not gate["confirmed_pull"](payload, repository_id=REPOSITORY, head=(HEAD, 24))
