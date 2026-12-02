"""Stage verified inputs in a new directory inside trusted runner scratch."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import sys


ROLES = ("french_reference", "english_twin", "t11_assignment")
INPUT_PROFILES = {
    "all": ROLES,
    "references": ("french_reference", "english_twin"),
    "development": ("t11_assignment", "t13_development"),
    # T18: the public UCI source file, pinned by the lock's SHA-256, staged for the final replay only.
    "final": ("t11_assignment", "t13_development", "t18_source"),
}
INDEX_LIMIT = 16 * 1024
FILE_LIMIT = 32 * 1024 * 1024


class Invalid(ValueError):
    pass


def require(condition):
    if not condition:
        raise Invalid("Private input verification failed")


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def validate_path(path):
    require(isinstance(path, str) and 0 < len(path) <= 1024)
    for segment in path.split("/"):
        require(matches(segment, r"[A-Za-z0-9._-]{1,255}") and segment not in (".", ".."))


def contents(path, commit, token, limit):
    connection = http.client.HTTPSConnection("api.github.com", timeout=20)
    try:
        connection.request(
            "GET", f"/repos/chadlis/hypotrail-learning/contents/{path}?ref={commit}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github.raw+json",
                "Accept-Encoding": "identity",
                "User-Agent": "hypotrail-private-verifier",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        response = connection.getresponse()
        require(response.status == 200)
        return response.read(limit + 1)
    finally:
        connection.close()


def unique_keys(items):
    result = {}
    for key, value in items:
        require(key not in result)
        result[key] = value
    return result


def validate_entry(entry):
    require(isinstance(entry, dict) and set(entry) == {"path", "commit", "sha256"})
    validate_path(entry["path"])
    require(matches(entry["commit"], r"[0-9a-f]{40}"))
    require(matches(entry["sha256"], r"[0-9a-f]{64}"))


def stage(token, index_path, index_ref, index_sha256, destination, fetch=contents, *, profile="all", development=None, source=None):
    require(profile in INPUT_PROFILES)
    require(matches(token, r"[!-~]+"))
    # Only the final profile takes the source pin, and it takes it always.
    require((source is not None) == (profile == "final"))
    if profile in ("development", "final"):
        validate_entry(development)
    if profile == "final":
        validate_entry(source)
    validate_path(index_path)
    # The trusted workflow selects this discovery branch and independently pins its index bytes.
    require(matches(index_ref, r"[A-Za-z][A-Za-z0-9_-]{0,62}") and index_ref != "HEAD")

    def verified(path, commit, expected, limit):
        require(matches(expected, r"[0-9a-f]{64}"))
        data = fetch(path, commit, token, limit)
        require(len(data) <= limit and hashlib.sha256(data).hexdigest() == expected)
        return data

    raw = verified(index_path, index_ref, index_sha256, INDEX_LIMIT)
    try:
        entries = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        raise Invalid("Private input verification failed") from None
    require(isinstance(entries, dict) and set(entries) == set(ROLES))
    if profile in ("development", "final"):
        entries["t13_development"] = development
    if profile == "final":
        entries["t18_source"] = source
    paths = {index_path}
    for entry in entries.values():
        validate_entry(entry)
        require(entry["path"] not in paths)
        paths.add(entry["path"])

    payloads = {}
    for role in INPUT_PROFILES[profile]:
        entry = entries[role]
        payloads[role] = verified(entry["path"], entry["commit"], entry["sha256"], FILE_LIMIT)
    destination.mkdir(mode=0o700)
    try:
        for role, data in payloads.items():
            fd = os.open(destination / role, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
    except BaseException:
        shutil.rmtree(destination)
        raise


def main():
    try:
        profile = os.environ.get("PARITY_INPUT_PROFILE", "all")
        token = os.environ.pop("PARITY_LEARNING_READ_TOKEN", "")
        development = source = None
        if profile in ("development", "final"):
            raw_pin = os.environ["PARITY_DEVELOPMENT_PIN"]
            require(len(raw_pin) <= INDEX_LIMIT)
            development = json.loads(raw_pin, object_pairs_hook=unique_keys)
        if profile == "final":
            raw_pin = os.environ["PARITY_FINAL_SOURCE_PIN"]
            require(len(raw_pin) <= INDEX_LIMIT)
            source = json.loads(raw_pin, object_pairs_hook=unique_keys)
        stage(
            token,
            os.environ["PARITY_INDEX_PATH"], os.environ["PARITY_INDEX_REF"],
            os.environ["PARITY_INDEX_SHA256"], Path(os.environ["RUNNER_TEMP"]) / "parity-inputs",
            profile=profile, development=development, **({"source": source} if profile == "final" else {}),
        )
    except Exception:
        print("Private input verification failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
