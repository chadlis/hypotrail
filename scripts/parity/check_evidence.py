"""Compare passive, already-projected journey parity evidence offline."""

import argparse
import hashlib
import json
import re
from pathlib import Path


_MANIFEST_BYTES = 1024 * 1024
_ARTIFACT_BYTES = 32 * 1024 * 1024
_HEAD_SHA = re.compile(r"[0-9a-f]{40}")
_REFERENCE_SHA = re.compile(r"[0-9a-f]{64}")
_TAG_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]*")
_DATA_NAME = re.compile(r"data-[a-z0-9_.:-]+")
_ELEMENT_KEYS = {"tag", "classes", "data", "values", "text"}
_IDENTITY_ATTRIBUTES = {"data-anchor", "data-block", "data-chart", "data-question", "data-frame"}


class Refusal(Exception):
    def __init__(self, verdict: str, status: int = 2):
        super().__init__(verdict)
        self.status = status


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal("INVALID_ARGUMENTS")


def _arguments(argv):
    parser = _Parser(prog="check_evidence", add_help=False, allow_abbrev=False)
    for name in ("manifest", "french-reference", "english-reference", "expected", "candidate"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    return parser.parse_args(argv)


def _bounded_bytes(path: Path, limit: int, verdict: str, *, status: int = 2) -> bytes:
    try:
        if not path.is_file():
            raise Refusal(verdict, status)
        with path.open("rb") as source:
            data = source.read(limit + 1)
    except OSError:
        raise Refusal(verdict, status) from None
    if len(data) > limit:
        raise Refusal("INPUT_TOO_LARGE")
    return data


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _invalid_constant(_):
    raise ValueError


def _load_json(path: Path, limit: int, verdict: str):
    data = _bounded_bytes(path, limit, verdict)
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise Refusal(verdict) from None


def _matches_hex(value, pattern: re.Pattern) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _manifest(path: Path) -> dict:
    verdict = "MANIFEST_INVALID"
    value = _load_json(path, _MANIFEST_BYTES, verdict)
    if not isinstance(value, dict) or value.keys() != {"candidate_sha", "scenario_ids", "french_sha256", "english_sha256"}:
        raise Refusal(verdict)
    if not _matches_hex(value["candidate_sha"], _HEAD_SHA) or any(
        not _matches_hex(value[key], _REFERENCE_SHA) for key in ("french_sha256", "english_sha256")
    ):
        raise Refusal(verdict)
    scenarios = value["scenario_ids"]
    if not isinstance(scenarios, list) or not scenarios or any(
        not isinstance(scenario, str) or not scenario.strip() for scenario in scenarios
    ) or len(set(scenarios)) != len(scenarios):
        raise Refusal(verdict)
    return value


def _check_reference(path: Path, pin: str) -> None:
    data = _bounded_bytes(path, _ARTIFACT_BYTES, "REFERENCE_UNAVAILABLE", status=1)
    if not data:
        raise Refusal("REFERENCE_UNAVAILABLE", 1)
    if hashlib.sha256(data).hexdigest() != pin:
        raise Refusal("REFERENCE_HASH_MISMATCH", 1)


def _string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(each, str) for each in value)


def _is_element(element) -> bool:
    if not isinstance(element, dict) or element.keys() != _ELEMENT_KEYS:
        return False
    tag = element["tag"]
    data = element["data"]
    if not isinstance(tag, str) or not _TAG_NAME.fullmatch(tag) or not _string_list(data):
        return False
    names = set(data)
    if len(data) != len(names) or not all(_DATA_NAME.fullmatch(name) for name in names):
        return False
    attributes = element["values"]
    return (
        isinstance(element["text"], str)
        and _string_list(element["classes"])
        and isinstance(attributes, dict)
        and attributes.keys() == _IDENTITY_ATTRIBUTES & names
        and all(isinstance(value, str) for value in attributes.values())
    )


def _projection(path: Path, *, candidate: bool) -> dict:
    verdict = "CANDIDATE_INVALID" if candidate else "EXPECTED_INVALID"
    keys = {"candidate_sha", "scenarios"} if candidate else {"scenarios"}
    value = _load_json(path, _ARTIFACT_BYTES, verdict)
    if not isinstance(value, dict) or value.keys() != keys:
        raise Refusal(verdict)
    if candidate and not _matches_hex(value["candidate_sha"], _HEAD_SHA):
        raise Refusal(verdict)
    scenarios = value["scenarios"]
    if not isinstance(scenarios, dict) or any(
        not isinstance(elements, list) or not elements or not all(_is_element(element) for element in elements)
        for elements in scenarios.values()
    ):
        raise Refusal(verdict)
    return value


def _compare(args) -> int:
    manifest = _manifest(args.manifest)
    _check_reference(args.french_reference, manifest["french_sha256"])
    _check_reference(args.english_reference, manifest["english_sha256"])
    expected = _projection(args.expected, candidate=False)["scenarios"]
    candidate = _projection(args.candidate, candidate=True)
    if candidate["candidate_sha"] != manifest["candidate_sha"]:
        raise Refusal("HEAD_MISMATCH", 1)
    scenarios = set(manifest["scenario_ids"])
    supplied = candidate["scenarios"]
    if expected.keys() != scenarios or supplied.keys() != scenarios:
        raise Refusal("COVERAGE_MISMATCH", 1)
    if supplied != expected:
        raise Refusal("DOM_MISMATCH", 1)
    return len(scenarios)


def main(argv=None) -> int:
    try:
        scenario_count = _compare(_arguments(argv))
    except Refusal as refusal:
        print(refusal)
        return refusal.status
    print("PARITY_MATCH", scenario_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
