import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "check_evidence.py"
HEAD = "0123456789abcdef0123456789abcdef01234567"
SENTINEL = "private-evidence-sentinel"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def edit_json(path, edit):
    value = json.loads(path.read_text(encoding="utf-8"))
    edit(value)
    write_json(path, value)


def element(tag, text, *, classes=()):
    return {
        "tag": tag, "text": text, "classes": list(classes), "data": ["data-anchor", "data-block"],
        "values": {"data-anchor": "now", "data-block": "picture"},
    }


@pytest.fixture
def bundle(tmp_path):
    paths = {name: tmp_path / f"{name}-{SENTINEL}" for name in (
        "manifest", "french-reference", "english-reference", "expected", "candidate",
    )}
    french = f"<p>French test reference {SENTINEL}</p>".encode()
    english = f"<p>English test twin {SENTINEL}</p>".encode()
    paths["french-reference"].write_bytes(french)
    paths["english-reference"].write_bytes(english)
    manifest = {
        "candidate_sha": HEAD,
        "scenario_ids": ["current", "review"],
        "french_sha256": hashlib.sha256(french).hexdigest(),
        "english_sha256": hashlib.sha256(english).hexdigest(),
    }
    scenarios = {
        "current": [element("section", "Current", classes=["sc-card", "highlight"]), element("p", SENTINEL)],
        "review": [element("section", "Review")],
    }
    write_json(paths["manifest"], manifest)
    write_json(paths["expected"], {"scenarios": scenarios})
    write_json(paths["candidate"], {"candidate_sha": HEAD, "scenarios": scenarios})
    return paths


def run(bundle, *extra_flags, omit=()):
    arguments = [item for name, path in bundle.items() if name not in omit for item in (f"--{name}", str(path))]
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *arguments, *extra_flags],
        capture_output=True, text=True, check=False, timeout=5,
    )
    assert SENTINEL not in result.stdout
    assert SENTINEL not in result.stderr
    return result


def assert_refused(result, verdict, *, status=1):
    assert (result.returncode, result.stdout, result.stderr) == (status, f"{verdict}\n", "")


def test_exact_head_and_projected_dom_match_with_a_safe_count(bundle):
    result = run(bundle)
    assert (result.returncode, result.stdout, result.stderr) == (0, "PARITY_MATCH 2\n", "")


@pytest.mark.parametrize("change", ["tag", "order", "text", "classes", "data", "identity"])
def test_dom_mismatch_compares_order_and_fields_without_echoing_content(bundle, change):
    def mutate(candidate):
        elements = candidate["scenarios"]["current"]
        if change == "tag":
            elements[0]["tag"] = "article"
        elif change == "order":
            elements.reverse()
        elif change == "text":
            elements[0]["text"] = f"A deliberate mismatch {SENTINEL}"
        elif change == "identity":
            elements[0]["values"]["data-anchor"] = "elsewhere"
        else:
            elements[0][change].reverse()

    edit_json(bundle["candidate"], mutate)
    assert_refused(run(bundle), "DOM_MISMATCH")


@pytest.mark.parametrize("language", ["french", "english"])
@pytest.mark.parametrize("fault", ["wrong_pin", "missing_pin", "missing_file", "changed_file", "empty_file"])
def test_each_reference_requires_a_pin_and_nonempty_matching_bytes(bundle, language, fault):
    reference = bundle[f"{language}-reference"]
    if fault == "wrong_pin":
        edit_json(bundle["manifest"], lambda manifest: manifest.update({f"{language}_sha256": "0" * 64}))
        assert_refused(run(bundle), "REFERENCE_HASH_MISMATCH")
    elif fault == "missing_pin":
        edit_json(bundle["manifest"], lambda manifest: manifest.pop(f"{language}_sha256"))
        assert_refused(run(bundle), "MANIFEST_INVALID", status=2)
    elif fault == "missing_file":
        reference.unlink()
        assert_refused(run(bundle), "REFERENCE_UNAVAILABLE")
    elif fault == "empty_file":
        reference.write_bytes(b"")
        edit_json(bundle["manifest"], lambda manifest: manifest.update({
            f"{language}_sha256": hashlib.sha256(b"").hexdigest(),
        }))
        assert_refused(run(bundle), "REFERENCE_UNAVAILABLE")
    else:
        reference.write_bytes(f"Changed {SENTINEL}".encode())
        assert_refused(run(bundle), "REFERENCE_HASH_MISMATCH")


@pytest.mark.parametrize("artifact", ["expected", "candidate", "both"])
@pytest.mark.parametrize("fault", ["missing", "extra"])
def test_dom_coverage_follows_the_independent_manifest(bundle, artifact, fault):
    def mutate(payload):
        if fault == "missing":
            payload["scenarios"].pop("review")
        else:
            payload["scenarios"][SENTINEL] = [element("p", SENTINEL)]

    files = ("expected", "candidate") if artifact == "both" else (artifact,)
    for role in files:
        edit_json(bundle[role], mutate)
    assert_refused(run(bundle), "COVERAGE_MISMATCH")


@pytest.mark.parametrize("scenario_ids", [[], ["current", "current"], ["current", ""], ["current", 1]])
def test_manifest_requires_nonempty_unique_scenario_ids(bundle, scenario_ids):
    edit_json(bundle["manifest"], lambda manifest: manifest.update(scenario_ids=scenario_ids))
    assert_refused(run(bundle), "MANIFEST_INVALID", status=2)


