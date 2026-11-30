from copy import deepcopy
from uuid import UUID

import pytest

from hypotrail.ml.tabular.final_opening import opening_receipts_match


def uid(n):
    return str(UUID(int=n))


def metadata():
    writes, exposures = [], []
    for i, (command, request, written) in enumerate((
        ("run ml", "selected-fit", [("attempt", 1), ("observation_set", 2)]),
        ("run ml", "reference-fit", [("attempt", 3), ("observation_set", 4)]),
        ("assess", None, [("freeze", 5), ("exposure", 6), ("assessment", 7)]),
        ("assess", None, [("exposure", 8), ("assessment", 9)]),
        ("compare", None, [("exposure", 10), ("comparison", 11)]),
    )):
        shared = {"command": command, "request_id": request}
        writes.extend([dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                      written=[{"kind": k, "id": uid(n)} for k, n in written])])
        if i >= 2:
            exposures.append(dict(kind="exposure", schema_version="exposure/1",
                                  recorded_at="2026-01-01T00:00:00Z", freeze_id=uid(5),
                                  entry_id=uid((6, 8, 10)[i-2]),
                                  attempt_ids=[[uid(1)], [uid(3)], [uid(1), uid(3)]][i-2],
                                  assessment_ids=[[uid(7)], [uid(9)], [uid(7), uid(9)]][i-2],
                                  comparison_ids=[uid(11)] if i == 4 else []))
    return writes, exposures


def decision_receipt(offset=0):
    decision = dict(question_id="journey:final_test", author="human", write_sequence=offset+1,
                    request_id="invented-final-mark", decision_id=uid(99))
    shared = dict(command="decide", request_id=decision["request_id"])
    return decision, [dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                      written=[{"kind": "decision", "id": uid(99)}])]


def matches(writes, exposures):
    decision, anchor = decision_receipt()
    writes = anchor + writes
    return opening_receipts_match(writes, exposures, decision=decision, read_sequence=len(writes),
                                  fit_requests=("selected-fit", "reference-fit"))


@pytest.mark.parametrize("count", range(6))
def test_ordered_prefix(count):
    writes, exposures = metadata()
    assert matches(writes[:2*count], exposures[:max(0, count-2)])


def test_interrupted_foreign_retry_and_extra_writes():
    writes, exposures = metadata()
    for i in range(5):
        assert not matches(writes[:2*i+1], exposures[:max(0, i-2)])
        damaged = deepcopy(writes)
        damaged[2*i+1]["outcome"] = "failed"
        assert not matches(damaged, exposures)
    assert not matches(writes + writes[:2], exposures)
    assert not matches(writes[2:4] + writes[:2] + writes[4:], exposures)
    assert not matches(writes, exposures + exposures[:1])


def test_foreign_exposure_and_reused_ids():
    writes, exposures = metadata()
    for field in ("freeze_id", "entry_id", "attempt_ids", "assessment_ids", "comparison_ids"):
        damaged = deepcopy(exposures)
        damaged[-1][field] = exposures[0][field] if field != "freeze_id" else uid(12)
        assert not matches(writes, damaged)
    writes[3]["written"][0]["id"] = uid(1)
    assert not matches(writes[:4], [])


def test_stale_cursor_prior_exposure_and_prior_claim():
    writes, exposures = metadata()
    def check(history, offset, cursor):
        decision, anchor = decision_receipt(offset)
        history = history[:offset] + anchor + history[offset:]
        return opening_receipts_match(history, [], decision=decision, read_sequence=cursor + 2,
                                      fit_requests=("selected-fit", "reference-fit"))
    assert not check(writes[:2], 0, 0)
    assert not check(writes[:2] + writes[:2], 2, 4)
    assert not check(writes[:6], 6, 6)


@pytest.mark.parametrize("field,value", [("author", "proxy"), ("question_id", "journey:model_choice"),
                                         ("write_sequence", True), ("decision_id", uid(20))])
def test_wrong_decision_anchor(field, value):
    decision, anchor = decision_receipt()
    decision[field] = value
    assert not opening_receipts_match(anchor, [], decision=decision, read_sequence=2,
                                      fit_requests=("selected-fit", "reference-fit"))


