"""Walk the implemented journey steps against the public English T01 captures."""

import json
from pathlib import Path
import statistics

import pytest

from _study_helpers import ROOT, run_cli, run_json
from test_decide_journey import first_pause
from test_explore import STEP_NINE
from test_journey_answer import answer_arguments
from test_journey_read import REFERENCE
from test_tabular_criterion_pause import _criterion_arguments, _reach_criterion, _select_current
from test_tabular_init import initialize, inputs
from test_tabular_split_pause import _advance, _authorize_split, _split_inputs

from hypotrail import cli
from hypotrail.core import decisions, explorations, lock, study as layout, study_write, write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.tabular import card_fold, journey


def _check_framing_pause(study, name, n, *selectors):
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", *selectors, "--json")
    assert code == 0 and err == ""
    assert len(raw.encode("utf-8")) <= 6000
    read = json.loads(raw)
    next_action = json.loads(REFERENCE.with_name(name).read_bytes())["summary"]["next_action"]
    expected = next_action["pause"]
    assert read["steps"]["recap"] == next_action["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**expected["position"], "n": n}
    assert (pause["kind"], pause["question"]) == (expected["kind"], expected["question"])
    assert [(option["id"], option["label"], option["recommended"]) for option in pause["options"]] == [
        (option, expected["option_labels"][option], option == expected["recommended_option"])
        for option in expected["options"]
    ]
    return read


def _walk_native_framing(tmp_path, monkeypatch, **export_options):
    study = tmp_path / "study"
    initialize(_split_inputs(tmp_path / "inputs"), study)
    _authorize_split(tmp_path, monkeypatch, **export_options)
    framing = (
        "01-discover_data.json", "02-prediction_time-pause.json", "03-feature_availability-pause.json",
        "04-split-pause.json", "05-error_metric-pause.json", "06-success_criterion-pause.json",
    )
    for n, name in enumerate(framing, 1):
        selectors = ("--step", "current", "--value", "0.1") if n == 6 else ()
        read = _check_framing_pause(study, name, n, *selectors)
        pause = read["pause"]
        recommendation, = [option for option in pause["options"] if option["recommended"]]
        chosen = pause["value"]["id"] if pause["value"] is not None else recommendation["id"]
        code, accepted, err = run_json(
            "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
            "--question-id", f'journey:{pause["id"]}', "--option-id", chosen,
            "--question", pause["question"], "--option", recommendation["label"],
            "--artifact", pause["cited_ids"][0], "--request-id", f"synthetic-framing-walk-{n}",
            "--read-sequence", read["write_sequence"],
        )
        assert code == 0 and err == "", accepted
        assert accepted["decision"]["author"] == "proxy" and not accepted["replayed"]
        if n == 4:
            code, done, err = _advance(study, write_journal.write_sequence(study))
            assert code == 0 and err == "", done
            assert [entry["command"] for entry in done["ran"]] == ["explore"]

    code, following, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == ""
    current = following["steps"]["current"]
    assert (current["step"], current["n"]) == ("structural_eda", 7)
    assert [item["arguments"] for item in current["work"]["commands"]] == [
        ["--analysis=quality"], ["--analysis=distribution", "--column=horsepower"],
    ]
    assert [step["state"] for step in following["steps"]["list"][:6]] == ["done"] * 6
    return study


def test_native_framing_walk_matches_first_six_kept_positions(tmp_path, monkeypatch):
    _walk_native_framing(tmp_path, monkeypatch)


def _adopt_drafted_preparation(tmp_path, monkeypatch, **export_options):
    study = _walk_native_framing(tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), **export_options)
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-framing-draft")
    assert code == 0 and err == "", advanced
    entries = write_journal.entries(study)

    def unexpected_lock(*_args, **_kwargs):
        pytest.fail("Reading the preparation must not take or probe the Study lock")

    with monkeypatch.context() as patch:
        patch.setattr(lock, "writer_lock", unexpected_lock)
        patch.setattr(lock, "is_held", unexpected_lock)
        preparation = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
        code, explicit, err = run_json("journey", "--study", study, "--part", "pause", "--step", "preprocessing")
        assert code == 0 and err == "", explicit
        code, path, err = run_json("journey", "--study", study, "--part", "path")
        assert code == 0 and err == "", path
    assert write_journal.entries(study) == entries
    pause = preparation["pause"]
    assert pause == advanced["pause"] and pause["value"]["id"] == "draft"
    assert preparation["ledger"]["target_looks"] == 0
    chat = json.loads(REFERENCE.with_name("08-preprocessing.chat.json").read_bytes())
    proposal, = (part["text"] for part in chat[1]["parts"] if part["k"] == "eng")
    explain = "\n\n".join(part["text"] for part in chat[2]["explain"] if part["k"] == "eng")
    assert "".join(segment["text"] for segment in pause["digest"]) == chat[0]["parts"][1]["text"]
    assert "".join(segment["text"] for segment in pause["proposal"] or ()) == proposal
    comparison, = (part["text"] for part in chat[0]["parts"] if part.get("text", "").startswith("Comparison option"))
    assert "".join(segment["text"] for segment in pause["comparison_option"]) == comparison
    assert all(comparison not in segment["text"] for segment in pause["digest"])
    assert "".join(segment["text"] for segment in pause["explain"]) == explain
    assert explicit["pause"] == pause
    revision = decisions.records(study)[0]["revision"]
    path_steps = path["steps"]["list"]
    assert len(path_steps) == 14
    assert preparation["steps"]["list"] == [path_steps[7]]
    quality = path_steps[6]
    assert len(quality["results"]) == 2
    assert set(pause["cited_ids"]) == {revision, *quality["results"]}
    before = write_journal.write_sequence(study)
    code, accepted, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:preprocessing", "--option-id", "draft", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--request-id", "synthetic-framing-draft-adopt",
        "--read-sequence", before, *(arg for identifier in pause["cited_ids"] for arg in ("--artifact", identifier)),
    )
    assert code == 0 and err == "" and not accepted["replayed"], accepted
    assert accepted["decision"]["author"] == "proxy"
    assert accepted["decision"]["cited_ids"] == sorted(pause["cited_ids"])
    code, following, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    assert following["write_sequence"] == before + 2
    return study, following


def test_native_preparation_matches_the_approved_draft_pause(tmp_path, monkeypatch):
    _, following = _adopt_drafted_preparation(tmp_path, monkeypatch)
    assert following["steps"]["current"]["step"] == "train_eda"
    assert following["steps"]["current"]["n"] == 9
    assert following["pause"] is None


def test_native_preparation_quality_fold_is_bounded_sequence_checked_and_read_only(tmp_path, monkeypatch):
    study = _walk_native_framing(
        tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), target_values=(12, 28, 25, 36, 44),
    )
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-quality-fold")
    assert code == 0 and err == "", advanced
    code, unrelated, err = run_json(
        "explore", "--study", study, "--analysis", "distribution", "--column", "weight",
        "--request-id", "synthetic-unrelated-quality-fold", "--read-sequence", write_journal.write_sequence(study),
    )
    assert code == 0 and err == "", unrelated
    journal = write_journal.entries(study)
    sequence = write_journal.write_sequence(study)

    def unexpected_lock(*_args, **_kwargs):
        pytest.fail("Reading the Quality fold must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", unexpected_lock)
    monkeypatch.setattr(lock, "is_held", unexpected_lock)
    pause = _check_framing_pause(study, "08-preprocessing-pause.json", 8)["pause"]
    source = json.loads(REFERENCE.with_name("08-preprocessing.chat.json").read_bytes())
    reference, = (part for part in source[0]["parts"] if "fold" in part)
    assert pause["quality_fold"] == {
        "title": reference["fold"], "parts": ["first", "second"], "write_sequence": sequence,
    }
    arguments = ("journey", "--study", study, "--part", "preparation-quality", "--at-sequence")
    original_verify = explorations.verify_body
    seen = set()

    def verify_selected(header):
        purpose = header.metadata["analysis"], header.metadata["column"]
        assert purpose in {("split", None), ("quality", None), ("distribution", "horsepower")}
        seen.add(purpose)
        return original_verify(header)

    monkeypatch.setattr(explorations, "verify_body", verify_selected)
    segments = []
    for part in pause["quality_fold"]["parts"]:
        code, output, err = run_cli(*arguments, sequence, "--quality-part", part, "--json")
        assert code == 0 and err == ""
        read = json.loads(output)
        assert read["schema_version"] == "journey-preparation-quality/1"
        assert read["part"] == part and read["write_sequence"] == sequence
        assert len(output.encode("utf-8")) <= 8000
        segments.extend(read["segments"])
    text = "".join(segment["text"] for segment in segments)
    assert len(text.splitlines()) == len(reference["pre"].splitlines())
    assert text.startswith("horsepower:")
    assert any(segment.get("path") == "values.n_rows" for segment in segments)
    cited = {segment["record_id"] for segment in segments if "record_id" in segment}
    assert len(cited) == 1 and cited <= set(pause["cited_ids"])
    assert seen == {("split", None), ("quality", None), ("distribution", "horsepower")}

    code, stale, err = run_json(*arguments, sequence - 2, "--quality-part", "first")
    assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
    assert err.startswith("STUDY_CHANGED")

    original_since = write_journal.since

    def moved(folder, start, *, include_previous=False):
        if include_previous:
            return original_since(folder, start, include_previous=True)
        assert start == sequence
        return sequence + 1, []

    monkeypatch.setattr(write_journal, "since", moved)
    code, changed, err = run_json(*arguments, sequence, "--quality-part", "second")
    assert code != 0 and changed["error"]["code"] == "STUDY_CHANGED"
    assert changed["error"]["details"]["write_sequence"] == sequence + 1
    assert err.startswith("STUDY_CHANGED")
    assert write_journal.entries(study) == journal


def test_native_preparation_digest_does_not_claim_no_prior_target_look(tmp_path, monkeypatch):
    study = _walk_native_framing(
        tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), target_values=(12, 28, 25, 36, 44),
    )
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-quality-before-look")
    assert code == 0 and err == "" and advanced["pause"]["id"] == "preprocessing"
    code, looked, err = run_json(
        "explore", "--study", study, "--analysis", "target_summary",
        "--read-sequence", advanced["write_sequence"], "--request-id", "synthetic-prior-target-look",
    )
    assert code == 0 and err == "" and looked["exploration"]["reads_target"] is True
    before = write_journal.entries(study)
    read = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
    assert read["ledger"]["target_looks"] == 1
    chat = json.loads(REFERENCE.with_name("08-preprocessing.chat.json").read_bytes())
    assert "".join(segment["text"] for segment in read["pause"]["digest"]) == (
        chat[0]["parts"][1]["text"].split(" Look at the target:")[0]
    )
    assert write_journal.entries(study) == before


