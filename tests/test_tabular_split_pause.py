"""Read the approved Split pause after synthetic proxy framing Decisions."""

import csv
import hashlib
import json

import pytest
from _study_helpers import ROOT, run_cli, run_json, without_path_words
from test_tabular_feature_availability import _feature_arguments, _read
from test_tabular_init import members_ref, tabular_inputs
from test_tabular_prediction_time import _continue_from_data_card, _prediction_time_arguments
from test_tabular_run import authorize_export

from hypotrail import cli
from hypotrail.core import decisions, explorations, exposure, lock, study_write, write_journal
from hypotrail.core import study as layout


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/04-split-pause.json"
CHAT = REFERENCE.with_name("04-split.chat.json")


def _split_inputs(tmp_path, *, folds=5, order="model_year", metric_fields=None, development_rows=None, sealed_rows=1):
    examples, workload, memberships = tabular_inputs(tmp_path, ordered_split=order is not None)
    development_rows = folds if development_rows is None else development_rows
    rows = [
        "row_id,partition,fold",
        *(f"synthetic-development-{index + 1},dev,{index % folds + 1}" for index in range(development_rows)),
        *(f"synthetic-sealed-membership-{index + 1},public_check," for index in range(sealed_rows)),
    ]
    payload = ("\n".join(rows) + "\n").encode()
    declaration = json.loads(workload.read_bytes())
    if order is not None:
        if order not in declaration["columns"]:
            declaration["columns"][order] = declaration["columns"]["model_year"]
        declaration["split_order_column"] = order
    declaration["memberships"] = {
        "sha256": hashlib.sha256(payload).hexdigest(), "dev": development_rows, "public_check": sealed_rows, "folds": folds,
    }
    declaration.update(metric_fields or {})
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    memberships.write_bytes(payload)
    return examples, workload, memberships


def _reach_split(tmp_path, **declaration):
    study = tmp_path / "study"
    spec = _continue_from_data_card(study, _split_inputs(tmp_path / "inputs", **declaration))
    for arguments in (_prediction_time_arguments, _feature_arguments):
        code, answer, err = run_json(*arguments(study, _read(study)))
        assert code == 0 and err == ""
        assert answer["decision"]["author"] == "proxy"
    return study, spec