@pytest.mark.parametrize("replacement", [None, {}, {"phase": "end"}, {"outcome": "unknown"}])
def test_malformed_receipts(replacement):
    writes, exposures = metadata()
    writes[5] = replacement
    assert not matches(writes, exposures)


def opening_context(slot="fit.linear", config="linear"):
    from hypotrail.ml.tabular.final_opening import OpeningChoice
    choice = OpeningChoice('{"model":"' + slot + '","rule":null}', config, "r1", uid(22), uid(21))
    records = []
    journal = []
    for i, (name, identifier, option) in enumerate((
        ("success_criterion", 21, "mae:0.1"), ("model_choice", 22, slot), ("final_test", 23, choice.option_id)
    )):
        record = dict(kind="decision", schema_version="decision/2", decision_id=uid(identifier),
                      revision="r1", request_id=f"invented-{i}", read_sequence=2*i, write_sequence=2*i+1,
                      question_id="journey:" + name, option_id=option, author="proxy", source="invented",
                      question="Synthetic question", option="Synthetic option", words=None, cited_ids=["r1"])
        records.append(record)
        shared = dict(command="decide", request_id=record["request_id"])
        journal.extend([dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                            written=[{"kind": "decision", "id": uid(identifier)}])])
    records[-1].update(author="human", source=None, cited_ids=sorted(["r1", uid(21), uid(22)]))
    return dict(choice=choice, confirmed_opening=deepcopy(records[-1]), records=records, journal=journal,
                exposures=[], read_sequence=len(journal))


def test_verified_opening_derives_distinct_fit_roles_even_when_baseline_is_selected():
    from hypotrail.ml.tabular.final_opening import opening_fit_requests
    kwargs = opening_context("fit.baseline", "mean_baseline")
    pair = opening_fit_requests(**kwargs)
    assert pair and len(set(pair)) == 2
    assert pair == opening_fit_requests(**kwargs)
    assert pair != opening_fit_requests(**opening_context())
    writes, exposures = metadata()
    for i in range(4):
        writes[i]["request_id"] = pair[i // 2]
    for count in range(1, 6):
        journal = kwargs["journal"] + writes[:2*count]
        assert opening_fit_requests(**{**kwargs, "journal": journal, "read_sequence": len(journal),
                                       "exposures": exposures[:max(0, count-2)]}) == pair
    writes[0]["request_id"] = "foreign-fit"
    assert opening_fit_requests(**{**kwargs, "journal": kwargs["journal"] + writes,
                                   "read_sequence": 16, "exposures": exposures}) is None


@pytest.mark.parametrize("change", ["proxy", "foreign_confirmation", "missing_confirmation", "wrong_citations",
                                    "stale_cursor", "option", "revision", "another_opening", "omitted_record"])
def test_unconfirmed_or_mismatched_opening_yields_no_fit_ids(change):
    from hypotrail.ml.tabular.final_opening import opening_fit_requests
    kwargs = opening_context()
    opening = kwargs["records"][-1]
    if change == "proxy":
        opening["author"] = "proxy"
    elif change == "wrong_citations":
        opening["cited_ids"] = ["r1"]
    elif change == "stale_cursor":
        opening["read_sequence"] = 2
    elif change == "option":
        opening["option_id"] = "fit.linear"
    elif change == "revision":
        opening["revision"] = "r2"
    elif change == "another_opening":
        kwargs["records"][0]["question_id"] = "journey:final_test"
    elif change == "omitted_record":
        del kwargs["records"][0]
    if change == "foreign_confirmation":
        kwargs["confirmed_opening"]["request_id"] = "another-request"
    elif change == "missing_confirmation":
        kwargs["confirmed_opening"] = None
    else:
        kwargs["confirmed_opening"] = deepcopy(opening)
    assert opening_fit_requests(**kwargs) is None


def test_reused_opening_request_identity_fails_with_matching_receipts():
    from hypotrail.ml.tabular.final_opening import opening_fit_requests
    kwargs = opening_context()
    opening = kwargs["records"][-1]
    opening["request_id"] = kwargs["records"][0]["request_id"]
    for entry in kwargs["journal"][-2:]:
        entry["request_id"] = opening["request_id"]
    kwargs["confirmed_opening"] = deepcopy(opening)
    assert opening_fit_requests(**kwargs) is None


def insert_before_opening(context, entries):
    opening = context["records"][-1]
    opening["write_sequence"] += len(entries)
    opening["read_sequence"] += len(entries)
    context["journal"][-2:-2] = entries
    context["read_sequence"] += len(entries)
    context["confirmed_opening"] = deepcopy(opening)


def test_completed_development_write_between_model_and_opening():
    from hypotrail.ml.tabular.final_opening import opening_fit_requests
    kwargs = opening_context()
    expected = opening_fit_requests(**kwargs)
    assert expected is not None
    shared = dict(command="assess", request_id=None)
    insert_before_opening(kwargs, [dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                                   written=[{"kind": "assessment", "id": uid(30)}])])
    assert opening_fit_requests(**kwargs) == expected