def test_variant_verifies_its_evidence_before_scanning_historical_looks(tmp_path, inputs, monkeypatch):
    study = tmp_path / "study"
    initialize(inputs, study)
    before = write_journal.entries(study)

    def invalid_variant(*_args):
        raise IntegrityError("ARTIFACT_INTEGRITY", "Synthetic variant evidence is invalid.", stage="artifact")

    def unexpected_looks(*_args):
        pytest.fail("The variant refusal must precede the historical look scan")

    monkeypatch.setattr(journey, "_variant_review", invalid_variant)
    monkeypatch.setattr(journey, "target_looks", unexpected_looks)
    code, refusal, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "model_variant")
    assert code != 0 and refusal["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert write_journal.entries(study) == before


def test_native_training_resumes_with_a_new_parent_and_reaches_the_approved_read(tmp_path, monkeypatch):
    targets = (12, 28, 25, 36, 44)
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=targets)
    assert queued["pause"] is None
    before = write_journal.entries(study)
    prior = len(before)
    _check_framing_pause(study, "09-train_eda-run.json", 9, "--step", "train_eda")
    chat = json.loads(REFERENCE.with_name("09-train_eda.chat.json").read_bytes())
    progress = [part["text"] for part in chat[0]["parts"] if part["k"] == "eng" and part["text"].startswith("Next: ")]
    real_child = cli._advance_child
    attempted = []

    def interrupted(arguments):
        attempted.append(arguments)
        if len(attempted) == 9:
            return 3, {"ok": False, "error": {"code": "ARTIFACT_INTEGRITY", "message": "Synthetic interruption."}}
        return real_child(arguments)

    with monkeypatch.context() as work:
        work.setattr(cli, "_advance_child", interrupted)
        code, partial, _ = _advance(study, prior, "synthetic-training-first-parent")
    assert code != 0 and partial["pause"] is None
    assert [item["line"] for item in partial["ran"]] == progress[:8]
    assert partial["write_sequence"] == prior + 16
    code, fresh, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "" and fresh["pause"] is None
    assert fresh["ledger"]["target_looks"] == 7
    assert len(fresh["steps"]["current"]["work"]["commands"]) == len(STEP_NINE) - 8
    pinned = write_journal.entries(study)
    location = study / explorations.record_path(pinned[-1]["written"][0]["id"])
    read_bytes = Path.read_bytes

    def guard_body(candidate):
        assert candidate != location, "Check a known Step 9 pin before reading its target-free body"
        return read_bytes(candidate)

    with monkeypatch.context() as broken:
        broken.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", "0" * 64)
        broken.setattr(Path, "read_bytes", guard_body)
        code, refused, _ = run_json("journey", "--study", study, "--part", "pause")
        assert code == 3 and refused["error"]["code"] == "ARTIFACT_INTEGRITY"
    code, stale, _ = _advance(study, prior, "synthetic-training-stale-parent")
    assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == pinned

    code, completed, err = _advance(study, partial["write_sequence"], "synthetic-training-new-parent")
    assert code == 0 and err == "", completed
    assert [item["line"] for item in completed["ran"]] == progress[8:]
    assert completed["not_run"] == [] and completed["details_line"] is None
    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "" and read["pause"] == completed["pause"]
    assert read["ledger"]["target_looks"] == 7
    assert read["steps"]["current"] == {"step": "models", "n": 10}
    assert read["pause"]["id"] == "train_eda" and read["pause"]["kind"] == "action"
    kept = _check_framing_pause(study, "10-train_eda-read.json", 10, "--step", "train_eda")
    assert (read["pause"]["position"], read["pause"]["question"]) == (kept["pause"]["position"], kept["pause"]["question"])
    journal = write_journal.entries(study)
    assert journal[:prior] == before and len(journal) == completed["write_sequence"] == prior + 2 * len(STEP_NINE)
    summary_id = journal[prior + 1]["written"][0]["id"]
    old_explain = [part["text"] for part in chat[-1]["explain"] if part["k"] == "eng"]
    explanation = "".join(segment["text"] for segment in read["pause"]["explain"])
    assert explanation.startswith(old_explain[0].partition(" [{")[0])
    assert f"\n\n{old_explain[1]}\n\n{old_explain[2]}\n\n" in explanation
    assert explanation.endswith(f"\n\n{old_explain[-1]}")
    values = (statistics.mean(targets), statistics.stdev(targets))
    interpretation = old_explain[3].replace("23.53", f"{values[0]:.2f}", 1).replace("7.81", f"{values[1]:.2f}", 1)
    assert explanation.split("\n\n")[3] == interpretation
    with monkeypatch.context() as altered:
        altered.setattr(journey, "_AUTO_MPG_PREDICTION_MOMENT", "Different synthetic prediction moment")
        code, changed, err = run_json("journey", "--study", study, "--part", "pause")
        assert code == 0 and err == ""
        changed_words = "".join(segment["text"] for segment in changed["pause"]["explain"])
        assert "The target is: mpg." in changed_words and old_explain[1] not in changed_words
        source = json.loads((ROOT / "src/hypotrail/ml/tabular/journey/steps.json").read_bytes())
        generic = source["data"]["steps"]["train_eda"]["interpretation"]
        for name, value in zip(("mean", "sd"), values, strict=True):
            generic = generic.replace(f"{{{{slot:eda.target_summary:{name}|f2}}}}", f"{value:.2f}")
        assert changed_words.split("\n\n")[3] == generic
    cited = [segment for segment in read["pause"]["explain"] if "record_id" in segment]
    assert len(cited) == 4
    for segment, field, value in zip(cited, ("mean", "sd") * 2, values * 2, strict=True):
        assert segment["record_id"] == summary_id and segment["path"] == f"values.{field}" and segment["format"] == "f2"
        assert segment["value"] == pytest.approx(value) and segment["text"] == f"{value:.2f}"
    for index, end in enumerate(journal[prior + 1::2]):
        assert end["written"][1]["kind"] == ("target_look" if index < 7 else "exploration_without_target")
    code, refused, _ = _advance(study, completed["write_sequence"], "synthetic-training-no-repeat")
    assert code != 0 and refused["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == journal

    pause = read["pause"]
    code, continued, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:train_eda", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--request-id", "synthetic-training-read",
        "--read-sequence", completed["write_sequence"], "--artifact", pause["cited_ids"][0],
    )
    assert code == 0 and err == "" and continued["decision"]["author"] == "proxy"
    code, next_step, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == ""
    current = next_step["steps"]["current"]
    assert {key: current[key] for key in ("step", "n")} == {"step": "models", "n": 10} and "work" in current
    assert next_step["steps"]["list"][8]["decision"]["decision_id"] == continued["decision"]["decision_id"]


def _queue_structural_work(tmp_path, monkeypatch):
    # A skewed horsepower drafts the signed log: the fixed preparation is never adopted (T17).
    study, _ = _reach_criterion(tmp_path, monkeypatch, "mae", horsepower=(10, 12, 11, 11, 100))
    selected = _select_current(study, "0.1")
    code, recorded, err = run_json(*_criterion_arguments(study, selected))
    assert code == 0 and err == "" and recorded["decision"]["author"] == "proxy"
    return study


