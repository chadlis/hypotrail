from pathlib import Path

import pytest
from test_explore import explore_cli
from test_tabular_run import development_study

from hypotrail.core import canonical, decisions, study as layout, study_write, write_journal
from hypotrail.core.errors import HypotrailError


def _explore(study, analysis, column=None):
    code, payload, err = explore_cli(
        study, analysis, column=column, sequence=write_journal.write_sequence(study),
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


@pytest.mark.parametrize("fault", ("no_end", "request", "digest", "symlink", "target", "membership", "malformed_id"))
def test_invalid_exploration_citations_do_not_start_a_decision(development_study, monkeypatch, fault):
    study, _ = development_study
    receipt = _explore(study, "data_card" if fault == "target" else "quality")
    identifier = receipt["exploration_id"]
    sequence = write_journal.write_sequence(study)
    end_path = study / write_journal.JOURNAL_DIR / f"{sequence:06d}.json"
    path = study / receipt["artifact"]["path"]

    if fault == "no_end":
        end_path.unlink()
        sequence -= 1
    elif fault == "request":
        end = canonical.loads(end_path.read_bytes())
        end["request_id"] = "wrong-request"
        end_path.write_bytes(canonical.dumps(end))
    elif fault == "digest":
        path.write_bytes(b"deliberately invalid synthetic JSON")
    elif fault == "symlink":
        copy = path.with_name("synthetic-copy.json")
        path.rename(copy)
        path.symlink_to(copy)
    elif fault == "membership":
        record = canonical.loads(path.read_bytes())
        record["membership_sha256"] = "0" * 64
        data = canonical.dumps(record)
        changed = f"exploration-{canonical.sha256_hex(data)}"
        (path.parent / f"{changed}.json").write_bytes(data)
        end = canonical.loads(end_path.read_bytes())
        for item in end["written"]:
            item["id"] = changed
        end_path.write_bytes(canonical.dumps(end))
        identifier = changed
    elif fault == "malformed_id":
        identifier = f"{identifier}/../synthetic-copy"

    original_read = Path.read_bytes
    original_load = canonical.loads

    def read_bytes(candidate):
        if candidate == path and fault in ("no_end", "request", "symlink", "target", "malformed_id"):
            pytest.fail("Unattested, target-reading or redirected evidence must not be opened.")
        return original_read(candidate)

    def loads(raw):
        if raw == b"deliberately invalid synthetic JSON":
            pytest.fail("Unverified exploration bytes must not be parsed.")
        return original_load(raw)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(canonical, "loads", loads)
    with pytest.raises(HypotrailError) as caught:
        _cite(study, [identifier], sequence=sequence)
    assert caught.value.code == "CITED_ID_NOT_FOUND"
    assert write_journal.write_sequence(study) == sequence