@pytest.mark.parametrize("superseded", [0, 1], ids=["criterion", "model_choice"])
def test_newer_dependency_before_opening_invalidates_previous_choice(superseded):
    from hypotrail.ml.tabular.final_opening import opening_fit_requests
    kwargs = opening_context()
    replacement = dict(kwargs["records"][superseded], decision_id=uid(30), write_sequence=5,
                       read_sequence=4, request_id="synthetic-replacement")
    shared = dict(command="decide", request_id=replacement["request_id"])
    insert_before_opening(kwargs, [dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                                   written=[{"kind": "decision", "id": replacement["decision_id"]}])])
    kwargs["records"].insert(-1, replacement)
    assert opening_fit_requests(**kwargs) is None


@pytest.mark.parametrize("completed_slots", [0, 1, 4, 5])
def test_final_citations_require_the_complete_opening(completed_slots):
    from hypotrail.ml.tabular.final_opening import completed_opening_citations

    context = completed_context(completed_slots)
    expected = (uid(7), uid(9), uid(11)) if completed_slots == 5 else None
    assert completed_opening_citations(**context) == expected


def completed_context(slots=5):
    from hypotrail.ml.tabular.final_opening import opening_fit_requests

    context = opening_context()
    identities = opening_fit_requests(**context)
    writes, exposures = metadata()
    for i in range(4):
        writes[i]["request_id"] = identities[i // 2]
    context["journal"].extend(writes[:2 * slots])
    context["exposures"] = exposures[:max(0, slots - 2)]
    context["read_sequence"] = len(context["journal"])
    return context


def append_decision(context, name, option, identifier):
    sequence = context["read_sequence"]
    record = dict(context["records"][0], decision_id=uid(identifier), write_sequence=sequence + 1,
                  read_sequence=sequence, request_id=f"invented-{identifier}", question_id=f"journey:{name}",
                  option_id=option)
    shared = dict(command="decide", request_id=record["request_id"])
    context["records"].append(record)
    context["journal"].extend([dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                              written=[{"kind": "decision", "id": record["decision_id"]}])])
    context["read_sequence"] += 2


def test_later_criterion_and_model_do_not_replace_the_measured_opening():
    from hypotrail.ml.tabular.final_opening import completed_opening_citations, opening_fit_requests

    context = completed_context()
    append_decision(context, "success_criterion", "mae:0.2", 30)
    append_decision(context, "model_choice", "fit.baseline", 31)

    assert opening_fit_requests(**context) is None
    assert completed_opening_citations(**context) == (uid(7), uid(9), uid(11))


@pytest.mark.parametrize("invalid", ["second_opening", "invalid_receipt", "extra_exposure", "missing_witness", "foreign_assessment"])
def test_final_citations_refuse_an_invalid_completed_snapshot(invalid):
    from hypotrail.ml.tabular.final_opening import completed_opening_citations

    context = completed_context()
    if invalid == "second_opening":
        append_decision(context, "final_test", context["choice"].option_id, 30)
    elif invalid == "invalid_receipt":
        append_decision(context, "success_criterion", "mae:0.2", 30)
        context["journal"][-1]["written"][0]["id"] = uid(33)
    elif invalid == "extra_exposure":
        context["exposures"].append(deepcopy(context["exposures"][-1]))
    elif invalid == "missing_witness":
        context["confirmed_opening"] = None
    else:
        context["exposures"][0]["assessment_ids"] = [uid(9)]
    assert completed_opening_citations(**context) is None


