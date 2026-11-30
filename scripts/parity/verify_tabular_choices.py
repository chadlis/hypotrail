"""Check selected development previews against bounded English reference fields."""

import hashlib
import json
from pathlib import Path
import sys


CAPTURES = {
    "features": (
        "03-feature_availability-pause.json",
        "86efcfa0551f21424c80c5bcd6ae6a6c04c38d8cb127b2848e27991c16a8f2b4",
    ),
    "measure": (
        "05-error_metric-pause.json",
        "a1808a8f7f1acb0c0b2f133a2a247649f686ed533e398fe3ed8369cfb7434b20",
    ),
    "criterion-default": (
        "06-success_criterion-pause.json",
        "223145c63890d6574a9de1dea40ec718cbe384b93ad2d6017d5a28420f8218f9",
    ),
    "criterion-20-percent": (
        "06-success_criterion-pause.20-percent.json",
        "5a5e8f229ece93816279a649a642c534d7e37540cb7fcbb7b7c5e37a5fb07ae9",
    ),
    "preparation": (
        "08-preprocessing-pause.json",
        "56f628ef9b22c3b38bb435ce01dc926fb22b22b6101be66c8578bd57da0c88de",
    ),
    "variants": (
        "12-model_variant-pause.json",
        "7ddb7eb9f95bdd85f2c6fa4b219c39736b45023c6042a4fee8cddebcfb50b6e7",
    ),
}


def _require(condition):
    if not condition:
        raise ValueError("Protected choice preview verification failed")


def load_expected(reference):
    """Verify the named English captures and retain only the expected pause fields."""
    expected = {}
    for name, (filename, digest) in CAPTURES.items():
        raw = (reference / filename).read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == digest)
        pause = json.loads(raw)["summary"]["next_action"]["pause"]
        expected[name] = {
            "step": pause["position"]["step_id"],
            "kind": pause["kind"],
            "question": pause["question"],
            "restatement": pause["proposal_text"],
            "options": [
                {"id": identifier, "label": pause["option_labels"][identifier],
                 "recommended": identifier == pause["recommended_option"]}
                for identifier in pause["options"]
            ],
        }
    return expected


def check_preview(response, expected, *, value_id, cited_ids, sequence):
    """Check the preferred words, choice identity, evidence and read sequence."""
    try:
        pause = response["pause"]
        options = [{key: option[key] for key in ("id", "label", "recommended")} for option in pause["options"]]
        _require(
            response["write_sequence"] == sequence
            and pause["id"] == expected["step"]
            and pause["kind"] == expected["kind"]
            and pause["question"] == expected["question"]
            and options == expected["options"]
            and pause["options"][0]["description"] == expected["restatement"]
            and pause["value"]["id"] == value_id
            and pause["cited_ids"] == cited_ids
        )
    except (IndexError, KeyError, TypeError):
        raise ValueError("Protected choice preview verification failed") from None


def replay_previews(command, study, *, rows, unit, expected):
    """Replay native development writers and verify the selected read-only pauses."""
    from verify_tabular_development import replay_development

    _require(expected.keys() == CAPTURES.keys())
    assessments = []

    def record(*args):
        result = command(*args)
        if args[0] == "assess":
            assessments.append(result["assessment"]["assessment_id"])
        return result

    replay_development(record, study, rows=rows, unit=unit)
    explorations = []
    for sequence, (analysis, column) in enumerate((("quality", None), ("distribution", "horsepower")), 5):
        arguments = () if column is None else ("--column", column)
        reply = command(
            "explore", "--study", study, "--analysis", analysis, *arguments,
            "--request-id", f"parity-previews-{analysis}", "--read-sequence", str(sequence * 2),
        )
        receipt = reply["exploration"]
        _require(
            reply["ok"] is True and receipt["analysis"] == analysis and receipt["column"] == column
            and receipt["rows_read"] == rows and receipt["reads_target"] is False
        )
        explorations.append(receipt["exploration_id"])

    identifiers = (*assessments, *explorations)
    _require(len(identifiers) == 4 and all(isinstance(item, str) and item for item in identifiers)
             and len(set(identifiers)) == len(identifiers))
    before = command("status", "--study", study)
    revision = before["study"]["revision"]
    sequence = before["write_sequence"]
    _require(isinstance(revision, str) and bool(revision) and sequence == 14
             and before["exposures"]["recorded_in_this_study"] == 0 and before["decisions"] == [])

    for name, selection, value_id, evidence in (
        ("features", None, "keep:[]", []),
        ("measure", None, "mae", []),
        ("criterion-default", "0.1", "mae_reduction:0.1", []),
        ("criterion-20-percent", "0.2", "mae_reduction:0.2", []),
        ("preparation", None, "draft", explorations),
        ("variants", None, 'variants:["ridge_nested_cv","ebm"]', assessments),
    ):
        pause = expected[name]
        arguments = () if selection is None else ("--value", selection)
        response = command(
            "journey", "--study", study, "--part", "pause", "--step", pause["step"], *arguments,
        )
        check_preview(response, pause, value_id=value_id, cited_ids=[revision, *evidence], sequence=sequence)

    _require(command("status", "--study", study) == before)
    return "T17_PREVIEWS_PASS"


def main(argv):
    """Stage the verified public pause projection without printing any captured text."""
    try:
        reference, destination = map(Path, argv)
        payload = json.dumps(load_expected(reference), ensure_ascii=False, allow_nan=False)
        with destination.open("x", encoding="utf-8") as output:
            output.write(payload)
    except (KeyError, OSError, TypeError, ValueError):
        print("TABULAR_PREVIEW_PROJECTION_REFUSED", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
