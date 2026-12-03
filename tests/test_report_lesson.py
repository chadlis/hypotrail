"""Lesson publication from a sealed Study records a receipt without opening a dataset."""

import pytest

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import canonical, exposure


def test_the_lesson_command_publishes_the_guided_page_and_a_current_receipt(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="step-one-done")[0] == 0
    before = sequence(study)
    output = tmp_path / "lesson.html"
    command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    page = output.read_text()
    for title in ("Why this chart", "How to read it", "What we conclude", "Watch out"):
        assert title in page
    for chapter in range(1, 10):
        assert f'id="ch{chapter}"' in page
    assert "The question and the data" in page
    assert "<table" in page
    assert 'data-result-id="' in page and 'data-path="' in page
    assert exposure.entries(study) == []
    receipt = command("journey", "--study", study, "--part", "path")["deliverables"][0]
    assert receipt["status"] == "current"
    assert receipt["write_sequence"] == before
    assert receipt["files"] == [{"name": "lesson.html", "sha256": canonical.sha256_hex(output.read_bytes())}]

    code, refused, _ = run_json("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    assert code != 0 and refused["error"]["code"] == "STUDY_CHANGED"
    assert sequence(study) == before + 2


def test_a_lesson_after_the_opening_records_one_exposure_without_final_values(tmp_path, monkeypatch):
    from hypotrail.ml.tabular import final_test

    study, _ = _development_study(tmp_path, monkeypatch)
    monkeypatch.setattr(final_test, "has_opened_before", lambda path: path == study)
    before = sequence(study)
    output = tmp_path / "lesson.html"
    published = command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
    entries = exposure.entries(study)
    assert len(entries) == 1
    assert published["report"]["exposure"] == {"recorded": True, "entry_id": entries[0]["entry_id"]}
    assert entries[0]["comparison_ids"] == []
    assert output.is_file()


@pytest.mark.parametrize("warning", ["Conclusion: exploratory", "criterion revised after the final test was opened"])
def test_the_lesson_carries_the_late_criterion_warning_without_replacing_the_conclusion(warning):
    from hypotrail.ml.tabular.journey import lesson_catalog
    from hypotrail.report.lesson import render

    conclusion = {"text": "The original conclusion."}
    journey = {"cards": {"steps": []}, "claims": {"conclusion": conclusion}}
    copy = lesson_catalog()
    before, _ = render(journey, copy)
    assert b"The original conclusion." in before and warning.encode() not in before

    journey["claims"]["conclusion"] = {**conclusion, "status": "exploratory"}
    journey["criterion_revision"] = {
        "note": "criterion revised after the final test was opened", "status": "exploratory",
    }
    after, _ = render(journey, copy)
    assert b"The original conclusion." in after
    assert warning.encode() in after


def test_the_lesson_keeps_the_ported_verdict_and_cites_its_recorded_numbers():
    import json
    import re
    from pathlib import Path

    from hypotrail.ml.tabular.journey import lesson_catalog
    from hypotrail.report.lesson import render

    kept = Path(__file__).parents[1] / "clients" / "vscode" / "test" / "cli" / "parity-mpg" / "18-done.journey.out"
    journey = json.loads(kept.read_bytes())
    recorded = journey["claims"]["conclusion"]["text"]
    page, cited = render(journey, lesson_catalog())
    paragraphs = re.findall(r"<p>(.*?)</p>", page.decode())
    [verdict] = [paragraph for paragraph in paragraphs if re.sub(r"<[^>]+>", "", paragraph) == recorded]
    assert '<span data-result-id="workload-SHORT" data-path="memberships.public_check">40</span>' in verdict
    assert '<span data-result-id="UUID" data-path="tabular.models.candidate.mae">5.80</span>' in verdict
    assert {"workload-SHORT", "UUID"} <= cited

    journey["claims"]["conclusion"]["text"] = "The guide proposed a limit of 123 mpg."
    page, _ = render(journey, lesson_catalog())
    assert b"The guide proposed a limit of 123 mpg." not in page


def test_the_four_kept_walk_stages_publish_guided_figures_without_accessing_rows(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    import re

    from hypotrail.ml.tabular import final_test, journey

    study, _ = _development_study(tmp_path, monkeypatch)
    snapshots = Path(__file__).parents[1] / "clients" / "vscode" / "test" / "cli" / "parity-mpg"
    stages = (
        ("01-discover_data", None),
        ("07-structural_eda-run", "partition_strata"),
        ("14-model_choice-pause", "model_dots"),
        ("18-done", "dev_vs_final"),
    )
    for state, chart in stages:
        snapshot = json.loads((snapshots / f"{state}.journey.out").read_bytes())
        opened = state == "18-done"
        before = sequence(study)
        snapshot["write_sequence"] = before
        final_slot = {"final_test.evaluation": "fixture-final-comparison"} if opened else {}

        def read(*args, part, **kwargs):
            if part == "all":
                return snapshot.copy()
            assert part == "evidence"
            return {"write_sequence": before, "values": {"bySlot": final_slot}}

        monkeypatch.setattr(journey, "read", read)
        monkeypatch.setattr(final_test, "has_opened_before", lambda _: opened)
        output = tmp_path / f"{state}.html"
        command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(before))
        page = output.read_text()
        assert len(re.findall(r'<section id="ch\d">', page)) == 9
        assert len(exposure.entries(study)) == int(opened)
        if opened:
            for kind in ("folds", "bars", "histogram", "trend_by_bins", "correlation", "distribution_before_after"):
                assert f'<figure data-chart="{kind}">' in page
        if chart:
            figure = re.search(f'<figure data-chart="{chart}">(.*?)</figure>', page)
            assert figure and "<svg" in figure[1] and 'data-result-id="' in figure[1]
            assert all(label in figure[1] for label in ("Why this chart", "How to read it", "What we conclude", "Watch out"))


def test_lesson_publication_at_four_live_development_stages(tmp_path, monkeypatch):
    import csv
    import json

    from _parity_late_walk import FOLDS, _rows, walk
    from _study_helpers import EXAMPLES
    from test_tabular_init import initialize
    from test_tabular_run import authorize_export

    rows = _rows()
    directory = tmp_path / "examples" / "auto_mpg"
    directory.mkdir(parents=True)
    workload = directory / "workload.json"
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    assignment = tmp_path / "assignments.csv"
    roster = ("row_id,partition,fold\n" + "".join(f"{row['row_id']},dev,{row['fold']}\n" for row in rows)
              + "sealed-a,public_check,\nsealed-b,public_check,\n").encode()
    assignment.write_bytes(roster)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(roster), "dev": len(rows), "public_check": 2, "folds": FOLDS}
    workload.write_bytes(canonical.dumps(declaration))
    study = tmp_path / "study"
    initialize((directory.parent, workload, assignment), study)
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, export)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE", raising=False)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_SHA256", raising=False)

    def publish(name, *, expects=None):
        output = tmp_path / f"{name}.html"
        receipt = command("report", "--study", study, "--lesson", "--out", output, "--read-sequence", str(sequence(study)))
        html = output.read_text()
        assert receipt["report"]["exposure"]["recorded"] is False
        if expects:
            assert expects in html
        assert "The question and the data" in html

    class ModelChoiceReached(Exception):
        pass

    def stop_before_choice(state, _):
        if state == "14-model_choice-pause":
            raise ModelChoiceReached

    publish("beginning")
    try:
        for state, _, _ in walk(study, stop_before_choice):
            if state == "06-success_criterion-pause":
                publish("framing", expects='data-chart="folds"')
            if state == "12-model_variant-pause":
                publish("models", expects='data-chart="model_dots"')
    except ModelChoiceReached:
        pass
    current = read_pause(study)
    assert current["pause"]["id"] == "model_choice"
    assert answer(study, current, option="adopt", value="mean_baseline", request_id="keep-reference")[0] == 0
    current = read_pause(study)
    assert current["pause"]["id"] == "conclusion"
    assert answer(study, current, option="adopt", value="inconclusive", request_id="record-limit")[0] == 0
    publish("closing", expects="The conclusion")
    assert exposure.entries(study) == []