@pytest.mark.parametrize(("kind", "identifier"), [
    ("attempt", uid(1)), ("assessment", uid(7)), ("comparison", uid(11)), ("assessment", uid(11)),
])
def test_later_receipts_cannot_remint_the_opening_records(kind, identifier):
    from hypotrail.ml.tabular.final_opening import completed_opening_citations

    context = completed_context()
    command = {"attempt": "run ml", "assessment": "assess", "comparison": "compare"}[kind]
    shared = dict(command=command, request_id=None)
    context["journal"].extend([dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                              written=[{"kind": kind, "id": identifier}])])
    context["read_sequence"] += 2

    assert completed_opening_citations(**context) is None


def test_locked_read_projects_only_owned_opening_metadata(tmp_path, monkeypatch):
    from hypotrail.core import canonical, exposure, lock, write_journal
    from hypotrail.ml.tabular import models_records

    context = completed_context()
    spec = {
        "domain": "regression", "revision": "r1", "revision_number": 1, "study_id": "synthetic-study",
        "protocol_digest": "a" * 64,
    }
    monkeypatch.setattr(models_records.layout, "read_owned_spec", lambda study: spec)
    journal_folder = tmp_path / write_journal.JOURNAL_DIR
    journal_folder.mkdir()
    for index, row in enumerate(context["journal"], 1):
        (journal_folder / f"{index:06d}.json").write_bytes(canonical.dumps(row))

    def verified_records(study, entries):
        assert study == tmp_path and entries == context["journal"]
        return {record["decision_id"]: record for record in context["records"]}

    monkeypatch.setattr(models_records, "verified_decision_index", verified_records)
    exposures = tmp_path / exposure.JOURNAL_DIR
    exposures.mkdir()
    for i, record in enumerate(context["exposures"], 1):
        (exposures / f'{i:06d}-{record["entry_id"]}.json').write_bytes(canonical.dumps(record))
    relative_freeze = exposure.freeze_path(1)
    frozen = tmp_path / relative_freeze
    frozen.parent.mkdir(parents=True)
    freeze_record = dict(
        kind="freeze", schema_version="freeze/1", freeze_id=uid(5), study_id=spec["study_id"], revision_number=1,
        protocol_digest="a" * 64, dataset_source="study_copy", configuration_digests={},
        environment={"python": "3.13", "dependency_lock_sha256": None},
        code={"revision": "a" * 40, "dirty": False}, recorded_at="2026-01-01T00:00:00Z",
    )
    frozen.write_bytes(canonical.dumps(freeze_record))
    comparison_path = f"comparisons/{uid(11)}/comparison.json"
    comparison = tmp_path / comparison_path
    comparison.parent.mkdir(parents=True)
    roles = {"control_assessment_id": uid(9), "candidate_assessment_id": uid(7)}
    record = {
        "kind": "comparison", "schema_version": "comparison/1", "comparison_id": uid(11),
        "left_assessment_id": uid(9), "right_assessment_id": uid(7), "roles": roles,
        "comparability": {"status": "compatible", "checks": []},
        "population_ref": {
            "path": f"comparisons/{uid(11)}/population.json", "sha256": "a" * 64,
            "size_bytes": 1, "media_type": "application/json", "role": "comparison_population",
        },
        "paired_deltas_ref": None, "coverage": {}, "limitations": [],
    }
    comparison.write_bytes(canonical.dumps(record))
    read = models_records._owned_bytes

    def metadata_only(study, relative):
        assert relative in (relative_freeze, comparison_path) or relative.startswith(
            (f"{exposure.JOURNAL_DIR}/", f"{write_journal.JOURNAL_DIR}/"),
        )
        return read(study, relative)

    monkeypatch.setattr(models_records, "_owned_bytes", metadata_only)
    inputs = {name: context[name] for name in ("choice", "confirmed_opening", "read_sequence")}
    original = context["journal"][:context["confirmed_opening"]["read_sequence"]]
    inputs["preview_digest"] = canonical.digest([spec["study_id"], original])
    (tmp_path / lock.LOCK_FILE).touch()
    with lock.reader_lock(tmp_path):
        assert models_records.completed_final_citations_under_lock(tmp_path, **inputs) == models_records.CompletedFinal(
            context["confirmed_opening"]["decision_id"], (uid(7), uid(9), uid(11)),
            context["confirmed_opening"]["write_sequence"], canonical.digest([spec["study_id"], context["journal"]]),
        )
        assert models_records.completed_final_summary_under_lock(
            tmp_path, **inputs, comparison_sha256=canonical.digest(record),
        ) is None
        interval = {"low": 0.1, "high": 0.8}
        paired = {metric: {"point": 0.5, **interval} for metric in ("mae", "rmse")}
        metrics = {
            "mae": 3.25, "rmse": 4.0, "mean_residual": 0.0,
            "intervals": {"mae": interval, "rmse": interval},
        }
        aggregate = {
            **record, "tabular": {
                "method": "paired percentile bootstrap over validation rows", "level": 0.95, "replicates": 10,
                "seed": 20, "differences": paired, "relative_reductions": paired,
                "models": {"control": {**metrics, "configuration": "mean_baseline"},
                           "candidate": {**metrics, "configuration": "linear"}},
            },
        }
        manifest = canonical.dumps(aggregate)
        comparison.write_bytes(manifest)
        digest = canonical.sha256_hex(manifest)
        summary = models_records.completed_final_summary_under_lock(tmp_path, **inputs, comparison_sha256=digest)
        assert summary.opening.citations == (uid(7), uid(9), uid(11))
        assert models_records.completed_final_summary_under_lock(tmp_path, **inputs, comparison_sha256=None) is None
        assert summary.comparison == {
            "comparison_id": uid(11), "tabular": {
                "models": {"control": {"configuration": "mean_baseline"},
                           "candidate": {"configuration": "linear", "mae": 3.25}},
                "relative_reductions": {"mae": paired["mae"]},
            },
        }
        comparison.write_bytes(manifest + b"\n")
        assert models_records.completed_final_summary_under_lock(tmp_path, **inputs, comparison_sha256=digest) is None
        changed = deepcopy(aggregate)
        changed["tabular"]["models"]["candidate"]["mae"] = 2.0
        comparison.write_bytes(canonical.dumps(changed))
        assert models_records.completed_final_summary_under_lock(tmp_path, **inputs, comparison_sha256=digest) is None
        changed["tabular"]["models"]["candidate"]["configuration"] = "ridge"
        comparison.write_bytes(canonical.dumps(changed))
        assert models_records.completed_final_summary_under_lock(
            tmp_path, **inputs, comparison_sha256=canonical.digest(changed),
        ) is None
        comparison.write_bytes(canonical.dumps(record))
        foreign = canonical.digest(["different-study", original])
        assert models_records.completed_final_citations_under_lock(tmp_path, **{**inputs, "preview_digest": foreign}) is None
        first_write = journal_folder / "000001.json"
        foreign_name = first_write.with_name("000000.json")
        first_write.rename(foreign_name)
        assert models_records.completed_final_citations_under_lock(tmp_path, **inputs) is None
        foreign_name.rename(first_write)
        for invalid in (
            dict(record, left_assessment_id=uid(7), right_assessment_id=uid(9)),
            dict(record, roles={"control_assessment_id": uid(7), "candidate_assessment_id": uid(9)}),
            dict(record, comparability={"status": "descriptive_only", "checks": []}),
        ):
            comparison.write_bytes(canonical.dumps(invalid))
            assert models_records.completed_final_citations_under_lock(tmp_path, **inputs) is None
        comparison.write_bytes(canonical.dumps(record))
        for invalid in (
            dict(freeze_record, freeze_id=uid(50)),
            dict(freeze_record, protocol_digest="b" * 64),
        ):
            frozen.write_bytes(canonical.dumps(invalid))
            assert models_records.completed_final_citations_under_lock(tmp_path, **inputs) is None
        frozen.write_bytes(canonical.dumps(freeze_record))
        first, = exposures.glob("000001-*")
        first.rename(exposures / first.name.replace("000001", "000000", 1))
        assert models_records.completed_final_citations_under_lock(tmp_path, **inputs) is None


