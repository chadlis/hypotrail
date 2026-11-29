"""Select an exact candidate from trusted GitHub Actions metadata."""

import re


_HEAD_SHA = re.compile(r"[0-9a-f]{40}")


def _object(value):
    return value if isinstance(value, dict) else {}


def _repository_matches(repository, repository_id):
    identifier = _object(repository).get("id")
    return type(identifier) is int and identifier == repository_id


def _pull_matches(pull, repository_id, head_sha):
    head = _object(pull.get("head"))
    base = _object(pull.get("base"))
    number = pull.get("number")
    return (
        type(number) is int
        and number > 0
        and head.get("sha") == head_sha
        and _repository_matches(head.get("repo"), repository_id)
        and _repository_matches(base.get("repo"), repository_id)
    )


def admit_run(event, *, repository_id, workflow_id):
    """Return the source SHA and optional PR number, or refuse admission."""
    event = _object(event)
    run = _object(event.get("workflow_run"))
    identifier = run.get("workflow_id")
    head = run.get("head_sha")
    if (
        event.get("action") != "completed"
        or not _repository_matches(event.get("repository"), repository_id)
        or type(identifier) is not int
        or identifier != workflow_id
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or not _repository_matches(run.get("head_repository"), repository_id)
        or not isinstance(head, str)
        or not _HEAD_SHA.fullmatch(head)
    ):
        return None

    source = run.get("event")
    if source == "push":
        return head, None
    if source != "pull_request":
        return None

    relations = run.get("pull_requests")
    if not isinstance(relations, list) or len(relations) != 1:
        return None
    pull = _object(relations[0])
    if not _pull_matches(pull, repository_id, head):
        return None
    return head, pull["number"]


def confirmed_pull(pull, *, repository_id, head):
    """Check an admitted PR against its current trusted API metadata."""
    pull = _object(pull)
    sha, number = head
    return (
        pull.get("state") == "open"
        and pull.get("number") == number
        and _pull_matches(pull, repository_id, sha)
    )