def test_lesson_keeps_suppressed_groups_hidden_and_distinguishes_preparation_series():
    from hypotrail.report.lesson import _chart

    groups = {"chart": "trend_by_bins", "text": "Trend", "chart_data": {
        "groups": [{"mean": 12}, {"n_rows": 3}, {"mean": 22}],
    }}
    assert "<svg" in _chart(groups)
    assert "Group B" not in _chart(groups)

    bins = [{"low": 0, "high": 5, "n_rows": 40}]
    transformed = [{"low": 0, "high": 2, "n_rows": 40}]
    question = {"chart": "distribution_before_after", "text": "Preparation", "chart_data": {"bins": bins}}
    before = _chart(question)
    question["chart_data"] = {"bins": bins, "log_bins": transformed}
    both = _chart(question)
    assert 'data-series="before"' in before
    assert 'data-series="after"' in both
    assert "After preparation" in both

    verdicts = {"chart": "verdicts_table", "text": "Checks", "chart_data": {"columns": [
        {"column": "acceleration", "kept": False, "changed": False},
        {"column": "weight", "kept": True, "changed": False},
    ]}}
    assert "excluded" in _chart(verdicts)
    verdicts["id"] = "prep.unchanged"
    assert "acceleration" not in _chart(verdicts) and "weight" in _chart(verdicts)
