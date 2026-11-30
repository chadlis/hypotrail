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
from test_tabular_run import authorize_export, execute
from test_tabular_split_pause import _advance, _authorize_split, _split_inputs

from hypotrail import cli
from hypotrail.core import artifacts, canonical, decisions, explorations, lock, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.cite import Unavailable
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.tabular import exploration_records, journey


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
    assert "comparison_option" not in explicit["pause"]
    assert "".join(segment["text"] for segment in pause["explain"]) == explain
    assert explicit["pause"]["digest"] == [] and explicit["pause"]["proposal"] is None and explicit["pause"]["explain"] == []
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


def test_native_framing_does_not_open_assessments_or_comparisons_for_decisions(tmp_path, monkeypatch):
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    code, explored, err = _advance(study, queued["write_sequence"], "synthetic-bounded-framing-eda")
    assert code == 0 and err == "", explored

    code, baseline, err = execute(
        study, "mean_baseline", sequence=explored["write_sequence"], request_id="synthetic-unrelated-framing-attempt",
    )
    assert code == 0 and err == "", baseline
    code, scored, err = run_json(
        "assess", "--study", study, "--observations", baseline["observation_set_id"], "--scorer", "regression_mae_v1",
        "--references", "tabular_dev", "--read-sequence", write_journal.write_sequence(study),
    )
    assert code == 0 and err == "", scored
    assessment = scored["assessment"]["assessment_id"]
    recorded = {record["question_id"]: record for record in decisions.records(study)}
    first, split, preparation = (recorded[f"journey:{step}"] for step in ("discover_data", "split", "preprocessing"))
    original_open = Path.open

    def refuse_body(path, *args, **kwargs):
        assert path.name not in ("assessment.json", "comparison.json"), "Native framing opened an unrelated record body"
        return original_open(path, *args, **kwargs)

    def refuse_inventory(*_args, **_kwargs):
        pytest.fail("Native framing used a generic evidence inventory")

    def current():
        before = write_journal.entries(study)
        with monkeypatch.context() as guard:
            guard.setattr(Path, "open", refuse_body)
            guard.setattr(layout, "assessment_records", refuse_inventory)
            guard.setattr(layout, "comparison_records", refuse_inventory)
            code, result, err = run_json("journey", "--study", study, "--part", "all")
        assert code == 0 and err == "", result
        assert write_journal.entries(study) == before
        return result

    pending = current()
    pause = pending["pause"]
    assert pause == explored["pause"]
    assert [row["state"] for row in pending["steps"]["list"][:8]] == ["done"] * 8
    code, continued, err = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:train_eda", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--artifact", first["revision"],
        "--request-id", "synthetic-bounded-framing-continue", "--read-sequence", pending["write_sequence"],
    )
    assert code == 0 and err == "", continued
    ready = current()
    assert ready["steps"]["current"]["step"] == "models"
    assert ready["steps"]["list"][8]["decision"]["decision_id"] == continued["decision"]["decision_id"]

    def untrusted_reply(step, question, label, option_id="continue"):
        scope = {
            "id": step, "kind": "action" if option_id == "continue" else "decision",
            "question": question, "options": [{"id": option_id, "label": label}],
        }
        choice = {"question": question, "option": label, "cited_ids": [assessment]}
        return decisions.decide(
            study, author="proxy", source="Synthetic test fixture", question=question, option=label,
            question_id=f"journey:{step}", option_id=option_id, cited_ids=[assessment],
            request_id=f"synthetic-untrusted-{step}", read_sequence=write_journal.write_sequence(study),
            journey_pause=lambda *_: scope, journey_choice=lambda *_: choice,
        )

    newest, replayed = untrusted_reply("train_eda", pause["question"], pause["options"][0]["label"])
    assert not replayed and newest["cited_ids"] == [assessment]
    unfinished = current()
    assert unfinished["steps"]["current"] == {"step": "train_eda", "n": 9}
    row = unfinished["steps"]["list"][8]
    assert row["reopened"] and row["decision"]["decision_id"] == continued["decision"]["decision_id"]

    original_records = decisions.records

    def drifted_records(folder):
        return [
            {**record, "write_sequence": record["write_sequence"] - 2}
            if record["decision_id"] == continued["decision"]["decision_id"] else record
            for record in original_records(folder)
        ]

    with monkeypatch.context() as corrupt:
        corrupt.setattr(decisions, "records", drifted_records)
        row = current()["steps"]["list"][8]
        assert row["reopened"] and row["decision"] is None

    newest, replayed = untrusted_reply("preprocessing", preparation["question"], preparation["option"], preparation["option_id"])
    assert not replayed and newest["cited_ids"] == [assessment]
    reopened_preparation = current()
    assert reopened_preparation["steps"]["current"] == {"step": "preprocessing", "n": 8}
    row = reopened_preparation["steps"]["list"][7]
    assert row["reopened"] and row["decision"]["decision_id"] == preparation["decision_id"]

    newest, replayed = untrusted_reply("split", split["question"], split["option"], split["option_id"])
    assert not replayed and newest["cited_ids"] == [assessment]
    reopened_split = current()
    assert reopened_split["steps"]["current"] == {"step": "split", "n": 4}
    row = reopened_split["steps"]["list"][3]
    assert row["reopened"] and row["decision"]["decision_id"] == split["decision_id"]

    newest, replayed = untrusted_reply("discover_data", first["question"], first["option"])
    assert not replayed and newest["cited_ids"] == [assessment]
    reopened = current()
    assert reopened["steps"]["current"] == {"step": "discover_data", "n": 1}
    row = reopened["steps"]["list"][0]
    assert row["reopened"] and row["decision"]["decision_id"] == first["decision_id"]

    code, explicit, err = run_json("journey", "--study", study, "--step", "discover_data", "--part", "path")
    assert code == 0 and err == "", explicit
    explicit_row, = explicit["steps"]["list"]
    assert not explicit_row["reopened"] and explicit_row["decision"]["decision_id"] == newest["decision_id"]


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