def test_locked_read_refuses_a_protected_study_before_its_metadata(tmp_path, monkeypatch):
    from hypotrail.core import lock
    from hypotrail.core.errors import InvalidInputError
    from hypotrail.ml.tabular import models_records

    monkeypatch.setattr(models_records.layout, "read_owned_spec", lambda study: {"domain": "ranking", "partition": "held_out"})
    monkeypatch.setattr(models_records, "_owned_record_names", lambda *_: pytest.fail("metadata reached"))
    context = opening_context()
    inputs = {name: context[name] for name in ("choice", "confirmed_opening", "read_sequence")}
    (tmp_path / lock.LOCK_FILE).touch()
    with lock.reader_lock(tmp_path), pytest.raises(InvalidInputError):
        models_records.completed_final_citations_under_lock(tmp_path, **inputs, preview_digest="synthetic")


@pytest.mark.parametrize("folder", ["write_journal", "decisions", "exposures"])
def test_final_metadata_inventory_refuses_linked_directories(tmp_path, folder):
    from hypotrail.core.errors import IntegrityError
    from hypotrail.ml.tabular.models_records import _owned_record_names

    study = tmp_path / "study"
    study.mkdir()
    assert _owned_record_names(study, folder) == []
    external = tmp_path / "synthetic-external"
    external.mkdir()
    (external / "000001.json").touch()
    (study / folder).symlink_to(external, target_is_directory=True)
    with pytest.raises(IntegrityError):
        _owned_record_names(study, folder)