def test_native_quality_runs_without_a_picker_and_refreshes_to_preparation(tmp_path, monkeypatch):
    study = _queue_structural_work(tmp_path, monkeypatch)
    before = write_journal.entries(study)
    recorded = decisions.records(study)
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    read = json.loads(raw)
    current = read["steps"]["current"]
    assert read["pause"] is None and (current["step"], current["n"]) == ("structural_eda", 7)
    descriptor = _check_framing_pause(study, "07-structural_eda-run.json", 7, "--step", "structural_eda")
    assert descriptor["write_sequence"] == read["write_sequence"] and descriptor["pause"]["kind"] == "action"
    code, off_current, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "structural_eda", "--value", "continue")
    assert code != 0 and off_current["error"]["code"] == "INVALID_ARGUMENTS"
    chat = json.loads(REFERENCE.with_name("07-structural_eda.chat.json").read_bytes())
    quality, distribution, panel = (part["text"] for part in chat[0]["parts"] if part["k"] == "eng")
    assert current["work"] == {
        "text": [{"text": f"{quality}\n{distribution}"}],
        "commands": [
            {"command": "explore", "arguments": ["--analysis=quality"]},
            {"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]},
        ],
    }
    assert write_journal.entries(study) == before

    def forbidden_writer(*_args, **_kwargs):
        pytest.fail("The quality descriptor must not permit a Decision")

    with monkeypatch.context() as patch:
        patch.setattr(lock, "writer_lock", forbidden_writer)
        code, refused, _ = run_json(*answer_arguments(study, descriptor, option="continue"))
        assert code != 0 and refused["error"]["code"] == "PAUSE_NOT_WAITING"
    code, refused, _ = _advance(study, read["write_sequence"] - 1, "synthetic-stale-quality")
    assert code != 0 and refused["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == before

    code, advanced, err = _advance(study, read["write_sequence"], "synthetic-native-quality")
    assert code == 0 and err == "", advanced
    assert advanced["ran"] == [{"command": "explore", "line": line} for line in (quality, distribution)]
    assert advanced["not_run"] == [] and advanced["details_line"] is None
    assert advanced["panel_line"] == [{"text": panel}]
    assert (advanced["pause"]["id"], advanced["pause"]["kind"]) == ("preprocessing", "decision")
    ends = write_journal.entries(study)[len(before) + 1::2]
    for nth, entry in enumerate(ends, 1):
        mark, access = entry["written"]
        assert entry["request_id"] == f"synthetic-native-quality-{nth}"
        assert mark["kind"] == "exploration"
        assert access == {"kind": "exploration_without_target", "id": mark["id"]}
    code, next_read, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == "" and next_read["ledger"]["target_looks"] == 0
    completed = next_read["steps"]["list"][6]
    assert completed["state"] == "done" and completed["results"] == [entry["written"][0]["id"] for entry in ends]
    assert decisions.records(study) == recorded
    committed = write_journal.entries(study)
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    preparation_read = json.loads(raw)
    assert preparation_read["pause"] == advanced["pause"]
    assert preparation_read["pause"]["value"]["id"] == "draft"
    assert preparation_read["steps"]["list"] == [next_read["steps"]["list"][7]]
    selector = ("journey", "--study", study, "--part", "pause", "--step", "preprocessing", "--value", "draft")
    code, explicit, err = run_cli(*selector, "--json")
    assert code == 0 and err == ""
    explicit_read = json.loads(explicit)
    assert explicit_read["pause"] == preparation_read["pause"]
    spec = layout.read_spec(study)
    standalone = journey.read(
        study, spec, layout.tabular_workload_ref(spec), part="pause", since=None, language="en",
        step="preprocessing", value="draft",
    )
    code, refused, _ = _advance(study, advanced["write_sequence"], "synthetic-repeat-quality")
    assert code != 0 and refused["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == committed
    code, refused, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "structural_eda")
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"

    pause = advanced["pause"]
    adopted = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:preprocessing", "--option-id", "draft", "--question", pause["question"],
        "--option", pause["options"][0]["label"],
        "--request-id", "synthetic-native-preparation", "--read-sequence", advanced["write_sequence"],
        *(arg for identifier in pause["cited_ids"] for arg in ("--artifact", identifier)),
    )
    code, refused, _ = run_json(*adopted[:-2])
    assert code != 0 and "current journey proposal" in refused["error"]["message"]
    assert write_journal.entries(study) == committed
    code, preparation, err = run_json(*adopted)
    assert code == 0 and err == "" and not preparation["replayed"], preparation
    assert preparation["decision"]["author"] == "proxy" and preparation["decision"]["cited_ids"] == sorted(pause["cited_ids"])
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    routed = json.loads(raw)
    assert code == 0 and routed["pause"] is None and routed["steps"]["current"]["step"] == "train_eda"
    code, explicit_off_current, err = run_cli(*selector, "--json")
    assert code == 0 and err == ""
    assert json.loads(explicit_off_current) == {"ok": True, **standalone, "write_sequence": routed["write_sequence"]}
    code, path, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == "" and path["steps"]["list"][7]["decision"]["decision_id"] == preparation["decision"]["decision_id"]
    assert len(routed["steps"]["current"]["work"]["commands"]) == 12
    code, replay, _ = run_json(*adopted)
    assert code == 0 and replay["replayed"] and replay["decision"] == preparation["decision"]
    assert write_journal.write_sequence(study) == len(committed) + 2


def test_native_quality_resumes_only_the_pending_distribution(tmp_path, monkeypatch):
    study = _queue_structural_work(tmp_path, monkeypatch)
    first_sequence = write_journal.write_sequence(study)
    chat = json.loads(REFERENCE.with_name("07-structural_eda.chat.json").read_bytes())
    quality, distribution, panel = (part["text"] for part in chat[0]["parts"] if part["k"] == "eng")
    real_child = cli._advance_child

    def interrupt_distribution(arguments):
        if "--analysis=distribution" in arguments:
            return 3, {"ok": False, "error": {"code": "ARTIFACT_INTEGRITY", "message": "Synthetic interruption."}}
        return real_child(arguments)

    with monkeypatch.context() as interruption:
        interruption.setattr(cli, "_advance_child", interrupt_distribution)
        code, partial, _ = _advance(study, first_sequence, "synthetic-first-quality-parent")
    assert code != 0 and partial["pause"] is None
    assert partial["ran"] == [{"command": "explore", "line": quality}]
    assert partial["write_sequence"] == first_sequence + 2
    pinned = write_journal.entries(study)

    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "" and read["pause"] is None
    assert "structural_completed" not in read
    descriptor = _check_framing_pause(study, "07-structural_eda-run.json", 7, "--step", "structural_eda")
    assert descriptor["write_sequence"] == read["write_sequence"]
    assert read["steps"]["current"]["work"] == {
        "text": [{"text": distribution}],
        "commands": [{"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]}],
    }

    code, stale, _ = _advance(study, first_sequence, "synthetic-stale-quality-parent")
    assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == pinned
    code, completed, err = _advance(study, partial["write_sequence"], "synthetic-continue-quality-parent")
    assert code == 0 and err == "", completed
    assert completed["ran"] == [{"command": "explore", "line": distribution}]
    assert completed["not_run"] == [] and completed["write_sequence"] == first_sequence + 4
    assert completed["panel_line"] == [{"text": panel}]
    assert (completed["pause"]["id"], completed["pause"]["kind"]) == ("preprocessing", "decision")
    journal = write_journal.entries(study)
    assert journal[:len(pinned)] == pinned and len(journal) == first_sequence + 4
    for entry in (pinned[-1], journal[-1]):
        mark, access = entry["written"]
        assert access == {"kind": "exploration_without_target", "id": mark["id"]}


def test_native_quality_does_not_resume_a_write_before_the_criterion(tmp_path, monkeypatch):
    study, _ = _reach_criterion(tmp_path, monkeypatch, "mae")
    code, looked, err = run_json(
        "explore", "--study", study, "--analysis", "quality", "--request-id", "synthetic-earlier-quality",
        "--read-sequence", write_journal.write_sequence(study),
    )
    assert code == 0 and err == "", looked
    selected = _select_current(study, "0.1")
    code, recorded, err = run_json(*_criterion_arguments(study, selected))
    assert code == 0 and err == "" and recorded["decision"]["author"] == "proxy"

    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "" and read["pause"] is None
    assert [item["arguments"] for item in read["steps"]["current"]["work"]["commands"]] == [
        ["--analysis=quality"], ["--analysis=distribution", "--column=horsepower"],
    ]


@pytest.mark.parametrize("damage", ("pin", "body", "analysis", "extra_mark"))
def test_native_quality_uses_only_authentic_current_structural_evidence(tmp_path, monkeypatch, damage):
    study = _queue_structural_work(tmp_path, monkeypatch)
    args = (
        "explore", "--study", study, "--analysis", "quality", "--request-id", "synthetic-native-quality-first",
        "--read-sequence", write_journal.write_sequence(study),
    )
    original = study_write.Write.wrote

    def mark_another_write(write, kind, identifier):
        original(write, kind, identifier)
        if kind == study_write.EXPLORATION_WITHOUT_TARGET:
            original(write, "attempt", "synthetic-unrelated-write")

    with monkeypatch.context() as changed:
        if damage == "extra_mark":
            changed.setattr(study_write.Write, "wrote", mark_another_write)
        code, response, err = run_json(*args)
    assert code == 0 and err == ""
    exploration = response["exploration"]
    location = study / explorations.record_path(exploration["exploration_id"])
    payload = location.read_bytes()
    if damage in ("pin", "extra_mark"):
        if damage == "pin":
            expected = json.loads(payload)["development_sha256"].encode()
            location.write_bytes(payload.replace(expected, b"0" * 64, 1))
        else:
            assert write_journal.entries(study)[-1]["written"][-1] == {"kind": "attempt", "id": "synthetic-unrelated-write"}
        verify_body = explorations.verify_body

        def check_other_bodies_only(header):
            assert header.location != location, "An ineligible structural artifact reached a full body read"
            return verify_body(header)

        monkeypatch.setattr(explorations, "verify_body", check_other_bodies_only)
    elif damage == "body":
        location.write_bytes(payload + b"\n")
    else:
        location.write_bytes(payload.replace(b'"analysis":"quality"', b'"analysis":"correlation"', 1))

    before = write_journal.entries(study)
    code, refusal, _ = run_json("journey", "--study", study, "--part", "pause")
    assert code != 0 and refusal["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert write_journal.entries(study) == before


def test_native_preparation_writer_keeps_the_marked_evidence_of_its_offer(tmp_path, monkeypatch):
    study = _queue_structural_work(tmp_path, monkeypatch)
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-marked-quality-work")
    assert code == 0 and err == "", advanced
    original = study_write.Write.wrote

    def legacy_exploration(write, kind, identifier):
        if kind == study_write.EXPLORATION:
            original(write, kind, identifier)

    with monkeypatch.context() as legacy:
        legacy.setattr(study_write.Write, "wrote", legacy_exploration)
        code, later, err = run_json(
            "explore", "--study", study, "--analysis", "quality", "--request-id", "synthetic-unmarked-quality",
            "--read-sequence", advanced["write_sequence"],
        )
    assert code == 0 and err == "", later
    unmarked = later["exploration"]["exploration_id"]
    entries = write_journal.entries(study)
    assert entries[-1]["written"] == [{"kind": "exploration", "id": unmarked}]

    code, review, err = run_json("journey", "--study", study, "--part", "pause", "--step", "preprocessing")
    assert code == 0 and err == "" and unmarked in review["pause"]["cited_ids"]
    code, current, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    # The Quality fold locator names the Write sequence of the read that offers it.
    assert current["pause"]["quality_fold"]["write_sequence"] == current["write_sequence"]
    assert {**current["pause"], "quality_fold": None} == {**advanced["pause"], "quality_fold": None}
    pause = current["pause"]
    arguments = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:preprocessing", "--option-id", pause["value"]["id"],
        "--question", pause["question"], "--option", pause["options"][0]["label"],
        "--request-id", "synthetic-marked-preparation", "--read-sequence", current["write_sequence"],
        *(arg for identifier in pause["cited_ids"] for arg in ("--artifact", identifier)),
    )
    code, adopted, err = run_json(*arguments)
    assert code == 0 and err == "", adopted
    assert adopted["decision"]["cited_ids"] == sorted(pause["cited_ids"])
    assert write_journal.entries(study)[:-2] == entries


def test_step_one_matches_the_kept_english_pause_and_records_its_continue_label(first_pause):
    folder, read = first_pause
    old_pause = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]["pause"]
    current = read["pause"]
    assert current["id"] == old_pause["position"]["step_id"]
    assert current["kind"] == old_pause["kind"] == "action"
    assert current["question"] == old_pause["question"]
    assert [(item["id"], item["label"]) for item in current["options"]] == [
        (option, old_pause["option_labels"][option]) for option in old_pause["options"]
    ]
    option_id = old_pause["recommended_option"]
    code, answered, err = run_json(*answer_arguments(folder, read, option=option_id))
    assert code == 0 and err == ""
    assert answered["decision"]["option_id"] == option_id
    assert answered["decision"]["words"]["texts"] == [old_pause["option_labels"][option_id]]

    code, after, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert after["steps"]["total"] == 14
    assert after["steps"]["current"] == {"step": "prediction_time", "n": 2}
    step = after["steps"]["list"][0]
    assert step["step"] == current["id"] and step["state"] == "done"
    assert step["decision"]["decision_id"] == answered["decision"]["decision_id"]
    assert step["decision"]["level"] == "relayed"
    assert answered["pause"] == after["pause"]


def _expected_pause(name, n, pause_id=None):
    action = json.loads(REFERENCE.with_name(name).read_bytes())["summary"]["next_action"]
    expected = action["pause"]
    return action["plan_recap"], {
        "id": pause_id or expected["position"]["step_id"],
        "position": {**expected["position"], "n": n},
        "kind": expected["kind"],
        "question": expected["question"],
        "options": [
            (option, expected["option_labels"][option], option == expected["recommended_option"])
            for option in expected["options"]
        ],
    }


def _served(read):
    pause = read["pause"]
    return read["steps"]["recap"], {
        "id": pause["id"], "position": pause["position"], "kind": pause["kind"], "question": pause["question"],
        "options": [(option["id"], option["label"], option["recommended"]) for option in pause["options"]],
    }


def test_the_chat_walk_reaches_the_exploration_read_with_human_answers(tmp_path, monkeypatch):
    """§6.0 shared walk: states 01 to 10 through `journey answer` and `journey advance` only, each pause as kept."""
    study = tmp_path / "study"
    initialize(_split_inputs(tmp_path / "inputs"), study)
    _authorize_split(tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), target_values=(12, 28, 25, 36, 44))
    answers = (
        ("01-discover_data.json", "continue", None), ("02-prediction_time-pause.json", "adopt", None),
        ("03-feature_availability-pause.json", "adopt", None), ("04-split-pause.json", "adopt", None),
        ("05-error_metric-pause.json", "adopt", None), ("06-success_criterion-pause.json", "adopt", "0.1"),
    )
    for n, (name, option, value) in enumerate(answers, 1):
        selector = ("--step", "current", "--value", value) if value else ()
        code, raw, err = run_cli("journey", "--study", study, "--part", "pause", *selector, "--json")
        assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
        read = json.loads(raw)
        assert _served(read) == _expected_pause(name, n), name
        code, answered, err = run_json(*answer_arguments(
            study, read, option=option, value=value, request_id=f"synthetic-chat-walk-{n}",
        ))
        assert code == 0 and err == "", answered
        assert answered["decision"]["author"] == "human" and answered["decision"]["words"]["channel"] == "chat_choice"
        assert answered["decision"]["question_id"] == f'journey:{read["pause"]["id"]}'
        if n == 4:
            code, ran, err = _advance(study, answered["write_sequence"], "synthetic-chat-walk-split")
            assert code == 0 and err == "" and [item["command"] for item in ran["ran"]] == ["explore"]

    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--step", "structural_eda", "--json")
    assert code == 0 and err == ""
    assert _served(json.loads(raw)) == _expected_pause("07-structural_eda-run.json", 7)
    code, ran, err = _advance(study, write_journal.write_sequence(study), "synthetic-chat-walk-quality")
    assert code == 0 and err == "" and len(ran["ran"]) == 2
    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "" and read["pause"] == ran["pause"]
    assert _served(read) == _expected_pause("08-preprocessing-pause.json", 8)
    code, answered, err = run_json(*answer_arguments(
        study, read, option="adopt", request_id="synthetic-chat-walk-8",
    ))
    assert code == 0 and err == "" and answered["decision"]["author"] == "human", answered
    assert answered["decision"]["option_id"] == "draft"

    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--step", "train_eda", "--json")
    assert code == 0 and err == ""
    code, ran, err = _advance(study, write_journal.write_sequence(study), "synthetic-chat-walk-exploration")
    assert code == 0 and err == "" and len(ran["ran"]) == len(STEP_NINE)

    # State 10: the reference reads Models as current (position 10, nine completed) while the picker
    # answers the exploration; the Continue is recorded as the Exploration step's Decision.
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    read = json.loads(raw)
    expected = _expected_pause("10-train_eda-read.json", 10, pause_id="train_eda")
    assert _served(read) == expected and read["pause"] == ran["pause"]
    assert read["steps"]["current"] == {"step": "models", "n": 10}
    assert read["ledger"]["target_looks"] == 7
    code, explicit, err = run_json("journey", "--study", study, "--part", "pause", "--step", "train_eda")
    assert code == 0 and err == "" and _served(explicit) == expected
    code, answered, err = run_json(*answer_arguments(study, read, request_id="synthetic-chat-walk-9"))
    assert code == 0 and err == "", answered
    assert answered["decision"]["question_id"] == "journey:train_eda" and answered["decision"]["author"] == "human"
    code, path, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == ""
    assert [row["state"] for row in path["steps"]["list"][:9]] == ["done"] * 9
    assert all(row["decision"]["level"] != "proxy" for row in path["steps"]["list"][:9] if row["decision"])
    current = path["steps"]["current"]
    assert {key: current[key] for key in ("step", "n")} == {"step": "models", "n": 10}
    # T19b: once the Continue applies, Models holds the development fits that `journey advance` runs.
    assert [item["command"] for item in current["work"]["commands"]] == ["run", "assess", "run", "assess"]


def test_a_read_past_the_split_without_the_development_pin_refuses_instead_of_going_back(tmp_path, monkeypatch):
    study = _walk_native_framing(tmp_path, monkeypatch)
    before = write_journal.entries(study)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    for part in ("pause", "path"):
        code, refused, _ = run_json("journey", "--study", study, "--part", part)
        assert code != 0 and refused["error"]["code"] == "DATA_MISSING"
    assert write_journal.entries(study) == before


def test_a_read_while_an_exploration_is_being_written_shows_the_work_still_pending(tmp_path, monkeypatch):
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    real_child = cli._advance_child
    original = study_write.Write.wrote
    attempted, observed = [], []

    def peek(write, kind, identifier):
        if not observed:
            # The third analysis has its BEGIN entry and no END yet: a panel refresh happens now.
            observed.append(run_json("journey", "--study", study, "--part", "pause"))
        original(write, kind, identifier)

    def child(arguments):
        attempted.append(arguments)
        if len(attempted) != 3:
            return real_child(arguments)
        with monkeypatch.context() as inside:
            inside.setenv("HYPOTRAIL_RUN_TOOL", "1")
            inside.setattr(study_write.Write, "wrote", peek)
            code, out, _ = run_cli(*arguments)
        return code, json.loads(out)

    monkeypatch.setattr(cli, "_advance_child", child)
    code, completed, err = _advance(study, queued["write_sequence"], "synthetic-training-observed")
    assert code == 0 and err == "", completed
    (code, mid, err), = observed
    assert code == 0 and err == "", mid
    assert mid["pause"] is None and mid["steps"]["current"]["step"] == "train_eda"
    assert len(mid["steps"]["current"]["work"]["commands"]) == len(STEP_NINE) - 2


# --- T19b: Models, Variants and Model choice (states 11 to 14), and the kept reads --------------------------------

import math
import re

from _parity_late_walk import KEPT, KEPT_STATES, MODEL_CHOICE_WORDS, SELECTED, kept_reads, late_walk_study, read_pause
from _parity_late_walk import answer as late_answer
from _parity_late_walk import walk as late_walk
from test_run_tool_end_to_end import the_tool


def _chat(name):
    return json.loads(REFERENCE.with_name(name).read_bytes())


def _english(turn):
    return [part["text"] for part in turn["parts"] if part["k"] == "eng"]


def _joined(segments):
    return "".join(segment["text"] for segment in segments or ())


@pytest.fixture(scope="module")
def comparison_walk(tmp_path_factory):
    """One walk of a fresh synthetic Study through the 18 kept states to the end, with every read kept."""
    with pytest.MonkeyPatch.context() as patch:
        study = late_walk_study(tmp_path_factory.mktemp("comparison-walk"), patch)
        reads, kept = {}, {}

        def observe(state, read):
            reads[state] = read
            if state == "04-split-pause":
                code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--json")
                assert code == 0 and err == "", (state, raw)
                reads[f"{state}.bounded"] = raw
            if state in KEPT_STATES:
                kept.update(kept_reads(study, state))
                for part in ("cards", "glossary", "data", "evidence", "all"):
                    code, raw, err = run_cli("journey", "--study", study, "--part", part, "--json")
                    assert code == 0 and err == "", (state, part, raw)
                    reads[f"{state}.{part}"] = raw
            if state == "13-model_choice-run":
                reads["13-explicit"] = read_pause(study, "--step", "model_choice")
            if state in ("12b-model_variant-run", "13-model_choice-run", "15-final_test-run"):
                reads[f"{state}-refused"] = _refused_while_no_late_choice_waits(study)
            if state == "01-discover_data":
                fold = read["pause"]["data_card_fold"]
                reads["01-card"] = run_cli("journey", "--study", study, "--part", "data-card", "--at-sequence", fold["write_sequence"], "--json")
                reads["01-card-stale"] = run_cli("journey", "--study", study, "--part", "data-card", "--at-sequence", fold["write_sequence"] + 1, "--json")
                reads["01-card-tool"] = the_tool(
                    study.parent, {"study": str(study), "part": "fold", "fold": "data_card", "at_sequence": fold["write_sequence"]},
                    tool="hypotrail_read_study",
                )["text"]
            if state in STEP_CARD_STATES or state in ("05-error_metric-pause", "16-final_test-pause"):
                sequence = read["write_sequence"]
                reads[f"{state}.step-card"] = run_cli("journey", "--study", study, "--part", "step-card", "--at-sequence", sequence, "--json")
                if state in STEP_CARD_STATES:
                    reads[f"{state}.step-card-stale"] = run_cli(
                        "journey", "--study", study, "--part", "step-card", "--at-sequence", sequence - 1, "--json",
                    )
                    reads[f"{state}.step-card-ahead"] = run_cli(
                        "journey", "--study", study, "--part", "step-card", "--at-sequence", sequence + 1, "--json",
                    )
                    reads[f"{state}.step-card-tool"] = the_tool(
                        study.parent, {"study": str(study), "part": "fold", "fold": "step_card", "at_sequence": sequence},
                        tool="hypotrail_read_study",
                    )["text"]
                    code, raw, err = run_cli("journey", "--study", study, "--part", "evidence", "--json")
                    assert code == 0 and err == "", (state, raw)
                    reads[f"{state}.step-card-evidence"] = raw
            if state == "05-error_metric-pause":
                reads["05-card"] = run_cli("journey", "--study", study, "--part", "data-card", "--at-sequence", read["write_sequence"], "--json")
            if state == "08-preprocessing-pause":
                fold = read["pause"]["quality_fold"]
                reads["08-quality-tool"] = [the_tool(
                    study.parent, {"study": str(study), "part": "fold", "fold": f"quality_{part}", "at_sequence": fold["write_sequence"]},
                    tool="hypotrail_read_study",
                )["text"] for part in fold["parts"]]
                reads["08-quality-cli"] = [json.loads(run_cli(
                    "journey", "--study", study, "--part", "preparation-quality", "--quality-part", part, "--at-sequence", fold["write_sequence"], "--json",
                )[1]) for part in fold["parts"]]
            if state in EARLY_PICKS:
                step, value, unoffered = EARLY_PICKS[state]
                reads[f"{state}-explicit"] = read_pause(study, "--step", step, "--value", value)
                reads[f"{state}-current"] = _current_picks(study, value, unoffered)
                reads[f"{state}-tool"] = [
                    the_tool(study.parent, {"study": str(study), "part": "pause", "value": each}, tool="hypotrail_read_study")["text"]
                    for each in (value, unoffered)
                ]
            if state == "14-model_choice-pause":
                reads["14-linear"] = read_pause(study, "--step", "model_choice", "--value", "linear")
                reads["14-current"] = _current_picks(study, "linear")
            if state == "17-conclusion-pause":
                reads["17-adopt"] = read_pause(study, "--step", "conclusion", "--value", "adopt_model")
                reads["17-current"] = _current_picks(study, "adopt_model")
            if state in SELECTED:
                reads[f"{state}.selected"] = _selected_full_reads(study, SELECTED[state])
            if state in ("07-structural_eda-run", "15-final_test-run", "16-final_test-pause"):
                reads[f"{state}.selected"] = run_cli(
                    "journey", "--study", study, "--part", "all", "--step", "current", "--value", "linear", "--json",
                )

        replies = {state: reply for state, _, reply in late_walk(study, observe, panel=True)}
        yield study, reads, replies, kept


# The pauses that decide on results, each with the steps whose card its step card fold shows (chadlis/hypotrail#589, item 1).
STEP_CARD_STATES = {
    "10-train_eda-read": ("Exploration",), "12-model_variant-pause": ("Models", "Variants"),
    "14-model_choice-pause": ("Model choice",), "17-conclusion-pause": ("Conclusion",), "18-done": ("Conclusion",),
}


# The decision pauses whose "Change something" offers `choice_options`: the step, a value the pause offers, and one it does not.
EARLY_PICKS = {
    "03-feature_availability-pause": ("feature_availability", 'keep:["acceleration"]', 'keep:["horsepower"]'),
    "05-error_metric-pause": ("error_metric", "rmse", "mape"),
    "08-preprocessing-pause": ("preprocessing", "default", "standardized"),
    "12-model_variant-pause": ("model_variant", 'variants:["ridge_stronger","hgb"]', 'variants:["random_forest"]'),
}


def _current_picks(study, value, unoffered="unoffered"):
    """T25: a value picked at the waiting choice, read at `--step=current`, and an unoffered one, with the journal before and after."""
    before = write_journal.entries(study)
    picked = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", value, "--json")
    refused = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", unoffered, "--json")
    return picked, refused, before == write_journal.entries(study)


def _selected_full_reads(study, value):
    """The panel's whole read once the chat picked `value` at the waiting choice, the chat's read of that pick, an
    unoffered value's whole read, and whether the journal stayed unchanged."""
    before = write_journal.entries(study)
    whole = run_cli("journey", "--study", study, "--part", "all", "--step", "current", "--value", value, "--json")
    picked = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", value, "--json")
    refused = run_cli("journey", "--study", study, "--part", "all", "--step", "current", "--value", "unoffered", "--json")
    return whole, picked, refused, before == write_journal.entries(study)


def test_the_whole_read_serves_the_proposal_of_the_value_picked_at_the_waiting_choice(comparison_walk):
    """Once the chat picked a value at the success criterion or the model choice, the panel's whole
    read serves the same proposal as the chat's read of that pick; it writes nothing, and refuses an unoffered value."""
    _, reads, _, _ = comparison_walk
    for state in SELECTED:
        (code, raw, err), (_, picked, _), (refused, refusal, _), unchanged = reads[f"{state}.selected"]
        assert (code, err) == (0, ""), (state, raw)
        pause = json.loads(raw)["pause"]
        assert pause == json.loads(picked)["pause"], state
        assert pause["kind"] == "decision" and pause["question"].endswith("\n\nDo you adopt this decision?"), state
        assert [option["label"] for option in pause["options"]] == ["I adopt this decision", "Change something", "Explain first"]
        assert refused == 2 and json.loads(refusal)["error"]["code"] == "INVALID_ARGUMENTS", state
        assert unchanged, state
    for state in ("07-structural_eda-run", "15-final_test-run", "16-final_test-pause"):
        code, raw, _ = reads[f"{state}.selected"]
        assert code == 2 and json.loads(raw)["error"]["code"] == "INVALID_ARGUMENTS", state


def _refused_while_no_late_choice_waits(study):
    """T25: a late value read at `--step=current` while no late choice waits, and each refusal's code."""
    codes = []
    for value in ("linear", "adopt_model", "unoffered"):
        code, raw, _ = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", value, "--json")
        codes.append((code != 0, json.loads(raw)["error"]["code"]))
    return codes


def test_a_late_value_is_refused_while_no_late_choice_waits(comparison_walk):
    _, reads, _, _ = comparison_walk
    for state in ("12b-model_variant-run", "13-model_choice-run", "15-final_test-run"):
        assert reads[f"{state}-refused"] == [(True, "INVALID_ARGUMENTS")] * 3, state


class _Stop(Exception):
    pass


def _compare(study, arguments):
    sequence = write_journal.write_sequence(study)
    code, raw, err = run_cli("compare", "--study", study, *arguments, "--read-sequence", sequence, "--json")
    assert code == 0 and err == "", raw


def _pick_at_current(study, value):
    code, raw, _ = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", value, "--json")
    return code, json.loads(raw)


def test_a_late_value_after_an_interrupted_comparison_is_refused(tmp_path, monkeypatch):
    """T25: one development Comparison of three is written; the journey waits for the comparison work, so the value is refused."""
    study = late_walk_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state != "13-model_choice-run":
            return
        first = read["steps"]["current"]["work"]["commands"][0]
        _compare(study, first["arguments"])
        seen["refusal"] = _pick_at_current(study, "linear")
        raise _Stop

    with pytest.raises(_Stop):
        for _ in late_walk(study, observe):
            pass
    code, refusal = seen["refusal"]
    assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"


def _deviate(study):
    from _deviation_helpers import deviation

    attempt = run_json("status", "--study", study)[1]["attempts"][0]["attempt_id"]
    code, payload, err = deviation(study, [attempt])
    assert code == 0 and payload["ok"], err


def _explore(study):
    code, raw, err = run_cli(
        "explore", "--study", study, "--analysis", "correlation", "--request-id", "synthetic-late-explore",
        "--read-sequence", write_journal.write_sequence(study), "--json",
    )
    assert code == 0 and err == "", raw


@pytest.mark.parametrize(("at", "value", "write"), [
    ("14-model_choice-pause", "linear", _deviate), ("17-conclusion-pause", "adopt_model", _deviate),
    ("14-model_choice-pause", "linear", _explore),
])
def test_a_pick_reads_at_the_waiting_choice_after_another_write(tmp_path, monkeypatch, at, value, write):
    """A write that is not a Comparison (a deviation, an exploration) leaves the choice waiting: the pick still reads there."""
    study = late_walk_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state != at:
            return
        before = write_journal.write_sequence(study)
        write(study)
        assert write_journal.write_sequence(study) > before
        waiting = read_pause(study)["pause"]
        seen["result"] = (waiting["id"], waiting["kind"], _pick_at_current(study, value),
                          read_pause(study, "--step", waiting["id"], "--value", value))
        raise _Stop

    with pytest.raises(_Stop):
        for _ in late_walk(study, observe):
            pass
    step, kind, (code, current), explicit = seen["result"]
    assert kind == "choice" and step == at.split("-")[1] and code == 0 and current == explicit


def test_a_pick_after_a_recomparison_reads_at_the_model_choice_the_journey_pauses_at(tmp_path, monkeypatch):
    """T25: at the conclusion, comparing a development pair again stops the model choice applying: the pick reads that step."""
    study = late_walk_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state == "13-model_choice-run":
            seen["pair"] = read["steps"]["current"]["work"]["commands"][0]["arguments"]
        if state != "17-conclusion-pause":
            return
        _compare(study, seen["pair"])
        code, current = _pick_at_current(study, "linear")
        explicit = read_pause(study, "--step", "model_choice", "--value", "linear")
        seen["result"] = (code, current, explicit, read_pause(study)["pause"]["id"])
        raise _Stop

    with pytest.raises(_Stop):
        for _ in late_walk(study, observe):
            pass
    code, current, explicit, waiting = seen["result"]
    assert waiting == "model_choice"
    assert code == 0 and current == explicit and current["pause"]["kind"] == "decision"


def test_another_workload_keeps_the_old_fallback_at_step_twelve():
    """D-628: only the approved Auto MPG Workload gets the twin's intended use and spacing; another keeps the old text."""
    declaration = json.loads((ROOT / "examples" / "auto_mpg" / "workload.json").read_bytes())
    old = journey._catalog("steps")["steps"]["model_choice"]
    other = journey.model_choice_explanation({**declaration, "data_source": {"name": "another source"}})
    assert other == old and "The intended use is: {{fact:intended_use|not stated by the case}}." in other["context"]
    auto = journey.model_choice_explanation(declaration)
    assert auto["context"].startswith("The intended use is: Exercise: estimate a future model fuel efficiency from technical characteristics. ")
    assert "  {{slot:evaluate.regression:deltas.[fit.linear].mae.point|f2}}  out of fold" in auto["interpretation"]


def _late_pick(tmp_path, monkeypatch, change):
    """Walk a fresh Study to the conclusion, apply `change(study, commands)`, then pick at `--step=current` and at the waiting step."""
    study = late_walk_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state == "13-model_choice-run":
            seen["commands"] = [command["arguments"] for command in read["steps"]["current"]["work"]["commands"]]
        if state != "17-conclusion-pause":
            return
        change(study, seen["commands"])
        waiting = read_pause(study)["pause"]
        value = {"model_choice": "linear", "conclusion": "adopt_model"}.get(waiting["id"])
        current = _pick_at_current(study, value) if value else None
        explicit = read_pause(study, "--step", waiting["id"], "--value", value) if value else None
        refused = {other: _pick_at_current(study, other)[0] for other in ("linear", "adopt_model") if other != value}
        seen["result"] = (waiting["id"], waiting["kind"], current, explicit, refused)
        raise _Stop

    with pytest.raises(_Stop):
        for _ in late_walk(study, observe):
            pass
    return seen["result"]


def _argument(command, name):
    return next(argument.split("=", 1)[1] for argument in command if argument.startswith(f"--{name}="))


def test_a_pick_follows_the_journey_after_a_comparison_made_again_with_its_sides_swapped(tmp_path, monkeypatch):
    """The journey counts a re-comparison only with the baseline as control: swapped, it still waits at the conclusion."""
    def swapped(study, commands):
        _compare(study, [f"--control={_argument(commands[0], 'candidate')}", f"--candidate={_argument(commands[0], 'control')}"])

    waiting, kind, (code, current), explicit, refused = _late_pick(tmp_path, monkeypatch, swapped)
    assert (waiting, kind) == ("conclusion", "choice")
    assert code == 0 and current == explicit and refused == {"linear": 2}


def test_a_pick_follows_the_journey_after_an_unrelated_comparison(tmp_path, monkeypatch):
    def unrelated(study, commands):
        _compare(study, [f"--control={_argument(commands[0], 'candidate')}", f"--candidate={_argument(commands[1], 'candidate')}"])

    waiting, kind, (code, current), explicit, _ = _late_pick(tmp_path, monkeypatch, unrelated)
    assert kind == "choice" and code == 0 and current == explicit


def test_a_pick_at_the_conclusion_after_the_reference_is_chosen(tmp_path, monkeypatch):
    """Choosing the reference concludes without a final test: the conclusion's pick reads at `--step=current`."""
    study = late_walk_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state != "14-model_choice-pause":
            return
        chosen = read_pause(study, "--step", "model_choice", "--value", "mean_baseline")
        code, reply = late_answer(study, chosen, option="adopt", value="mean_baseline", words=("Yes, I keep the reference.",),
                                  request_id="synthetic-keep-reference")
        assert code == 0, reply
        waiting = read_pause(study)["pause"]
        value = next(option["id"] for option in waiting["options"])
        seen["result"] = (waiting["id"], waiting["kind"], _pick_at_current(study, value),
                          read_pause(study, "--step", "conclusion", "--value", value))
        raise _Stop

    with pytest.raises(_Stop):
        for _ in late_walk(study, observe):
            pass
    waiting, kind, (code, current), explicit = seen["result"]
    assert (waiting, kind) == ("conclusion", "choice") and code == 0 and current == explicit


def test_a_pick_at_the_model_choice_or_the_conclusion_reads_at_the_current_step(comparison_walk):
    _, reads, _, _ = comparison_walk
    for state, explicit in (("14-current", "14-linear"), ("17-current", "17-adopt")):
        (code, raw, err), (refused, refusal, _), unchanged = reads[state]
        assert code == 0 and err == "" and json.loads(raw) == reads[explicit], state
        assert refused != 0 and json.loads(refusal)["error"]["code"] in ("INVALID_ARGUMENTS", "ARGUMENTS_NOT_VALID"), state
        assert unchanged, state


def test_a_pick_at_an_offering_decision_pause_reads_at_the_current_step(comparison_walk):
    """Spec v2 §4.1: "A pick records nothing: the guide reads the pause again with the picked value", at `--step=current`."""
    _, reads, _, _ = comparison_walk
    verdicts = {}
    for state, (_, value, _) in EARLY_PICKS.items():
        explicit = reads[f"{state}-explicit"]
        (code, raw, err), (refused, refusal, _), unchanged = reads[f"{state}-current"]
        picked, unoffered = reads[f"{state}-tool"]
        verdicts[state] = {
            "explicit read takes the value": explicit["pause"]["value"]["id"] == value,
            "current read equals it": (code, err) == (0, "") and json.loads(raw) == explicit,
            "unoffered value refused": refused != 0 and json.loads(refusal)["error"]["code"] in ("INVALID_ARGUMENTS", "ARGUMENTS_NOT_VALID"),
            "nothing written": unchanged,
            # The guide's read tool reads the same pick at the current step and refuses the unoffered value.
            "tool reads it": picked.split("\n", 1)[-1].startswith("{") and json.loads(picked.split("\n", 1)[1]).get("pause") == explicit["pause"],
            "tool refuses the unoffered value": unoffered.startswith("The CLI refused the read"),
        }
    assert {state: [name for name, held in checks.items() if not held] for state, checks in verdicts.items()} == {
        state: [] for state in EARLY_PICKS
    }


def test_the_data_card_fold_is_read_at_its_sequence_from_the_frozen_workload_only(comparison_walk):
    """D-644: step 1's pause carries only the fold's title and sequence; the card is its own read, aggregates of the Workload only."""
    _, reads, _, _ = comparison_walk
    pause = reads["01-discover_data"]["pause"]
    title = json.loads(REFERENCE.with_name("01-discover_data.chat.json").read_bytes())[1]["parts"][3]["fold"]
    assert pause["data_card_fold"] == {"title": title, "write_sequence": reads["01-discover_data"]["write_sequence"]}
    code, raw, err = reads["01-card"]
    assert (code, err) == (0, ""), raw
    card = json.loads(raw)
    assert (card["schema_version"], card["title"], card["write_sequence"]) == ("journey-data-card/1", title, pause["data_card_fold"]["write_sequence"])
    text = _joined(card["segments"])
    assert text.startswith("One row: A vehicle model for a model year\nDevelopment rows: 400, columns: 9\nTarget: mpg (in mpg)\n40 rows are set aside")
    assert "    special value '?': Missing value." in text and "## Other columns" in text
    # Every figure is one of the three cited Workload counts: no row value, no sample, no per-column count.
    cited = [segment for segment in card["segments"] if "record_id" in segment]
    assert [(segment["path"], segment["value"]) for segment in cited] == [
        ("memberships.dev", 400), ("derived.columns", 9), ("memberships.public_check", 40),
    ]
    plain = "".join(segment["text"] for segment in card["segments"] if "record_id" not in segment)
    assert re.findall(r"\b\d+\b", plain) == [], plain
    assert not any(word in text for word in ("examples", "missing 0", "drawn at random", "seed"))
    # A sequence other than the Study's and another step's pause are refused.
    code, raw, _ = reads["01-card-stale"]
    assert code != 0 and json.loads(raw)["error"]["code"] == "WRITE_SEQUENCE_AHEAD"
    code, raw, _ = reads["05-card"]
    assert code != 0 and json.loads(raw)["error"]["code"] == "NO_DATA_CARD"
    # The guide's read tool serves the same card, within its byte bound.
    tool = reads["01-card-tool"]
    assert tool.startswith("Study fold:") and json.loads(tool.split("\n", 1)[1])["segments"] == card["segments"]


def _card_read(study, sequence):
    return run_cli("journey", "--study", study, "--part", "data-card", "--at-sequence", sequence, "--json")


def test_each_citation_of_the_data_card_resolves_in_the_evidence_part(tmp_path, monkeypatch):
    """Every figure the card shows is served at its cited record and path, as the panel resolves a citation."""
    study = late_walk_study(tmp_path, monkeypatch)
    sequence = read_pause(study)["pause"]["data_card_fold"]["write_sequence"]
    code, raw, err = _card_read(study, sequence)
    assert (code, err) == (0, ""), raw
    cited = [segment for segment in json.loads(raw)["segments"] if "record_id" in segment]
    code, served, err = run_json("journey", "--study", study, "--part", "evidence", "--json")
    assert (code, err) == (0, ""), served
    by_id = served["values"]["byId"]
    unresolved = []
    for segment in cited:
        node = by_id.get(segment["record_id"], {})
        for key in segment["path"].split("."):
            node = node.get(key) if isinstance(node, dict) else None
        if node != segment["value"]:
            unresolved.append((segment["record_id"], segment["path"], segment["value"], node))
    assert len(cited) == 3 and unresolved == []


def test_the_data_card_is_refused_while_a_write_is_in_progress_and_once_the_study_moved_on(first_pause):
    study, read = first_pause
    sequence = read["pause"]["data_card_fold"]["write_sequence"]
    with study_write.locked(study, study_write.EXPLORE, "synthetic-in-progress") as write:
        write.begin()
        current = write_journal.write_sequence(study)
        assert current == sequence + 1
        code, raw, _ = _card_read(study, sequence)
        assert code != 0 and json.loads(raw)["error"]["code"] == "STUDY_CHANGED", raw
        code, raw, _ = _card_read(study, current)
        assert code != 0 and json.loads(raw)["error"]["code"] == "NO_DATA_CARD", raw
        assert write_journal.write_sequence(study) == current

    read = read_pause(study)
    sequence = read["pause"]["data_card_fold"]["write_sequence"]
    code, _ = late_answer(study, read, option="continue", request_id="synthetic-card-continue")
    assert code == 0
    code, raw, _ = _card_read(study, sequence)
    assert code != 0 and json.loads(raw)["error"]["code"] == "STUDY_CHANGED", raw


def test_no_step_card_is_offered_or_served_while_a_write_is_in_progress(comparison_walk, tmp_path):
    """At the end, where the card is served otherwise, a write in progress hides the fold and refuses its read."""
    import shutil

    study = tmp_path / "study"
    shutil.copytree(comparison_walk[0], study)
    sequence = read_pause(study)["write_sequence"]
    assert "card_fold" in read_pause(study)["pause"]
    with study_write.locked(study, study_write.EXPLORE, "synthetic-in-progress") as write:
        write.begin()
        assert "card_fold" not in (read_pause(study)["pause"] or {})
        code, raw, _ = run_cli("journey", "--study", study, "--part", "step-card", "--at-sequence", sequence + 1, "--json")
        assert code != 0 and json.loads(raw)["error"]["code"] == "NO_STEP_CARD", raw


def test_the_step_card_read_needs_its_sequence_alone_and_waits_for_no_write(first_pause):
    study, read = first_pause
    sequence = read["write_sequence"]
    for extra in ((), ("--at-sequence", sequence, "--since", 0), ("--at-sequence", sequence, "--step", "split"),
                  ("--at-sequence", sequence, "--quality-part", "first")):
        code, _, err = run_cli("journey", "--study", study, "--part", "step-card", *extra, "--json")
        assert code == 2 and "Read the step card at the pause sequence." in err, (extra, err)
    code, _, err = run_cli("journey", "--study", study, "--part", "pause", "--at-sequence", sequence, "--json")
    assert code == 2 and "Select --part preparation-quality, data-card or step-card to read a fold." in err, err
    with pytest.raises(Exception, match="Give the pause sequence of the step card"):
        journey.read(study, None, None, part=journey.STEP_CARD_PART, since=None, language="en")
    # Step 1 decides on no result: no fold, and none while a write is in progress either.
    assert "card_fold" not in read["pause"]
    with study_write.locked(study, study_write.EXPLORE, "synthetic-in-progress") as write:
        write.begin()
        code, raw, _ = run_cli("journey", "--study", study, "--part", "step-card", "--at-sequence", sequence + 1, "--json")
        assert code != 0 and json.loads(raw)["error"]["code"] == "NO_STEP_CARD", raw


def test_the_quality_fold_parts_are_read_by_the_guides_tool(comparison_walk):
    _, reads, _, _ = comparison_walk
    for text, cli in zip(reads["08-quality-tool"], reads["08-quality-cli"], strict=True):
        assert text.startswith("Study fold:"), text
        assert json.loads(text.split("\n", 1)[1]) == {key: cli[key] for key in ("write_sequence", "title", "segments")}


def test_the_step_card_fold_serves_the_cards_and_their_figures_to_the_chat(comparison_walk):
    """#589 item 1: at each pause that decides on results, the chat reads the step's card with its figures, every
    figure line cited to the Comparison it comes from, and nowhere else."""
    _, reads, _, _ = comparison_walk
    for state, names in STEP_CARD_STATES.items():
        pause = reads[state]["pause"]
        assert pause["card_fold"] == {"title": card_fold.TITLE, "write_sequence": reads[state]["write_sequence"]}, state
        code, raw, err = reads[f"{state}.step-card"]
        assert (code, err) == (0, ""), raw
        card = json.loads(raw)
        assert (card["schema_version"], card["title"], card["write_sequence"]) == (
            card_fold.SCHEMA, card_fold.TITLE, pause["card_fold"]["write_sequence"],
        )
        text = _joined(card["segments"])
        assert [line[2:-2] for line in text.split("\n") if line.startswith("**")] == list(names), (state, text)
        # Each figure line's numbers are cited segments that resolve in the evidence part, as the panel resolves them.
        by_id = json.loads(reads[f"{state}.step-card-evidence"])["values"]["byId"]
        for record_id, path, value in _citations(card["segments"]):
            served = _resolved(by_id, record_id, path)
            assert isinstance(served, (int, float)) and math.isclose(served, value, rel_tol=1e-9, abs_tol=1e-12), (state, path)
        code, raw, _ = reads[f"{state}.step-card-stale"]
        assert code != 0 and json.loads(raw)["error"]["code"] == "STUDY_CHANGED", (state, raw)
        code, raw, _ = reads[f"{state}.step-card-ahead"]
        assert code != 0 and json.loads(raw)["error"]["code"] == "WRITE_SEQUENCE_AHEAD", (state, raw)
        tool = reads[f"{state}.step-card-tool"]
        assert tool.startswith("Study fold:") and len(tool.encode("utf-8")) <= 8000, (state, tool)
        assert json.loads(tool.split("\n", 1)[1]) == {"write_sequence": card["write_sequence"], "title": card["title"], "text": text}
    choice = _joined(json.loads(reads["14-model_choice-pause.step-card"][1])["segments"])
    figures = choice.split("Development evidence", 1)[1].split("\n")[1:]
    assert [line.split(":", 1)[0] for line in figures] == [
        "- The mean baseline", "- The linear model", "- The linear model against the mean baseline",
        "- The first variant · penalty chosen by nested cross-validation",
        "- The first variant · penalty chosen by nested cross-validation against the mean baseline",
        "- The second variant · an Explainable Boosting Machine",
        "- The second variant · an Explainable Boosting Machine against the mean baseline",
        "Model choice, fold by fold (bands of one standard error, not 95% intervals)",
        "- The first variant · penalty chosen by nested cross-validation against the linear model",
        "- The second variant · an Explainable Boosting Machine against the linear model",
        "- The one-standard-error rule picks the linear model",
    ]
    assert choice.count("± one standard error [") == 2 and "paired interval" not in choice.split("fold by fold", 1)[1]
    end = _joined(json.loads(reads["18-done.step-card"][1])["segments"])
    assert end.index("Final evidence") < end.index("Development evidence") and "- The linear model: MAE " in end
    for state in ("05-error_metric-pause", "16-final_test-pause"):
        assert "card_fold" not in reads[state]["pause"], state
        code, raw, _ = reads[f"{state}.step-card"]
        assert code != 0 and json.loads(raw)["error"]["code"] == "NO_STEP_CARD", (state, raw)


def test_state_eleven_runs_the_models_after_the_exploration_continue(comparison_walk):
    _, reads, replies, _ = comparison_walk
    read = reads["11-models-run"]
    assert read["pause"] is None
    assert read["steps"]["current"]["step"] == "models" and read["steps"]["current"]["n"] == 10
    work = read["steps"]["current"]["work"]
    assert [(item["command"], item["arguments"][:2]) for item in work["commands"]] == [
        ("run", ["ml", "--config=mean_baseline"]), ("assess", ["--scorer=regression_mae_v1", "--references=tabular_dev"]),
        ("run", ["ml", "--config=linear"]), ("assess", ["--scorer=regression_mae_v1", "--references=tabular_dev"]),
    ]
    # The twin's two progress lines, after the linear fit and once both are scored; the panel line follows the step.
    lines = _english(_chat("10-models.chat.json")[0])
    ran = replies["11-models-run"]
    assert [item["line"] for item in ran["ran"]] == ["", "", *lines[:2]]
    assert ran["panel_line"] == [{"text": lines[2]}]


def test_state_twelve_proposes_the_drafted_variants_as_the_twin_does(comparison_walk):
    _, reads, replies, _ = comparison_walk
    read = reads["12-model_variant-pause"]
    assert _served(read) == _expected_pause("12-model_variant-pause.json", 11)
    pause = read["pause"]
    chat = _chat("11-model_variant.chat.json")
    assert _joined(pause["digest"]) == _english(chat[0])[1]
    assert _joined(pause["proposal"]) == _english(chat[1])[0]
    assert pause["explain"] == [] == chat[2]["explain"]
    code, path, err = run_json("journey", "--study", comparison_walk[0], "--part", "path")
    assert code == 0 and err == ""
    rows = {row["step"]: row for row in path["steps"]["list"]}
    assert len(rows["models"]["results"]) == 2
    assert pause["cited_ids"][1:] == rows["models"]["results"]  # the revision, then the two Models Assessments
    assert rows["model_variant"]["decision"]["option_id"] == pause["value"]["id"]
    ran = replies["12b-model_variant-run"]
    progress = _english(chat[3])
    assert [item["line"] for item in ran["ran"]] == ["", progress[0], "", progress[1]]
    assert ran["panel_line"] == [{"text": progress[2]}]


def test_state_thirteen_compares_each_candidate_with_the_reference(comparison_walk):
    _, reads, replies, _ = comparison_walk
    read = reads["13-model_choice-run"]
    assert read["pause"] is None and read["steps"]["current"]["n"] == 12
    commands = read["steps"]["current"]["work"]["commands"]
    assert [item["command"] for item in commands] == ["compare"] * 3
    baseline = {item["arguments"][0] for item in commands}
    assert len(baseline) == 1
    assert _served(reads["13-explicit"]) == _expected_pause("13-model_choice-run.json", 12)
    lines = _english(_chat("12-model_choice.chat.json")[0])
    assert [item["line"] for item in replies["13-model_choice-run"]["ran"]] == [lines[0], "", lines[1]]


def test_state_fourteen_offers_the_four_models_then_the_approved_linear_proposal(comparison_walk):
    study, reads, replies, _ = comparison_walk
    chat = _chat("12-model_choice.chat.json")
    picker = chat[2]
    pause = reads["14-model_choice-pause"]["pause"]
    assert (pause["kind"], pause["question"]) == ("choice", picker["question"])
    assert [(option["label"], option["recommended"]) for option in pause["options"]] == [
        (option["label"], option["rec"]) for option in picker["options"]
    ]
    assert [option["id"] for option in pause["options"]] == ["linear", "ridge_nested_cv", "ebm", "mean_baseline"]
    assert _joined(pause["digest"]) == _english(chat[1])[1]
    linear = reads["14-linear"]
    assert _served(linear) == _expected_pause("14-model_choice-pause.json", 12)
    assert _joined(linear["pause"]["proposal"]) == _english(chat[3])[0]
    comparisons = [record["comparison_id"] for record in layout_comparisons(study) if record["comparison_id"] in pause["cited_ids"]]
    assert len(comparisons) == 3 and len(layout_comparisons(study)) == 4  # three on the development rows, then the final one
    recorded = replies["14-model_choice-pause"]["decision"]
    assert (recorded["question_id"], recorded["option_id"], recorded["author"]) == ("journey:model_choice", "linear", "human")
    assert recorded["words"] == {**recorded["words"], "texts": [MODEL_CHOICE_WORDS], "channel": "chat_relayed"}
    assert set(comparisons) <= set(recorded["cited_ids"])  # Step 12's Decision cites every development Comparison
    assert recorded["question"] == linear["pause"]["question"]
    assert " · restated · " in replies["14-model_choice-pause"]["recorded"]


def _masked(text):
    """A text with its figures masked: the synthetic Study's numbers differ from the reference's (spec v2 §1.2, item 4)."""
    return re.sub(r"\d+(?:\.\d+)?", "N", text)


def test_state_fourteen_explains_the_model_choice_as_the_twin_does(comparison_walk):
    """T25 and D-628: step 12's "Explain first" is the twin's, word for word and space for space; figures are the Study's own."""
    _, reads, _, _ = comparison_walk
    picker = next(turn for turn in _chat("12-model_choice.chat.json") if turn.get("kind") == "decision")
    expected = [part["text"] for part in picker["explain"] if part["k"] == "eng"]
    # The old engine printed the term's cited example as its list of segments; the core serves the same segments as text (D-517).
    expected[0] = re.sub(r"\[\{'text'.*\}\]$", lambda found: "".join(
        a or b for a, b in re.findall(r"'text': (?:\"([^\"]*)\"|'([^']*)')", found.group(0))
    ), expected[0])
    served = _joined(reads["14-linear"]["pause"]["explain"]).split("\n\n")
    signed = lambda text: re.sub(r"-?\d+(?:\.\d+)?", "N", text)
    assert [signed(text) for text in served] == [signed(text) for text in expected]
    assert served[1] == expected[1] and "Exercise: estimate a future model fuel efficiency" in served[1]
    assert "  out of fold, between  " in served[3]


def _decision(study, step):
    from hypotrail.core import decisions

    rows = [row for row in decisions.history(study, question_id=f"journey:{step}") if row["applies"]]
    assert len(rows) == 1, step
    return rows[0]


def test_states_fifteen_and_sixteen_propose_to_open_the_final_test_once(comparison_walk):
    study, reads, replies, _ = comparison_walk
    for state in ("15-final_test-run", "16-final_test-pause"):
        read = reads[state]
        assert _served(read) == _expected_pause("16-final_test-pause.json", 13), state
    pause = reads["16-final_test-pause"]["pause"]
    chat = _chat("13-final_test.chat.json")
    assert _masked(_joined(pause["digest"])) == _masked(_english(chat[1])[1])
    assert _joined(pause["proposal"]) == _english(chat[2])[0]
    assert pause["explain"] == [] == chat[3]["explain"]
    opening = _decision(study, "final_test")
    assert (opening["author"], opening["option_id"], opening["words"]["channel"]) == ("human", "open", "chat_relayed")
    assert opening["words"]["texts"] == [chat[3]["record"]["capturedWords"]]
    linear_run = next(
        attempt for attempt in run_json("status", "--study", study)[1]["attempts"]
        if attempt["request_id"].startswith("synthetic-parity-walk-11-") and attempt["request_id"].endswith("-3")
    )
    assert linear_run["attempt_id"] in opening["cited_ids"]  # the opening names its Configuration by its development run
    ran = replies["16-final_test-pause"]
    progress, panel = _english(chat[4])
    assert [(item["command"], item["line"]) for item in ran["ran"]] == [
        ("run", ""), ("assess", ""), ("run", ""), ("assess", ""), ("compare", progress),
    ]
    assert ran["panel_line"] == [{"text": panel}]


def test_state_seventeen_offers_the_verdicts_then_the_approved_conclusion(comparison_walk):
    study, reads, _, _ = comparison_walk
    chat = _chat("14-conclusion.chat.json")
    picker = chat[1]
    pause = reads["17-conclusion-pause"]["pause"]
    assert (pause["kind"], pause["question"]) == ("choice", picker["question"])
    assert [(option["id"], option["label"], option["recommended"]) for option in pause["options"]] == [
        (option["id"], option["label"], option["rec"]) for option in picker["options"]
    ]
    assert _joined(pause["digest"]) == _english(chat[0])[1]
    assert _joined(pause["explain"]) == "\n\n".join(part["text"] for part in picker["explain"] if part["k"] == "eng")
    assert reads["17-conclusion-pause"]["pills"]["final_test"] == {"state": "opened", "rows": 40, "exposures": 3}
    adopt = reads["17-adopt"]
    expected = _expected_pause("17-conclusion-pause.json", 14)
    served = _served(adopt)
    assert _masked(served[1].pop("question")) == _masked(expected[1].pop("question")) and served == expected
    assert _masked(_joined(adopt["pause"]["proposal"])) == _masked(_english(chat[2])[0])
    mae = next(segment for segment in adopt["pause"]["value"]["words"] if "record_id" in segment)
    conclusion = _decision(study, "conclusion")
    final = {record["comparison_id"] for record in layout_comparisons(study)} - set(_decision(study, "model_choice")["cited_ids"])
    assert mae["record_id"] in final and len(final) == 1
    # The revision, the two final Assessments and the final Comparison.
    assert final <= set(conclusion["cited_ids"]) and len(conclusion["cited_ids"]) == 4
    reference = json.loads(REFERENCE.with_name("18-done.json").read_bytes())["summary"]["decisions"]["conclusion"]
    assert _masked(conclusion["option"]) == _masked(reference["value"]["text"])
    assert conclusion["words"]["texts"] == [reference["user_words"]] and conclusion["option_id"] == "adopt_model"


def test_state_eighteen_is_finished_with_no_pending_decision(comparison_walk):
    study, reads, _, _ = comparison_walk
    done = reads["18-done"]
    assert done["pause"]["kind"] == "complete" and done["steps"]["current"] is None
    # T25: the chat's read of the finished journey keeps no step row, within the read tool's 8,000 bytes; the path keeps every row.
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--json")
    assert code == 0 and err == "" and json.loads(raw)["steps"]["list"] == [] and len(raw.encode("utf-8")) <= 6000
    assert done["steps"]["recap"].endswith("Every step of the plan is done.")
    assert _joined(done["pause"]["digest"]) == _english(_chat("15-done.chat.json")[0])[0]
    code, path, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == "" and [row["state"] for row in path["steps"]["list"]] == ["done"] * 14
    code, status, err = run_json("status", "--study", study)
    assert code == 0 and err == ""
    assert status["next_step"]["kind"] is None and status["next_step"]["to_handle"] == []


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_the_panel_parts_the_chat_and_the_panel_read_at_each_state(comparison_walk):
    """`--part cards` serves Now's card alone (the read tool's bound is checked on it in tools-read.test.ts);
    `--part glossary` the screen's terms; `data` holds the sample the walk's step 1 look recorded;
    `evidence` holds aggregates and no per-row value (D-627, #306)."""
    _, reads, _, _ = comparison_walk
    for state in KEPT_STATES:
        cards = json.loads(reads[f"{state}.cards"])["cards"]
        whole = json.loads((KEPT / f"{state}.journey.out").read_text(encoding="utf-8"))["cards"]
        assert cards["current"] == whole["current"], state
        assert [card["n"] for card in cards["steps"]] == ([whole["current"]] if whole["current"] else []), state
        glossary = json.loads(reads[f"{state}.glossary"])["glossary"]
        # The whole read with no picked value: at states 6 and 14 the kept read shows the picked value's proposal and its terms.
        assert set(glossary) == set(json.loads(reads[f"{state}.all"])["glossary"]), state
        data = json.loads(reads[f"{state}.data"])
        # The walk records the panel's step 1 sample, so every kept state serves it.
        assert data["sample"]["n_rows"] == 8 and data["development"]["rows"] == 400, state
        evidence = json.loads(reads[f"{state}.evidence"])["values"]
        assert not set(_keys(evidence)) & {"row_id", "points", "rows", "items", "cells", "per_item"}, state
    final = json.loads(reads["18-done.evidence"])["values"]
    assert {"final_test.evaluation", "evaluate.regression", "diag.regression", "fit.linear", "split"} <= set(final["bySlot"])


def _resolved(by_id, record_id, path):
    from hypotrail.core.cite import parse_path

    node = by_id.get(record_id)
    for name in parse_path(path):
        if isinstance(node, list) and name.isdigit() and int(name) < len(node):
            node = node[int(name)]
        elif isinstance(node, dict) and name in node:
            node = node[name]
        else:
            return None
    return node


def _citations(value):
    """Every citation in a read: a cited segment, a card's `cites` entry or a verdict, each naming a record, a path and
    the value cited there."""
    if isinstance(value, dict):
        record = value.get("record_id", value.get("result_id"))
        if isinstance(record, str) and isinstance(value.get("path"), str) and "value" in value:
            yield record, value["path"], value["value"]
        for item in value.values():
            yield from _citations(item)
    elif isinstance(value, list):
        for item in value:
            yield from _citations(item)


# Debt of #450: `claims` (T19c, #475) cites each criterion bound at the reference's MAE path, which holds the reference's
# error and not the bound (`claims.py` `_criterion`); the evidence part cannot resolve it until claims cites a served bound.
UNRESOLVED_PARTS = ("claims",)


def test_every_citation_of_the_read_resolves_in_the_evidence_part(comparison_walk):
    """Each citation of the `--part all` read (cards, their cites and verdicts, the path's lines, the glossary's
    examples, the predictions, the pause and the pills) is served by `--part evidence` at the cited record and path,
    with the cited value (#306 item 4). `UNRESOLVED_PARTS` is named Debt."""
    _, reads, _, _ = comparison_walk
    for state in KEPT_STATES:
        read = json.loads(reads[f"{state}.all"])
        by_id = json.loads(reads[f"{state}.evidence"])["values"]["byId"]
        cited = list(_citations({key: value for key, value in read.items() if key not in UNRESOLVED_PARTS}))
        assert cited, state
        for record_id, path, value in cited:
            served = _resolved(by_id, record_id, path)
            assert isinstance(served, (int, float)) and isinstance(value, (int, float)) and math.isclose(
                served, value, rel_tol=1e-9, abs_tol=1e-12,
            ), (state, record_id, path, value, served)


def test_the_kept_reads_are_the_walks_own(comparison_walk):
    """The files under `clients/vscode/test/cli/parity-mpg/` are regenerated by `python tests/_parity_late_walk.py`."""
    _, reads, _, kept = comparison_walk
    assert sorted(path.name for path in KEPT.glob("*.out")) == sorted(kept)
    for name, text in kept.items():
        assert _same(json.loads((KEPT / name).read_text(encoding="utf-8")), json.loads(text)), name
    raw = reads["04-split-pause.bounded"]
    assert len(raw.encode("utf-8")) <= 6000
    bounded = json.loads(raw)["pause"]
    full = json.loads(reads["04-split-pause.all"])["pause"]
    bound_digest, full_digest = bounded.pop("digest"), full.pop("digest")
    assert _joined(bound_digest) == _joined(full_digest)
    assert [segment for segment in bound_digest if "record_id" in segment] == [
        segment for segment in full_digest if "record_id" in segment
    ]
    assert bounded == full


def _same(kept, made):
    """Equal, except that model figures may differ in their last digits from one platform's linear algebra to another's."""
    if isinstance(kept, float) or isinstance(made, float):
        return (
            isinstance(kept, (int, float)) and isinstance(made, (int, float))
            and math.isclose(kept, made, rel_tol=1e-4, abs_tol=1e-6)
        )
    if isinstance(kept, dict):
        return isinstance(made, dict) and kept.keys() == made.keys() and all(_same(kept[key], made[key]) for key in kept)
    if isinstance(kept, list):
        return isinstance(made, list) and len(kept) == len(made) and all(map(_same, kept, made))
    return kept == made


def layout_comparisons(study):
    from hypotrail.core import study as layout

    return layout.comparison_records(study)


# T19c: the defensibility pill and the end's "What the study can claim", derived from the Study's records at every
# kept state and compared with the old engine's capture of the same state.
_PANEL_COPY = json.loads((ROOT / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "texts.json").read_bytes())["data"]["panel"]


def _twin_defensibility(state):
    digest = json.loads(REFERENCE.with_name(f"{state}.json").read_bytes())["digest"]
    captured, limits = digest["defensibility"], digest["texts"]["en"]["limits"]
    return {
        "state": captured["kind"], "count": captured["count"],
        "items": [{**item, "text": limits[item["id"]]} for item in captured["items"]],
        "points": captured["checklist"],
    }


@pytest.mark.parametrize("state", KEPT_STATES)
def test_the_defensibility_pill_holds_the_twins_points_at_every_kept_state(comparison_walk, state):
    _, _, _, kept = comparison_walk
    read = json.loads(kept[f"{state}.journey.out"])
    assert read["pills"]["defensible"] == _twin_defensibility(state)


def test_the_defensibility_pill_reads_points_then_limits(comparison_walk):
    _, _, _, kept = comparison_walk
    pill = _PANEL_COPY["page"]["defensible"]
    words = [
        pill[defensible["state"]]["template"].format(n=defensible["count"])
        for defensible in (json.loads(kept[f"{state}.journey.out"])["pills"]["defensible"] for state in KEPT_STATES)
    ]
    assert words == ["Defensible at the end · 4 points"] * 12 + ["Defensible at the end · 5 points"] * 4 + [
        "Defensible at the end · 4 points", "Defensible · 2 limits",
    ]


def _twin_claim_rows():
    """The rows of the twin's end table: each cell's text, with its figures masked."""
    elements = json.loads(REFERENCE.with_name("15-done.dom.json").read_bytes())["current"]
    start = next(index for index, element in enumerate(elements) if element.get("text") == "What the study can claim")
    table = next(index for index in range(start, len(elements)) if "data-dev-final" in elements[index]["data"])
    rows, row = [], None
    for element in elements[table + 1:]:
        if element["tag"] in ("div", "figure"):
            break
        if element["tag"] == "tr" and "data-config" in element["data"]:
            row = []
            rows.append(row)
        elif row is not None and "ht-rowhead" not in element["classes"] and element["tag"] in ("data", "td") and element["text"]:
            row.append(_masked(element["text"]) if element["tag"] == "data" else element["text"])
    return rows


def test_the_end_claims_what_the_twin_claims(comparison_walk):
    study, _, _, kept = comparison_walk
    for state in KEPT_STATES[:-1]:
        assert json.loads(kept[f"{state}.journey.out"])["claims"] is None, state
    claims = json.loads(kept["18-done.journey.out"])["claims"]
    conclusion = _decision(study, "conclusion")
    assert claims["conclusion"] == {
        "decision_id": "UUID", "verdict": "adopt_model", "text": conclusion["option"], "channel": "chat_relayed",
    }
    assert (claims["metric"], claims["unit"]) == ("mae", "mpg")
    assert [(row["configuration"], row["chosen"]) for row in claims["configurations"]] == [
        ("linear", True), ("ridge_nested_cv", False), ("ebm", False), ("mean_baseline", False),
    ]
    copy = _PANEL_COPY["figures"]["devFinal"]

    def text(cell):
        return _masked(cell["text"]) if cell else copy["notMeasured"]

    made = [[text(row["development"]), text(row["final"])] for row in claims["configurations"]]
    made.append([text(claims["difference"]["development"]), text(claims["difference"]["final"])])
    verdicts = {"met": copy["met"], "not_met": copy["notMet"], "uncertain": copy["uncertain"]}
    made.append([
        copy["criterionCell"]["template"].format(
            bound=f'{_masked(side["bound"]["text"])} {claims["unit"]}', verdict=verdicts[side["status"]],
        )
        for side in (claims["criterion"]["development"], claims["criterion"]["final"])
    ])
    twin = _twin_claim_rows()
    twin[-1] = [_masked(cell) for cell in twin[-1]]
    assert made == twin
    assert claims["difference"]["configuration"] == "linear"
    # Each figure is the value at its path in the cited Comparison, its interval beside it.
    code, read, err = run_json("journey", "--study", study, "--part", "all")
    assert code == 0 and err == ""
    claims = read["claims"]
    records = {record["comparison_id"]: record for record in layout_comparisons(study)}

    def at(record_id, path):
        value = records[record_id]
        for key in path.split("."):
            value = value[key]
        return value

    cells = [cell for row in claims["configurations"] for cell in (row["development"], row["final"]) if cell]
    for cell in [*cells, claims["difference"]["development"], claims["difference"]["final"]]:
        assert at(cell["record_id"], cell["path"]) == cell["value"]
        model = cell["path"].rsplit(".", 1)[0] if cell["path"].startswith("tabular.models.") else None
        interval = at(cell["record_id"], f"{model}.intervals.mae") if model else at(cell["record_id"], "tabular.differences.mae")
        assert (interval["low"], interval["high"]) == (cell["low"], cell["high"])
    minimum = journey.applied_criterion(json.loads((ROOT / "examples" / "auto_mpg" / "workload.json").read_bytes()), read["steps"])["min_share"]
    for side in claims["criterion"].values():
        bound = side["bound"]
        assert bound["reference"] == at(bound["record_id"], bound["path"]) and bound["minimum"] == minimum
        assert math.isclose(bound["value"], bound["reference"] * (1 - minimum))


def _twin_end(selector):
    """The records of the twin's completed end screen that `selector` keeps."""
    return [element for element in json.loads(REFERENCE.with_name("15-done.dom.json").read_bytes())["current"] if selector(element)]


def test_the_end_serves_the_twins_criterion_words_with_their_numbers_cited(comparison_walk):
    study, _, _, kept = comparison_walk
    final = json.loads(kept["18-done.journey.out"])["claims"]["criterion"]["final"]
    line, = _twin_end(lambda element: "ht-crit" in element["classes"])
    twin_words = line["text"].removeprefix("Your criterion, ").split(" ( or better)")[0]
    assert "".join(segment["text"] for segment in final["words"]) == twin_words
    criterion = _decision(study, "success_criterion")
    workload = json.loads((ROOT / "examples" / "auto_mpg" / "workload.json").read_bytes())
    cited = [segment for segment in final["words"] if "record_id" in segment]
    assert cited == [
        {"text": "10", "value": 0.1, "path": "derived.min_share", "record_id": "UUID", "format": "pts0"},
        {"text": "4.5", "value": workload["brief"]["current_method_error"]["value"], "path": "brief.current_method_error.value",
         "record_id": "workload-SHORT", "format": "f1"},
    ]
    code, read, err = run_json("journey", "--study", study, "--part", "all")
    assert code == 0 and err == ""
    served = [segment["record_id"] for segment in read["claims"]["criterion"]["final"]["words"] if "record_id" in segment]
    assert served[0] == criterion["decision_id"]
    evidence = json.loads(run_cli("journey", "--study", study, "--part", "evidence", "--json")[1])
    assert evidence["values"]["byId"][served[0]]["derived"]["min_share"] == 0.1
    assert evidence["values"]["byId"][served[1]]["brief"]["current_method_error"]["value"] == workload["brief"]["current_method_error"]["value"]
    # The chosen model's final error, beside the bound, as the twin's line cites it.
    chosen = next(row for row in read["claims"]["configurations"] if row["chosen"])
    value = read["claims"]["criterion"]["final"]["value"]
    assert (value["record_id"], value["path"], value["value"]) == (chosen["final"]["record_id"], chosen["final"]["path"], chosen["final"]["value"])
    assert value["text"] == chosen["final"]["text"].split(" [")[0]


def test_the_end_serves_the_bootstrap_level_of_the_final_comparison(comparison_walk):
    study, _, _, kept = comparison_walk
    level = json.loads(kept["18-done.journey.out"])["claims"]["level"]
    title, = _twin_end(lambda element: element["tag"] == "figcaption" and "on one scale" in element["text"])
    assert f"(bootstrap interval, {level['text']})" in title["text"]
    code, read, err = run_json("journey", "--study", study, "--part", "all")
    assert code == 0 and err == ""
    level = read["claims"]["level"]
    final = next(row for row in read["claims"]["configurations"] if row["chosen"])["final"]
    record = next(record for record in layout_comparisons(study) if record["comparison_id"] == level["record_id"])
    assert (level["record_id"], level["path"], level["format"]) == (final["record_id"], "tabular.level", "pct0")
    assert record["tabular"]["level"] == level["value"] == 0.95


def test_the_end_says_what_comes_next_without_a_handoff_receipt(comparison_walk):
    _, _, _, kept = comparison_walk
    read = json.loads(kept["18-done.journey.out"])
    span, = _twin_end(lambda element: "data-verbatim" in element["data"] and element["text"].startswith("What comes next"))
    # The twin's text goes on with the Azure ML export, which row G-6 omits.
    handoff, azure = span["text"].split(" The chosen model, ", 1)
    assert azure.startswith("the linear regression, can also be exported as an Azure ML project")
    assert read["deliverables"] == [] and read["after"] == {"text": handoff, "handoff": None}
    for state in KEPT_STATES[:-1]:
        assert json.loads(kept[f"{state}.journey.out"])["after"] is None, state


def test_the_end_serves_the_write_sequence_of_each_look_and_of_the_opening(comparison_walk):
    study, _, _, kept = comparison_walk
    ledger = json.loads(kept["18-done.journey.out"])["ledger"]
    looks = [mark for mark in ledger["marks"] if mark["kind"] == "look"]
    openings = [mark for mark in ledger["marks"] if mark["kind"] == "opening"]
    counted = next(line for line in ledger["lines"] if line["id"] == "target_looks")
    twin_marks = _twin_end(lambda element: "data-ledger-mark" in element["data"])
    assert len(looks) == counted["eda"] == len([mark for mark in twin_marks if "ht-tl-look" in mark["classes"]])
    assert len(openings) == 1 == len([mark for mark in twin_marks if "ht-tl-opening" in mark["classes"]])
    assert ledger["marks"] == [*looks, *openings]
    sequences = [mark["write_sequence"] for mark in looks]
    assert sequences == sorted(sequences)
    journal = write_journal.entries(study)
    written = {position: [item["kind"] for item in entry.get("written", ())] for position, entry in enumerate(journal, 1)}
    # Each exploration look is the write that recorded it with its target mark; the two diagnostics follow the Models' fits
    # and the variants' Comparisons.
    assert sum(study_write.TARGET_LOOK in written[sequence] for sequence in sequences) == counted["eda"] - 2
    opening, = openings
    assert "final_test_opening" in journal[opening["write_sequence"] - 1]
    assert all(sequence < opening["write_sequence"] for sequence in sequences)