def test_preparation_quality_parts_run_through_the_real_read_tool(tmp_path, monkeypatch):
    from test_run_tool_end_to_end import the_tool

    study = _walk_native_framing(
        tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), target_values=(12, 28, 25, 36, 44),
    )
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-quality-tool-read")
    assert code == 0 and err == "", advanced
    journal = write_journal.entries(study)
    study_arg = f"--study={study}"

    def through_tool(selectors, *args):
        answer = the_tool(tmp_path, {"study": str(study), **selectors}, tool="hypotrail_read_study")
        assert answer["calls"] == [["journey", study_arg, *args, "--json"]]
        assert len(answer["text"].encode("utf-8")) <= 8000
        _, encoded = answer["text"].split("\n", 1)
        return json.loads(encoded)

    pause = through_tool({}, "--part=pause", "--step=current")
    direct = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
    assert pause == {key: direct[key] for key in ("pause", "steps", "write_sequence")}
    locator = pause["pause"]["quality_fold"]
    sequence = locator["write_sequence"]
    assert sequence == pause["write_sequence"]
    assert locator["parts"] == ["first", "second"]

    rendered = []
    for part in locator["parts"]:
        selectors = {"part": "preparation-quality", "quality_part": part, "at_sequence": sequence}
        args = ("--part=preparation-quality", f"--quality-part={part}", f"--at-sequence={sequence}")
        code, expected, err = run_json("journey", study_arg, *args)
        assert code == 0 and err == ""
        reply = through_tool(selectors, *args)
        assert reply == {key: expected[key] for key in ("schema_version", "write_sequence", "part", "title", "segments")}
        rendered.extend(reply["segments"])

    visible = "".join(segment["text"] for segment in rendered)
    assert visible.startswith("horsepower:")
    assert len(visible.splitlines()) == 8
    assert any(segment.get("path") == "values.n_rows" for segment in rendered)

    previous = through_tool({"part": "pause", "step": "preprocessing"}, "--part=pause", "--step=preprocessing")
    code, expected, err = run_json("journey", study_arg, "--part=pause", "--step=preprocessing")
    assert code == 0 and err == ""
    assert previous == {key: expected[key] for key in ("pause", "steps", "write_sequence")}
    assert "quality_fold" not in previous["pause"]

    previous_sequence = sequence - 2
    stale = through_tool(
        {"part": "preparation-quality", "quality_part": "first", "at_sequence": previous_sequence},
        "--part=preparation-quality", "--quality-part=first", f"--at-sequence={previous_sequence}",
    )
    assert stale["code"] == "STUDY_CHANGED"
    assert stale["details"]["write_sequence"] == sequence
    assert "segments" not in stale
    assert write_journal.entries(study) == journal