def test_candidate_sha_must_equal_exactly_the_independently_expected_sha(bundle):
    edit_json(bundle["candidate"], lambda candidate: candidate.update(candidate_sha=HEAD[::-1]))
    assert_refused(run(bundle), "HEAD_MISMATCH")


@pytest.mark.parametrize("artifact", ["manifest", "candidate"])
@pytest.mark.parametrize("bad_sha", [HEAD.upper(), HEAD[:-1], SENTINEL, None])
def test_candidate_and_manifest_reject_invalid_commit_shas(bundle, artifact, bad_sha):
    edit_json(bundle[artifact], lambda payload: payload.update(candidate_sha=bad_sha))
    assert_refused(run(bundle), f"{artifact.upper()}_INVALID", status=2)


@pytest.mark.parametrize("artifact", ["manifest", "expected", "candidate"])
@pytest.mark.parametrize("fault", ["missing", "json", "encoding", "nested", "duplicate"])
def test_malformed_unavailable_or_duplicate_json_has_a_fixed_verdict(bundle, artifact, fault):
    path = bundle[artifact]
    if fault == "missing":
        path.unlink()
    elif fault == "json":
        path.write_text(f"{{{SENTINEL}", encoding="utf-8")
    elif fault == "encoding":
        path.write_bytes(b"\xff")
    elif fault == "nested":
        path.write_text(("[" * 1600) + json.dumps(SENTINEL) + ("]" * 1600), encoding="utf-8")
    else:
        raw = path.read_text(encoding="utf-8")
        key = "scenario_ids" if artifact == "manifest" else "scenarios"
        duplicate = json.dumps({key: json.loads(raw)[key]})
        path.write_text(raw[:-1] + "," + duplicate[1:], encoding="utf-8")
    assert_refused(run(bundle), f"{artifact.upper()}_INVALID", status=2)


@pytest.mark.parametrize(
    ("artifact", "limit"),
    [("manifest", 1024 * 1024), ("expected", 32 * 1024 * 1024), ("candidate", 32 * 1024 * 1024),
     ("english-reference", 32 * 1024 * 1024)],
)
def test_oversized_inputs_are_refused_before_parsing(bundle, artifact, limit):
    with bundle[artifact].open("wb") as handle:
        handle.truncate(limit + 1)
    assert_refused(run(bundle), "INPUT_TOO_LARGE", status=2)


@pytest.mark.parametrize("artifact", ["expected", "candidate"])
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("tag", 5), ("text", []), ("classes", ["valid", None]), ("data", SENTINEL),
        ("values", {"data-private": SENTINEL}), ("values", {"data-anchor": [SENTINEL]}),
        ("other", SENTINEL),
    ],
)
def test_projected_dom_requires_the_t01_element_shape(bundle, artifact, key, value):
    def mutate(payload):
        payload["scenarios"]["current"][0][key] = value

    edit_json(bundle[artifact], mutate)
    assert_refused(run(bundle), f"{artifact.upper()}_INVALID", status=2)


def test_matching_required_scenarios_with_empty_element_arrays_are_refused(bundle):
    for artifact in ("expected", "candidate"):
        edit_json(bundle[artifact], lambda payload: payload["scenarios"].update(current=[]))
    assert_refused(run(bundle), "EXPECTED_INVALID", status=2)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("tag", ""),
        ("tag", "  "),
        ("tag", "<section>"),
        ("tag", "bad tag"),
        ("data", ["data-anchor", "data-block", "data-block"]),
        ("data", ["data-anchor", "data-block", "data-"]),
        ("data", ["data-anchor", "data-block", "title"]),
        ("data", ["data-anchor", "data-block", f"data-\t{SENTINEL}"]),
        ("values", {"data-anchor": "now"}),
        ("values", {"data-anchor": "now", "data-block": "picture", "data-chart": SENTINEL}),
    ],
)
def test_matching_malformed_tags_or_data_attributes_are_refused(bundle, key, value):
    for artifact in ("expected", "candidate"):
        edit_json(bundle[artifact], lambda payload: payload["scenarios"]["current"][0].update({key: value}))
    assert_refused(run(bundle), "EXPECTED_INVALID", status=2)


def test_untracked_data_attributes_need_no_identity_value(bundle):
    def mutate(payload):
        record = payload["scenarios"]["current"][0]
        record["data"].append("data-display")
        record["classes"].append("sc-card")

    for artifact in ("expected", "candidate"):
        edit_json(bundle[artifact], mutate)
    result = run(bundle)
    assert (result.returncode, result.stdout, result.stderr) == (0, "PARITY_MATCH 2\n", "")


def test_nested_duplicate_dom_keys_are_refused(bundle):
    path = bundle["candidate"]
    raw = path.read_text(encoding="utf-8")
    path.write_text(raw.replace('"tag": "section"', '"tag": "section", "tag": "section"', 1), encoding="utf-8")
    assert_refused(run(bundle), "CANDIDATE_INVALID", status=2)


@pytest.mark.parametrize("flags", [("--unknown", SENTINEL), ("--ca", SENTINEL)])
def test_bad_arguments_are_refused_without_printing_tokens(bundle, flags):
    assert_refused(run(bundle, *flags), "INVALID_ARGUMENTS", status=2)


def test_missing_argument_is_refused_without_printing_paths(bundle):
    assert_refused(run(bundle, omit=("expected",)), "INVALID_ARGUMENTS", status=2)
