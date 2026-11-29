from io import BytesIO
from pathlib import Path
import subprocess
import sys

import pytest
from test_explore import explore_cli
from test_tabular_run import authorize_export, development_study

from hypotrail.core import canonical, decisions, study as layout, study_write, write_journal
from hypotrail.core.errors import HypotrailError, IntegrityError


def test_exploration_citation_support_preserves_a_fresh_core_comparison_import():
    completed = subprocess.run(
        [sys.executable, "-I", "-c", "import hypotrail.core.comparison"],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr


def _explore(study, analysis, column=None, *, request_id=None):
    code, payload, err = explore_cli(
        study, analysis, column=column, sequence=write_journal.write_sequence(study), request_id=request_id,
    )
    assert code == 0, (payload, err)
    return payload["exploration"]


def _cite(study, identifiers, *, sequence=None):
    revision = layout.read_spec(study)["revision"]
    return decisions.decide(
        study, author="proxy", request_id="synthetic-preparation-citation",
        read_sequence=write_journal.write_sequence(study) if sequence is None else sequence,
        prepare_answer=lambda _: {
            "question": "Which synthetic preparation will be kept?", "option": "Synthetic preparation",
            "author": "proxy", "source": "Synthetic test fixture",
            "cited_ids": sorted([revision, *identifiers]), "question_id": "journey:preprocessing",
            "option_id": "draft", "words": None,
        },
    )


def test_native_preparation_decision_cites_verified_explorations_and_keeps_replay_order(
    development_study, monkeypatch,
):
    study, _ = development_study
    quality = _explore(study, "quality")
    distribution = _explore(study, "distribution", "horsepower")
    identifiers = [quality["exploration_id"], distribution["exploration_id"]]
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    population = next(entry["ref"] for entry in layout.read_spec(study)["artifacts"] if entry["ref"]["role"] == "memberships")
    (study / population["path"]).unlink()

    sequence = write_journal.write_sequence(study)
    decision, replayed = _cite(study, identifiers, sequence=sequence)
    assert not replayed and set(identifiers) <= set(decision["cited_ids"])
    assert decisions.history(study)[-1]["applies"]
    assert write_journal.write_sequence(study) == sequence + 2

    (study / quality["artifact"]["path"]).unlink()
    assert _cite(study, identifiers, sequence=sequence) == (decision, True)
    history = decisions.history(study)[-1]
    assert not history["applies"]
    assert history["reasons"] == [{"reason": "cited_id_not_held", "id": quality["exploration_id"]}]
    assert write_journal.write_sequence(study) == sequence + 2


def test_a_legacy_target_free_exploration_keeps_its_citation(development_study):
    study, _ = development_study
    receipt = _explore(study, "quality")
    end_path = study / write_journal.JOURNAL_DIR / f"{write_journal.write_sequence(study):06d}.json"
    end = canonical.loads(end_path.read_bytes())
    end["written"] = [item for item in end["written"] if item["kind"] == study_write.EXPLORATION]
    end_path.write_bytes(canonical.dumps(end))
    decision, replayed = _cite(study, [receipt["exploration_id"]])
    assert not replayed and receipt["exploration_id"] in decision["cited_ids"]


def test_exploration_citations_do_not_open_a_record_in_a_protected_scope(development_study, monkeypatch):
    from hypotrail.core.explorations import citations

    study, _ = development_study
    receipt = _explore(study, "quality")
    path = study / receipt["artifact"]["path"]
    original_read = Path.read_bytes

    def read_bytes(candidate):
        if candidate == path:
            pytest.fail("A protected scope cannot open an exploration record.")
        return original_read(candidate)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    protected = {**layout.read_spec(study), "domain": "ranking", "partition": "held_out"}
    assert citations(study, [receipt["exploration_id"]], [protected]) == {}


@pytest.mark.parametrize("fault", (
    "no_end", "request", "digest", "symlink", "outside_symlink", "target", "legacy_target", "membership", "malformed_id",
    "values_first", "missing_development_digest", "changed_body",
))
def test_invalid_exploration_citations_do_not_start_a_decision(development_study, monkeypatch, fault):
    study, _ = development_study
    receipt = _explore(study, "data_card" if fault in ("target", "legacy_target") else "quality")
    identifier = receipt["exploration_id"]
    sequence = write_journal.write_sequence(study)
    end_path = study / write_journal.JOURNAL_DIR / f"{sequence:06d}.json"
    path = study / receipt["artifact"]["path"]
    legacy_header = None
    unverified_bytes = None

    if fault == "no_end":
        end_path.unlink()
        sequence -= 1
    elif fault == "request":
        end = canonical.loads(end_path.read_bytes())
        end["request_id"] = "wrong-request"
        end_path.write_bytes(canonical.dumps(end))
    elif fault == "digest":
        unverified_bytes = b"deliberately invalid synthetic JSON"
        path.write_bytes(unverified_bytes)
    elif fault == "changed_body":
        record = canonical.loads(path.read_bytes())
        record["values"]["synthetic_change"] = True
        unverified_bytes = canonical.dumps(record)
        path.write_bytes(unverified_bytes)
    elif fault in ("symlink", "outside_symlink"):
        copy = (path.parent if fault == "symlink" else study.parent) / "synthetic-copy.json"
        path.rename(copy)
        path.symlink_to(copy)
    elif fault == "legacy_target":
        end = canonical.loads(end_path.read_bytes())
        end["written"] = [item for item in end["written"] if item["kind"] == study_write.EXPLORATION]
        end_path.write_bytes(canonical.dumps(end))
        prefix, separator, _ = path.read_bytes().partition(b',"values":')
        assert separator
        legacy_header = prefix + separator
    elif fault in ("membership", "missing_development_digest"):
        record = canonical.loads(path.read_bytes())
        if fault == "membership":
            record["membership_sha256"] = "0" * 64
        else:
            record["development_sha256"] = None
        data = canonical.dumps(record)
        changed = f"exploration-{canonical.sha256_hex(data)}"
        path = path.parent / f"{changed}.json"
        path.write_bytes(data)
        end = canonical.loads(end_path.read_bytes())
        for item in end["written"]:
            item["id"] = changed
        end_path.write_bytes(canonical.dumps(end))
        identifier = changed
    elif fault == "malformed_id":
        identifier = f"{identifier}/../synthetic-copy"
    elif fault == "values_first":
        path.write_bytes(b'{"values":{"unverified":"synthetic payload"}}')
        legacy_header = b'{"v'

    original_read = Path.read_bytes
    original_open = Path.open
    original_load = canonical.loads

    def read_bytes(candidate):
        if candidate == path and fault in (
            "no_end", "request", "symlink", "outside_symlink", "target", "legacy_target", "malformed_id", "values_first",
            "missing_development_digest",
        ):
            pytest.fail("Ineligible exploration evidence must not reach a full body read.")
        return original_read(candidate)

    def loads(raw):
        if unverified_bytes is not None and raw == unverified_bytes:
            pytest.fail("Unverified exploration bytes must not be parsed.")
        return original_load(raw)

    class HeaderOnly(BytesIO):
        def read(self, size=-1):
            assert 0 <= size <= len(legacy_header) - self.tell()
            return super().read(size)

    def open_record(candidate, *args, **kwargs):
        if candidate == path and legacy_header is not None:
            return HeaderOnly(legacy_header)
        return original_open(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(Path, "open", open_record)
    monkeypatch.setattr(canonical, "loads", loads)
    with pytest.raises(HypotrailError) as caught:
        _cite(study, [identifier], sequence=sequence)
    assert caught.value.code == "CITED_ID_NOT_FOUND"
    assert write_journal.write_sequence(study) == sequence


def test_preparation_evidence_finds_the_latest_required_records_in_the_given_prefix(
    development_study, monkeypatch,
):
    from hypotrail.ml.tabular.exploration_records import preparation_evidence

    study, export = development_study
    pin = canonical.sha256_hex(export.read_bytes())
    old = _explore(study, "quality", request_id="old-quality")
    quality = _explore(study, "quality")
    distribution = _explore(study, "distribution", "horsepower")
    unrelated = _explore(study, "correlation")
    target = _explore(study, "data_card")
    captured = write_journal.entries(study)
    after_prefix = _explore(study, "quality", request_id="later-quality")

    old_path = study / old["artifact"]["path"]
    old_path.write_bytes(b"irrelevant older bytes")
    unrelated_bytes = (study / unrelated["artifact"]["path"]).read_bytes()
    excluded = {study / receipt["artifact"]["path"] for receipt in (old, target, after_prefix)}
    original_read, original_load = Path.read_bytes, canonical.loads

    def read_bytes(path):
        if path in excluded:
            pytest.fail("The preparation read reached beyond its required current structural evidence.")
        return original_read(path)

    def loads(data):
        if data == unrelated_bytes:
            pytest.fail("Only metadata is required to skip an unrelated structural record.")
        return original_load(data)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(canonical, "loads", loads)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    spec = layout.read_spec(study)
    evidence = preparation_evidence(
        study, spec, captured, development_sha256=pin, distribution_columns=("horsepower",),
    )
    assert evidence is not None
    chosen_quality, distributions = evidence
    assert chosen_quality[0] == quality["exploration_id"]
    assert {column: proof[0] for column, proof in distributions.items()} == {"horsepower": distribution["exploration_id"]}


@pytest.mark.parametrize("fault", ("missing_quality", "corrupt_structural", "different_source"))
def test_preparation_does_not_fall_back_if_newer_evidence_cannot_be_verified(development_study, monkeypatch, fault):
    from hypotrail.ml.tabular.exploration_records import preparation_evidence

    study, export = development_study
    pin = canonical.sha256_hex(export.read_bytes())
    _explore(study, "quality")
    _explore(study, "distribution", "horsepower")
    if fault == "different_source":
        with export.open("ab") as destination:
            destination.write(b"\n")
        authorize_export(monkeypatch, export)
    purpose = "correlation" if fault == "corrupt_structural" else "quality"
    newer = _explore(study, purpose, request_id=f"newer-{purpose}")
    location = study / newer["artifact"]["path"]
    if fault == "missing_quality":
        location.unlink()
    elif fault == "corrupt_structural":
        location.write_bytes(b"unverified newer structural evidence")
    original_read = Path.read_bytes

    def read_bytes(path):
        if path == location and fault == "different_source":
            pytest.fail("A current record with another development pin must not open its body.")
        return original_read(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(IntegrityError, match="current preparation evidence"):
        preparation_evidence(
            study, layout.read_spec(study), write_journal.entries(study),
            development_sha256=pin, distribution_columns=("horsepower",),
        )