@pytest.mark.parametrize("unverified", [None, "body", "sample", "legacy", "inconsistent"])
def test_native_preparation_digest_names_only_verified_aggregate_looks(tmp_path, monkeypatch, unverified):
    study = _walk_native_framing(
        tmp_path, monkeypatch, horsepower=(10, 12, 11, 11, 100), target_values=(12, 28, 25, 36, 44),
    )
    code, advanced, err = _advance(study, write_journal.write_sequence(study), "synthetic-quality-before-look")
    assert code == 0 and err == "" and advanced["pause"]["id"] == "preprocessing"
    analyses = [("target_summary", ()), ("mean_by", ("--column", "horsepower")), ("target_summary", ())]
    if unverified == "sample":
        analyses.append(("data_card", ()))
    historical_export = tmp_path / "historical.csv"
    historical_export.write_bytes((tmp_path / "development.csv").read_bytes().replace(b",synthetic\n", b",historical\n"))
    for index, (analysis, args) in enumerate(analyses):
        with monkeypatch.context() as source:
            if analysis == "mean_by":
                authorize_export(source, historical_export)
            code, looked, err = run_json(
                "explore", "--study", study, "--analysis", analysis, *args,
                "--read-sequence", write_journal.write_sequence(study), "--request-id", f"synthetic-prior-target-look-{index}",
            )
        assert code == 0 and err == "" and looked["exploration"]["reads_target"] is True
    latest = looked["exploration"]
    location = study / latest["artifact"]["path"]
    encoded = location.read_bytes()
    before = write_journal.entries(study)
    if unverified == "body":
        location.write_bytes(encoded + b" ")
    if unverified in ("legacy", "inconsistent"):
        record = canonical.loads(encoded)
        if unverified == "legacy":
            record["values"].pop("target_looks_after", None)
        else:
            record["values"]["target_looks_after"] = 2
        identifier = f"exploration-{canonical.digest(record)}"
        artifacts.publish_record(study, explorations.record_path(identifier), record, role=study_write.EXPLORATION)
        substituted = {**before[-1], "written": [{**item, "id": identifier} for item in before[-1]["written"]]}
        projected = [*before[:-1], substituted]
        monkeypatch.setattr(write_journal, "since", lambda *_args, **_kwargs: (len(projected), projected))
        if unverified == "legacy":
            with monkeypatch.context() as legacy:
                legacy.setattr(write_journal, "entries", lambda _study: projected)
                code, replay, err = run_json(
                    "explore", "--study", study, "--analysis", "target_summary",
                    "--read-sequence", len(projected) - 2, "--request-id", "synthetic-prior-target-look-2",
                )
            assert code == 0 and err == "" and replay["replayed"], replay
            replayed = replay["exploration"]
            assert replayed["exploration_id"] == identifier
            assert artifacts.read_verified(study, replayed["artifact"]) == canonical.dumps(record)
    if unverified == "sample":
        assert "target_looks_after" not in canonical.loads(encoded)["values"]
        verify = explorations.verify_body

        def refuse_sample(header):
            assert header.metadata["analysis"] != "data_card"
            return verify(header)

        monkeypatch.setattr(explorations, "verify_body", refuse_sample)
    read = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
    assert read["ledger"]["target_looks"] == len(analyses)
    chat = json.loads(REFERENCE.with_name("08-preprocessing.chat.json").read_bytes())
    base = chat[0]["parts"][1]["text"].split(" Look at the target:")[0]
    expected = base
    if unverified is None:
        expected += (
            " This preparation is proposed after 3 look(s) at the target (a target mean by group (horsepower) "
            "and the target summary). A look at the target is an analysis that read the variable to predict. "
            "This is not a mistake: it is recorded because a choice guided by the target can make the development "
            "figures slightly optimistic."
        )
    else:
        expected += " Stale, not cited." if unverified == "inconsistent" else " Not executed yet."
        assert all(segment.get("path") != "values.target_looks_after" for segment in read["pause"]["digest"])
    assert "".join(segment["text"] for segment in read["pause"]["digest"]) == expected
    if unverified is None:
        assert len(before[-1]["written"]) == 2
        assert {
            "text": "3", "value": 3, "format": "compact_decimal2", "path": "values.target_looks_after",
            "record_id": latest["exploration_id"],
        } in read["pause"]["digest"]
        assert canonical.loads(artifacts.read_verified(study, latest["artifact"]))["values"]["target_looks_after"] == 3
        code, replay, err = run_json(
            "explore", "--study", study, "--analysis", "target_summary",
            "--read-sequence", len(before) - 2, "--request-id", "synthetic-prior-target-look-2",
        )
        assert code == 0 and err == "" and replay["replayed"], replay
        assert replay["exploration"] == latest and location.read_bytes() == encoded
        first_sentence = expected.split(" A look at the target is")[0]
        with monkeypatch.context() as budget:
            budget.setattr(journey.guide, "_MAX_DIGEST_WORDS", len(first_sentence.split()))
            trimmed = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
        assert "".join(segment["text"] for segment in trimmed["pause"]["digest"]) == base
        activity_words = journey._guide_activity_words
        literal = "{synthetic_column}"

        def literal_column(activity, audience):
            return activity_words(activity, audience).replace("horsepower", literal)

        monkeypatch.setattr(journey, "_guide_activity_words", literal_column)
        plain = _check_framing_pause(study, "08-preprocessing-pause.json", 8)
        assert "".join(segment["text"] for segment in plain["pause"]["digest"]) == expected.replace(
            "(horsepower)", f"({literal})",
        )
    assert write_journal.entries(study) == before