def test_choice_replay_preserves_journal_positions_around_verified_opening(monkeypatch):
    from types import SimpleNamespace

    from hypotrail.core import canonical
    from hypotrail.core.errors import IntegrityError
    from hypotrail.ml.tabular import models_records
    from hypotrail.ml.tabular.final_opening import completed_opening_citations, opening_fit_requests

    context = opening_context()
    measure = dict(context["records"][0], question_id="journey:error_metric", option_id="mae",
                   decision_id=uid(20), request_id="synthetic-measure")
    for record in context["records"]:
        record["read_sequence"] += 2
        record["write_sequence"] += 2
    comparisons = [uid(40), uid(41)]
    context["records"][0]["option_id"] = "mae_reduction:0.1"
    context["records"][1]["cited_ids"] = sorted(["r1", *comparisons])
    context["records"].insert(0, measure)
    anchor = {"command": "decide", "request_id": measure["request_id"]}
    context["journal"][:0] = [
        dict(anchor, phase="begin"),
        dict(anchor, phase="end", outcome="completed", written=[{"kind": "decision", "id": uid(20)}]),
    ]
    context["confirmed_opening"] = deepcopy(context["records"][-1])
    context["read_sequence"] = len(context["journal"])
    requests = opening_fit_requests(**context)
    writes, exposures = metadata()
    for index in range(4):
        writes[index]["request_id"] = requests[index // 2]
    context["journal"].extend(writes)
    context["exposures"] = exposures
    context["read_sequence"] = len(context["journal"])
    append_decision(context, "success_criterion", "mae_reduction:0.2", 30)

    evidence = SimpleNamespace(
        study=None, spec={"revision": "r1", "study_id": "synthetic-study"}, continuation={"write_sequence": 4},
        declaration={"error_metrics": ["mae"], "target_unit": "mpg",
                     "brief": {"current_method_error": {"measure": "mae", "unit": "mpg", "value": 7}}},
    )
    monkeypatch.setattr(models_records, "verified_decision_index",
                        lambda study, entries: {row["decision_id"]: row for row in context["records"]})

    def verified_opening():
        citations = completed_opening_citations(**context)
        assert citations == (uid(7), uid(9), uid(11))
        opening = context["confirmed_opening"]
        return models_records.CompletedFinal(opening["decision_id"], citations, opening["write_sequence"],
                                            canonical.digest([evidence.spec["study_id"], context["journal"]]))

    def replay(opening=None):
        return models_records._choice_state(evidence, context["journal"], "mae", 4, comparisons, completed_final=opening)

    opening = verified_opening()
    criterion, prior_choice, active, conclusion = replay(opening)
    assert conclusion is None
    assert criterion["decision_id"] == uid(30) and criterion["value"]["min_share"] == 0.2
    assert prior_choice["decision_id"] == uid(22) and not active

    append_decision(context, "model_choice", "fit.baseline", 31)
    context["records"][-1]["cited_ids"] = sorted(["r1", *comparisons])
    with pytest.raises(IntegrityError):
        replay(opening)
    refreshed = verified_opening()
    _, current, active, conclusion = replay(refreshed)
    assert conclusion is None
    assert current["decision_id"] == uid(31) and active

    for invalid in (None, refreshed._replace(write_sequence=5), refreshed._replace(decision_id=uid(24))):
        with pytest.raises(IntegrityError):
            replay(invalid)

    with monkeypatch.context() as other:
        other.setitem(evidence.spec, "study_id", "another-synthetic-study")
        with pytest.raises(IntegrityError):
            replay(refreshed)
    with monkeypatch.context() as wrong_basis:
        wrong_basis.setitem(context["records"][3], "cited_ids", ["r1", uid(20), uid(22)])
        with pytest.raises(IntegrityError):
            replay(refreshed)

    append_decision(context, "conclusion", "keep_baseline", 32)
    conclusion_record = context["records"][-1]
    conclusion_record.update(author="human", source=None)
    conclusion_record["cited_ids"] = sorted(["r1", *refreshed.citations])
    verified = verified_opening()
    _, _, active, conclusion = replay(verified)
    assert active and conclusion["decision_id"] == uid(32) and conclusion["applies"]
    for change in (
        {"cited_ids": ["r1", uid(7), uid(9)]}, {"option_id": "adopt_model"},
        {"author": "proxy", "source": "Synthetic fixture"}, {"source": "delegated: journey default"},
    ):
        with monkeypatch.context() as rejected:
            for key, value in change.items():
                rejected.setitem(conclusion_record, key, value)
            with pytest.raises(IntegrityError):
                replay(verified)

    append_decision(context, "success_criterion", "mae_reduction:0.05", 33)
    _, _, active, prior_conclusion = replay(verified_opening())
    assert not active and prior_conclusion["decision_id"] == uid(32)


@pytest.mark.parametrize(("slots", "command", "inputs"), [
    (0, "run ml", ("linear",)),
    (1, "run ml", ("mean_baseline",)),
    (2, "assess", (uid(2),)),
    (3, "assess", (uid(4),)),
    (4, "compare", (uid(9), uid(7))),
])
def test_opening_plan_returns_only_the_next_command(slots, command, inputs):
    from hypotrail.ml.tabular.final_opening import next_opening_step, opening_fit_requests

    context = completed_context(slots)
    requests = opening_fit_requests(**context)
    step = next_opening_step(**context)
    assert (step.command, step.inputs, step.read_sequence) == (command, inputs, context["read_sequence"])
    assert step.request_id == (requests[slots] if slots < 2 else None)


@pytest.mark.parametrize("change", ["complete", "interrupted", "unconfirmed", "foreign_receipt", "stale"])
def test_opening_plan_refuses_to_replay_or_advance_unverified_prefixes(change):
    from hypotrail.ml.tabular.final_opening import next_opening_step

    context = completed_context(5 if change == "complete" else 4)
    if change == "interrupted":
        context["journal"].append({"phase": "begin", "command": "compare", "request_id": None})
        context["read_sequence"] += 1
    elif change == "unconfirmed":
        context["confirmed_opening"] = None
    elif change == "foreign_receipt":
        context["exposures"][-1]["assessment_ids"] = [uid(7)]
    elif change == "stale":
        context["read_sequence"] -= 2
    assert next_opening_step(**context) is None


@pytest.mark.parametrize("slots", [0, 2, 3, 4, 5])
def test_locked_opening_step_uses_owned_metadata_and_preview_identity(tmp_path, monkeypatch, slots):
    from hypotrail.core import canonical, decisions, exposure, lock, write_journal
    from hypotrail.ml.tabular import models_records

    context = completed_context(slots)
    spec = {
        "domain": "regression", "revision": "r1", "revision_number": 1, "study_id": "synthetic-study",
        "protocol_digest": "a" * 64,
    }
    monkeypatch.setattr(models_records.layout, "read_owned_spec", lambda _: spec)
    records = {}
    for folder, rows, suffix in (
        (write_journal.JOURNAL_DIR, context["journal"], None),
        (decisions.DECISIONS_DIR, context["records"], "decision_id"),
        (exposure.JOURNAL_DIR, context["exposures"], "entry_id"),
    ):
        (tmp_path / folder).mkdir()
        for index, row in enumerate(rows, 1):
            identifier = f"-{row[suffix]}" if suffix else ""
            records[f"{folder}/{index:06d}{identifier}.json"] = row
    freeze_path = exposure.freeze_path(1)
    freeze_record = dict(
        kind="freeze", schema_version="freeze/1", freeze_id=uid(5), study_id=spec["study_id"], revision_number=1,
        protocol_digest=spec["protocol_digest"], dataset_source="study_copy", configuration_digests={},
        environment={"python": "3.13", "dependency_lock_sha256": None},
        code={"revision": "a" * 40, "dirty": False}, recorded_at="2026-01-01T00:00:00Z",
    )
    if context["exposures"]:
        records[freeze_path] = freeze_record
    for relative, record in records.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(canonical.dumps(record))

    real_read = models_records._owned_record

    def metadata_only(study, relative):
        assert relative in records
        return real_read(study, relative)

    monkeypatch.setattr(models_records, "_owned_record", metadata_only)
    inputs = {name: context[name] for name in ("choice", "confirmed_opening", "read_sequence")}
    preview = context["journal"][:context["confirmed_opening"]["read_sequence"]]
    inputs["preview_digest"] = canonical.digest([spec["study_id"], preview])
    expected = {
        0: ("run ml", ("linear",)), 2: ("assess", (uid(2),)), 3: ("assess", (uid(4),)),
        4: ("compare", (uid(9), uid(7))), 5: None,
    }
    (tmp_path / lock.LOCK_FILE).touch()
    with lock.writer_lock(tmp_path):
        step = models_records.opening_step_under_lock(tmp_path, **inputs)
        assert ((step.command, step.inputs) if step else None) == expected[slots]
        foreign = canonical.digest(["foreign-study", preview])
        assert models_records.opening_step_under_lock(tmp_path, **{**inputs, "preview_digest": foreign}) is None
        assert models_records.opening_step_under_lock(tmp_path, **{**inputs, "read_sequence": len(context["journal"]) - 2}) is None
        frozen = tmp_path / freeze_path
        if slots == 2:
            frozen.parent.mkdir(parents=True)
            frozen.write_bytes(canonical.dumps(freeze_record))
            assert models_records.opening_step_under_lock(tmp_path, **inputs) is None
            frozen.unlink()
            frozen.symlink_to("absent-freeze.json")
            assert models_records.opening_step_under_lock(tmp_path, **inputs) is None
            frozen.unlink()
        if 2 < slots < 5:
            frozen.write_bytes(canonical.dumps({**freeze_record, "protocol_digest": "b" * 64}))
            assert models_records.opening_step_under_lock(tmp_path, **inputs) is None
            frozen.write_bytes(canonical.dumps(freeze_record))
        first = tmp_path / write_journal.JOURNAL_DIR / "000001.json"
        first.rename(first.with_name("000000.json"))
        assert models_records.opening_step_under_lock(tmp_path, **inputs) is None


def test_locked_opening_step_refuses_protected_study_before_journal(tmp_path, monkeypatch):
    from hypotrail.core.errors import InvalidInputError
    from hypotrail.ml.tabular import models_records

    monkeypatch.setattr(models_records.layout, "read_owned_spec", lambda _: {"domain": "ranking", "partition": "held_out"})
    monkeypatch.setattr(models_records, "_owned_record_names", lambda *_: pytest.fail("Journal inventory reached"))
    context = opening_context()
    inputs = {name: context[name] for name in ("choice", "confirmed_opening", "read_sequence")}
    with pytest.raises(InvalidInputError):
        models_records.opening_step_under_lock(tmp_path, **inputs, preview_digest="synthetic")
