"""Check selected development previews against bounded English reference fields."""

import hashlib
import json


CAPTURES = {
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
        _require(
            response["write_sequence"] == sequence
            and pause["id"] == expected["step"]
            and pause["kind"] == expected["kind"]
            and pause["question"] == expected["question"]
            and pause["options"] == expected["options"]
            and pause["value"]["id"] == value_id
            and pause["cited_ids"] == cited_ids
        )
    except (KeyError, TypeError):
        raise ValueError("Protected choice preview verification failed") from None