def test_prior_look_names_cannot_substitute_another_journaled_artifact(tmp_path, monkeypatch):
    study = _walk_native_framing(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    for analysis in ("target_summary", "data_card"):
        code, receipt, err = run_json(
            "explore", "--study", study, "--analysis", analysis,
            "--read-sequence", write_journal.write_sequence(study), "--request-id", f"synthetic-identity-{analysis}",
        )
        assert code == 0 and err == "" and receipt["exploration"]["reads_target"] is True
    stored = write_journal.entries(study)
    summary_begin, summary_end, sample_begin, sample_end = stored[-4:]
    record, mark = summary_end["written"]
    structural = {**summary_end, "written": [record, {**mark, "kind": study_write.EXPLORATION_WITHOUT_TARGET}]}
    legacy_sample = {**sample_end, "written": sample_end["written"][:1]}
    projected = [summary_begin, structural, summary_begin, summary_end, sample_begin, legacy_sample]

    look_ids = exploration_records.target_look_ids(study, projected)
    assert look_ids == (sample_end["written"][0]["id"],)
    assert exploration_records.development_look_evidence(study, projected, look_ids) is Unavailable.MISSING
    assert write_journal.entries(study) == stored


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
    assert read["steps"]["current"] == {"step": "train_eda", "n": 9}
    assert read["pause"]["id"] == "train_eda" and read["pause"]["kind"] == "action"
    kept = _check_framing_pause(study, "10-train_eda-read.json", 10, "--step", "train_eda")
    assert read["pause"]["question"] == kept["pause"]["question"]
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
    assert next_step["steps"]["current"] == {"step": "models", "n": 10}
    assert next_step["steps"]["list"][8]["decision"]["decision_id"] == continued["decision"]["decision_id"]


def _queue_structural_work(tmp_path, monkeypatch):
    study, _ = _reach_criterion(tmp_path, monkeypatch, "mae")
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
    assert preparation_read["pause"]["value"]["id"] == "default"
    assert preparation_read["steps"]["list"] == [next_read["steps"]["list"][7]]
    selector = ("journey", "--study", study, "--part", "pause", "--step", "preprocessing", "--value", "default")
    code, explicit, err = run_cli(*selector, "--json")
    assert code == 0 and err == ""
    explicit_read = json.loads(explicit)
    assert explicit_read["pause"]["proposal"] is None and explicit_read["pause"]["explain"] == []
    code, refused, _ = _advance(study, advanced["write_sequence"], "synthetic-repeat-quality")
    assert code != 0 and refused["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == committed
    code, refused, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "structural_eda")
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"

    pause = advanced["pause"]
    adopted = (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:preprocessing", "--option-id", "default", "--question", pause["question"],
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
    assert json.loads(explicit_off_current) == {**explicit_read, "write_sequence": routed["write_sequence"]}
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
    assert code == 0 and err == "" and current["pause"] == advanced["pause"]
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
