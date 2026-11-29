"""Compare the first served journey pause with the trusted T01 recording offline."""

import argparse
import json
from pathlib import Path


class Refusal(Exception):
    def __init__(self, verdict, status=2):
        super().__init__(verdict)
        self.status = status


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal("JOURNEY_ARGUMENTS_INVALID")


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _invalid_constant(_):
    raise ValueError


def _read_json(path, limit, verdict):
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as source:
            raw = source.read(limit + 1)
        if len(raw) > limit:
            raise ValueError
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (OSError, RecursionError, ValueError):
        raise Refusal(verdict) from None


def _reference_pause(path):
    verdict = "JOURNEY_REFERENCE_INVALID"
    data = _read_json(path, 1024 * 1024, verdict)
    try:
        pause = data["summary"]["next_action"]["pause"]
        if (
            pause["kind"] != "action"
            or pause["position"]["step_id"] != "discover_data"
            or type(pause["position"]["completed"]) is not int
            or pause["position"]["completed"] != 0
            or not isinstance(pause["question"], str)
            or pause["options"] != ["continue", "explain"]
            or pause["recommended_option"] not in pause["options"]
        ):
            raise ValueError
        options = [
            (option, pause["option_labels"][option], option == pause["recommended_option"])
            for option in pause["options"]
        ]
        if not all(isinstance(label, str) for _, label, _ in options):
            raise ValueError
        return pause, options
    except (KeyError, TypeError, ValueError):
        raise Refusal(verdict) from None


def _candidate_pause(path):
    verdict = "JOURNEY_CANDIDATE_INVALID"
    data = _read_json(path, 6000, verdict)
    if not isinstance(data, dict) or (
        data.get("ok") is not True or data.get("schema_version") != "journey/1" or data.get("language") != "en"
    ):
        raise Refusal(verdict)
    pause = data.get("pause")
    if not isinstance(pause, dict) or pause.get("schema_version") != "journey-pause/1":
        raise Refusal(verdict)
    return pause


def _matches(candidate, reference, expected_options):
    # T09 serves just the recorded first step. Full-order parity is a later slice.
    position = candidate.get("position")
    expected_position = {"step_id": reference["position"]["step_id"], "n": 1, "total": 1,
                         "completed": reference["position"]["completed"]}
    if (
        candidate.get("id") != expected_position["step_id"]
        or candidate.get("kind") != reference["kind"]
        or candidate.get("question") != reference["question"]
        or position != expected_position
        or not all(type(position[key]) is int for key in ("n", "total", "completed"))
    ):
        return False
    options = candidate.get("options")
    return (
        isinstance(options, list)
        and all(isinstance(option, dict) and type(option.get("recommended")) is bool for option in options)
        and [(option.get("id"), option.get("label"), option["recommended"]) for option in options] == expected_options
    )


def main(argv=None):
    parser = Parser(prog="verify_hosted_journey", add_help=False, allow_abbrev=False)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--probe-mismatch", action="store_true")
    try:
        args = parser.parse_args(argv)
        reference, expected_options = _reference_pause(args.reference)
        candidate = _candidate_pause(args.candidate)
        if not _matches(candidate, reference, expected_options):
            raise Refusal("JOURNEY_MISMATCH", 1)
        if args.probe_mismatch:
            candidate["options"][0]["label"] += "!"
            if _matches(candidate, reference, expected_options):
                raise Refusal("JOURNEY_PROBE_FAILED", 1)
    except Refusal as refusal:
        print(refusal)
        return refusal.status
    print("JOURNEY_MATCH")
    if args.probe_mismatch:
        print("JOURNEY_MISMATCH_DETECTED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