@pytest.mark.parametrize(("development_rows", "sealed_rows"), ((318, 80), (13, 7)))
def test_current_split_matches_the_approved_pause_without_opening_memberships(
    tmp_path, monkeypatch, development_rows, sealed_rows,
):
    study, spec = _reach_split(tmp_path, development_rows=development_rows, sealed_rows=sealed_rows)
    (study / members_ref(spec)["path"]).unlink()
    (tmp_path / "inputs/examples/auto_mpg/workload.json").unlink()
    before = write_journal.entries(study)
    exposures = exposure.entries(study)

    def fail_lock(*_args, **_kwargs):
        pytest.fail("Reading the split must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == ""
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    chat = json.loads(CHAT.read_bytes())
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "split", "n": 4}
    assert read["steps"]["recap"] == expected["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 4}
    assert pause["kind"] == old_pause["kind"]
    assert pause["question"] == old_pause["question"]
    assert pause["options"] == [
        {
            "id": option, "label": old_pause["option_labels"][option],
            "recommended": option == old_pause["recommended_option"],
            **({"description": old_pause["proposal_text"]} if option == "adopt" else {}),
        }
        for option in old_pause["options"]
    ]
    assert pause["value"]["id"] == "declared"
    assert "".join(segment["text"] for segment in pause["value"]["words"]) == old_pause["proposal_text"]
    proposal = "".join(segment["text"] for segment in pause["proposal"])
    assert proposal == expected["junior_digest"] == chat[1]["parts"][1]["text"]
    reference_evidence = chat[0]["parts"][1]["text"]
    assert "".join(segment["text"] for segment in pause["digest"]) == reference_evidence.replace(
        "318 rows", f"{development_rows} rows",
    ).replace("80 rows", f"{sealed_rows} rows")
    workload_ref = layout.tabular_workload_ref(spec)
    workload_id, = [entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload_ref]
    assert [segment for segment in pause["digest"] if "record_id" in segment] == [
        {"text": str(value), "path": f"memberships.{field}", "record_id": workload_id, "value": value, "format": "int"}
        for field, value in (("dev", development_rows), ("folds", 5), ("folds", 5), ("public_check", sealed_rows))
    ]
    assert pause["recommended"] is None
    assert "".join(segment["text"] for segment in pause["explain"]) == "\n\n".join(
        part["text"] for part in chat[2]["explain"] if part["k"] == "eng"
    )
    assert pause["cited_ids"] == [spec["revision"]]
    assert pause["then"] is None
    assert len(output.encode("utf-8")) <= 6000

    reached = read["steps"]
    assert reached["total"] == 14
    assert [(row["step"], row["state"]) for row in reached["list"]] == [
        ("discover_data", "done"), ("prediction_time", "done"), ("feature_availability", "done"), ("split", "current"),
    ]
    path = _read(study, "path")
    full = _read(study, "all")
    assert full["pause"] == pause
    for complete in (path["steps"], full["steps"]):
        assert len(complete["list"]) == complete["total"] == 14
        assert complete == path["steps"]
        assert without_path_words(reached) == without_path_words({**complete, "list": complete["list"][:4]})
        assert complete["list"][3]["results"] == []
    assert write_journal.entries(study) == before
    assert exposure.entries(study) == exposures


@pytest.mark.parametrize(("folds", "order"), ((2, "model_year"), (5, None), (5, "synthetic_other_year")))
def test_split_read_remains_blocked_for_an_unmatched_frozen_declaration(tmp_path, folds, order):
    study, _ = _reach_split(tmp_path, folds=folds, order=order)
    before = write_journal.entries(study)
    pause = _read(study)["pause"]
    assert pause["id"] == "split" and pause["kind"] == "blocked"
    assert not pause["options"] and pause["value"] is None and pause["then"] is None
    assert write_journal.entries(study) == before


def test_unoffered_split_adoption_and_advance_do_not_write(tmp_path, monkeypatch):
    study, spec = _reach_split(tmp_path)
    read = _read(study)
    pause = read["pause"]
    assert pause["kind"] == "decision"
    before = write_journal.entries(study)
    code, direct, _ = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:split", "--option-id", "adopt", "--question", pause["question"],
        "--option", "I adopt this decision", "--artifact", spec["revision"],
        "--request-id", "synthetic-split-decide", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and "recordable option" in direct["error"]["message"]

    def capture_only(_study, *, prepare_answer, **_):
        prepare_answer(None)
        pytest.fail("An unknown Split value must be refused before preparing a record")

    def fail_child(*_args, **_kwargs):
        pytest.fail("A Split preview must not start a command")

    monkeypatch.setattr(decisions, "decide", capture_only)
    monkeypatch.setattr(cli, "_advance_child", fail_child)
    code, chat, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "split", "--option", "adopt", "--value", "synthetic-unknown",
        "--channel", "chat_choice", "--request-id", "synthetic-split-answer", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and chat["error"]["code"] == "OPTION_NOT_OFFERED"
    code, advance, _ = run_json(
        "journey", "advance", "--study", study, "--request-id", "synthetic-split-advance",
        "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and advance["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == before


def _adoption(study, spec, read):
    pause = read["pause"]
    return [
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:split", "--option-id", "declared", "--question", pause["question"],
        "--option", next(option["label"] for option in pause["options"] if option["id"] == "adopt"),
        "--artifact", spec["revision"], "--request-id", "synthetic-split-decide",
        "--read-sequence", read["write_sequence"],
    ]


@pytest.mark.parametrize("picked", (True, False))
def test_split_chat_receipt_and_replay_use_the_pinned_value(tmp_path, monkeypatch, picked):
    from hypotrail.ml.tabular.journey import _LEGACY_SPLIT_RECEIPT

    study, spec = _reach_split(tmp_path)
    read = _read(study)
    old_change = REFERENCE.with_name("04-split-pause.change.json").read_bytes()
    assert hashlib.sha256(old_change).hexdigest() == "db9098ed2a350a06f8e433ab9b97011820bb14489cfb2e66e8d5932307783158"
    old_value = json.loads(old_change)["before_proposal"]["default_value"]
    assert _LEGACY_SPLIT_RECEIPT == old_value
    approved = json.loads(REFERENCE.with_name("04-split.chat.json").read_bytes())[2]["record"]
    prior = write_journal.entries(study)
    actual_decide = decisions.decide
    record = None

    def capture_only(_study, *, prepare_answer, **_):
        nonlocal record
        prepared = prepare_answer(record)
        if record is not None:
            assert all(record[key] == value for key, value in prepared.items())
            return record, True
        assert prepared["option_id"] == "declared" and prepared["question_id"] == "journey:split"
        assert prepared["cited_ids"] == [spec["revision"]] and prepared["question"] == read["pause"]["question"]
        # The real proxy Write exercises the queued refresh without persisting the captured chat Decision.
        with monkeypatch.context() as proxy:
            proxy.setattr(decisions, "decide", actual_decide)
            code, adopted, err = run_json(*_adoption(study, spec, read))
            assert code == 0 and err == ""
            assert adopted["decision"]["author"] == "proxy"
        record = {**prepared, **{
            key: adopted["decision"][key] for key in ("decision_id", "revision", "write_sequence")
        }}
        return record, False

    monkeypatch.setattr(decisions, "decide", capture_only)
    args = (
        "journey", "answer", "--study", study, "--pause", "split", "--option", "adopt",
        "--request-id", "synthetic-split-chat", "--read-sequence", read["write_sequence"],
    )
    if picked:
        args += ("--channel", "chat_choice")
        words, basis, mode = approved["capturedWords"], approved["basis"], "picked"
    else:
        words, basis, mode = f'I adopt seed {old_value["seed"]}.\n', "restated", "typed"
        args += ("--channel", "chat_relayed", "--value", "declared", "--words", words)
    code, answer, err = run_json(*args)
    assert code == 0 and err == ""
    assert answer["decision"]["words"]["texts"] == [words]
    assert answer["recorded"] == (
        f'Recorded · Split · {approved["value"]} · your words: "{words}" · {basis} · guided · '
        f'{mode} in the chat, relayed, not authenticated'
    )
    progress, _ = _split_copy()
    assert answer["pause"] is None and answer["panel_line"] is None
    assert answer["then"]["text"] == [{"text": progress}]
    code, replay, err = run_json(*args)
    assert code == 0 and err == "" and replay["replayed"]
    assert replay["recorded"] == answer["recorded"] and replay["then"] == answer["then"]
    code, conflict, _ = run_json(*args, "--value", "synthetic-other-value")
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    assert len(write_journal.entries(study)) == len(prior) + 2
    assert all(decision["author"] == "proxy" for decision in decisions.records(study))


def _authorize_split(tmp_path, monkeypatch, *, horsepower=(50, 50, 50, 50, 50), target_values=None):
    declaration = json.loads((tmp_path / "inputs/examples/auto_mpg/workload.json").read_bytes())
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        for fold, power in enumerate(horsepower, 1):
            writer.writerow({
                "row_id": f"synthetic-development-{fold}", "fold": fold,
                "mpg": "synthetic-target-must-not-be-decoded" if target_values is None else target_values[fold - 1],
                "cylinders": fold, "displacement": 100, "horsepower": power, "weight": 2100, "acceleration": 20,
                "model_year": 70 + fold, "origin": "1", "car_name": "synthetic",
            })
    authorize_export(monkeypatch, export)


def _split_copy():
    capture = json.loads(REFERENCE.with_name("04-split.chat.json").read_bytes())
    return [part["text"] for part in capture[-1]["parts"] if part["k"] == "eng"]


def _advance(study, sequence, request="synthetic-split-advance"):
    return run_json("journey", "advance", "--study", study, "--request-id", request, "--read-sequence", sequence)


def _explore(study, sequence):
    code, result, err = run_json(
        "explore", "--study", study, "--analysis", "split", "--request-id", "synthetic-earlier-split",
        "--read-sequence", sequence,
    )
    assert code == 0 and err == "", result
    return result["exploration"]["exploration_id"]


def test_current_split_adoption_advances_real_target_free_work(tmp_path, monkeypatch):
    study, spec = _reach_split(tmp_path)
    _authorize_split(tmp_path, monkeypatch)
    before = _read(study)
    prior = write_journal.entries(study)
    arguments = _adoption(study, spec, before)
    for field, value, reason in (
        ("--artifact", decisions.records(study)[0]["decision_id"], "current journey proposal"),
        ("--question", "Synthetic wrong question", "text of the current journey question"),
        ("--option", "Synthetic wrong option", "label of the current journey option"),
        ("--read-sequence", before["write_sequence"] - 1, "STUDY_CHANGED"),
    ):
        invalid = arguments.copy()
        invalid[invalid.index(field) + 1] = value
        code, refusal, _ = run_json(*invalid)
        assert code != 0 and (reason == refusal["error"]["code"] or reason in refusal["error"]["message"]), refusal
    assert write_journal.entries(study) == prior

    code, recorded, err = run_json(*arguments)
    assert code == 0 and err == "", recorded
    assert recorded["decision"]["author"] == "proxy" and not recorded["replayed"]
    assert recorded["decision"]["cited_ids"] == [spec["revision"]]
    assert recorded["decision"]["question_id"] == "journey:split"
    assert recorded["decision"]["option_id"] == "declared"
    after_decision = write_journal.entries(study)
    assert after_decision[:len(prior)] == prior and len(after_decision) == len(prior) + 2

    progress, panel = _split_copy()
    command = {"command": "explore", "arguments": ["--analysis=split"]}
    queued = _read(study)
    assert queued["pause"] is None
    assert queued["steps"]["current"] == {
        "step": "split", "n": 4,
        "work": {"text": [{"text": progress}], "commands": [command]},
    }
    assert queued["steps"]["list"][3]["state"] == "current"
    assert queued["steps"]["list"][3]["results"] == []
    assert "panel_line" not in queued["steps"]["list"][3]
    assert without_path_words(_read(study, "path")["steps"]) == without_path_words(queued["steps"])
    _assert_refreshed_answer_replay(study, queued, command, progress, monkeypatch)
    code, refused, _ = _advance(study, before["write_sequence"], "synthetic-stale-advance")
    assert code != 0 and refused["error"]["code"] == "STUDY_CHANGED", refused
    assert refused["ran"] == [] and refused["panel_line"] is None
    assert write_journal.entries(study) == after_decision

    code, advanced, err = _advance(study, queued["write_sequence"])
    assert code == 0 and err == "", advanced
    assert advanced["ran"] == [{"command": "explore", "line": progress}]
    assert advanced["panel_line"] == [{"text": panel}]
    assert advanced["not_run"] == [] and advanced["details_line"] is None
    assert advanced["write_sequence"] == queued["write_sequence"] + 2
    assert advanced["pause"]["kind"] == "decision" and advanced["pause"]["id"] == "error_metric"
    assert advanced["pause"]["panel_line"] is None
    after_split = write_journal.entries(study)
    assert after_split[:len(after_decision)] == after_decision
    begin, end = after_split[len(after_decision):]
    assert begin["command"] == end["command"] == "explore"
    assert begin["request_id"] == end["request_id"] == "synthetic-split-advance-1"
    assert end["outcome"] == write_journal.COMPLETED
    identifier = end["written"][0]["id"]
    assert end["written"] == [
        {"kind": "exploration", "id": identifier}, {"kind": "exploration_without_target", "id": identifier},
    ]
    completed = _read(study)
    assert completed["steps"]["current"] == {"step": "error_metric", "n": 5}
    assert completed["steps"]["list"][3]["state"] == "done"
    assert completed["steps"]["list"][3]["results"] == [identifier]
    assert completed["steps"]["list"][3]["panel_line"] == [{"text": panel}]
    assert completed["ledger"]["target_looks"] == 0
    code, replay, _ = run_json(*arguments)
    assert code == 0 and replay["replayed"], replay
    code, refusal, _ = _advance(study, completed["write_sequence"])
    assert code != 0 and refusal["error"]["code"] == "NOTHING_TO_ADVANCE"
    off_current = arguments.copy()
    off_current[off_current.index("--request-id") + 1] = "synthetic-off-current-split"
    off_current[off_current.index("--read-sequence") + 1] = completed["write_sequence"]
    code, refusal, _ = run_json(*off_current)
    assert code != 0 and "current journey step" in refusal["error"]["message"], refusal
    assert write_journal.entries(study) == after_split


def _assert_refreshed_answer_replay(study, queued, command, progress, monkeypatch):
    prior = next(record for record in decisions.records(study) if record["question_id"] == "journey:feature_availability")

    def capture_replay(_study, *, prepare_answer, **_):
        return {**prior, **prepare_answer(prior)}, True

    with monkeypatch.context() as patch:
        patch.setattr(decisions, "decide", capture_replay)
        code, reply, err = run_json(
            "journey", "answer", "--study", study, "--pause", "feature_availability", "--option", "adopt",
            "--value", prior["option_id"], "--channel", "chat_choice", "--request-id", "synthetic-feature-replay",
            "--read-sequence", queued["write_sequence"],
        )
    assert code == 0 and err == "" and reply["replayed"], reply
    assert reply["pause"] is None and reply["panel_line"] is None
    assert reply["then"] == {"text": [{"text": progress}], "commands": [command]}
    assert reply["recorded"].startswith("Recorded · ")


def test_split_advance_refuses_a_replay_without_the_non_target_marker(tmp_path, monkeypatch):
    study, spec = _reach_split(tmp_path)
    _authorize_split(tmp_path, monkeypatch)
    code, recorded, err = run_json(*_adoption(study, spec, _read(study)))
    assert code == 0 and err == "", recorded
    queued = _read(study)
    arguments = (
        "explore", "--study", study, "--analysis", "split", "--request-id", "synthetic-split-advance-1",
        "--read-sequence", queued["write_sequence"],
    )
    wrote = study_write.Write.wrote

    def legacy_exploration(write, kind, identifier):
        if kind == study_write.EXPLORATION:
            wrote(write, kind, identifier)

    with monkeypatch.context() as legacy:
        legacy.setattr(study_write.Write, "wrote", legacy_exploration)
        code, created, err = run_json(*arguments)
    assert code == 0 and err == "" and not created["replayed"], created
    entries = write_journal.entries(study)
    assert entries[-1]["written"] == [{"kind": "exploration", "id": created["exploration"]["exploration_id"]}]
    code, replay, err = run_json(*arguments)
    assert code == 0 and err == "" and replay == {**created, "replayed": True}, replay

    waiting = _read(study)
    assert waiting["steps"]["current"] == queued["steps"]["current"]
    code, refusal, _ = _advance(study, waiting["write_sequence"])
    assert code == 4 and refusal["error"]["code"] == "INFRASTRUCTURE_FAILURE", refusal
    assert refusal["refused"] == {"command": "explore", "started": True}
    assert refusal["ran"] == [] and refusal["panel_line"] is None
    assert write_journal.entries(study) == entries
    assert _read(study) == waiting


@pytest.mark.parametrize("damage", (None, "pin", "body", "target"))
def test_earlier_current_split_evidence_must_verify(tmp_path, monkeypatch, damage):
    study, spec = _reach_split(tmp_path)
    _authorize_split(tmp_path, monkeypatch)
    read = _read(study)
    identifier = _explore(study, read["write_sequence"])
    before = _read(study)
    assert before["pause"]["id"] == "split" and before["pause"]["kind"] == "decision"
    code, recorded, err = run_json(*_adoption(study, spec, before))
    assert code == 0 and err == "", recorded
    entries = write_journal.entries(study)
    location = study / explorations.record_path(identifier)
    if damage == "pin":
        monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", "0" * 64)
    elif damage == "body":
        location.write_bytes(location.read_bytes().replace(b'"n_rows":5', b'"n_rows":6'))
    elif damage == "target":
        location.write_bytes(location.read_bytes().replace(b'"reads_target":false', b'"reads_target":true'))

    if damage in ("pin", "target"):
        def refuse_body(_header):
            pytest.fail("An exploration with a different pin or target access must stop before opening its body")
        monkeypatch.setattr(explorations, "verify_body", refuse_body)

    code, output, err = run_json("journey", "--study", study, "--part", "pause")
    if damage is None:
        assert code == 0 and err == "", output
        assert output["pause"]["kind"] == "decision" and output["pause"]["id"] == "error_metric"
        assert output["steps"]["list"][3]["results"] == [identifier]
    else:
        assert code != 0 and output["error"]["code"] == "ARTIFACT_INTEGRITY", output
    assert write_journal.entries(study) == entries
