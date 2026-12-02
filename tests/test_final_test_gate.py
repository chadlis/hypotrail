"""The final test opened once in the walk (Parity v1 T18, OD-2 option A), on synthetic rows only."""

import csv
import json
import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from _study_helpers import EXAMPLES, run_json
from test_tabular_init import initialize

from hypotrail.core import canonical, decisions
from hypotrail.core import study as layout
from hypotrail.core.errors import HypotrailError

QUESTION = "Do you open the holdout (final test) now, once?"
OPTION = "Open the final test once"
WORDS = "Yes, I open the final test now, because my choices are fixed."
# Distinctive synthetic final-test targets: none may reach a printed object.
FINAL_TARGETS = {7: 16.03125, 8: 20.03125}
COLUMNS = ("mpg", "cylinders", "displacement", "horsepower", "weight", "acceleration", "model_year", "origin", "car_name")


def _row(row_id, fold, item, mpg):
    return {
        "row_id": row_id, "fold": fold, "mpg": mpg, "cylinders": item, "displacement": 100, "horsepower": 50,
        "weight": 2100, "acceleration": 1000 - item, "model_year": 77, "origin": "1", "car_name": "synthetic",
    }


def _write_export(path, rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *COLUMNS], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _authorize(monkeypatch, export, *, final=False):
    kind = "FINAL" if final else "DEV"
    monkeypatch.setenv(f"HYPOTRAIL_TABULAR_{kind}_FILE", str(export))
    monkeypatch.setenv(f"HYPOTRAIL_TABULAR_{kind}_SHA256", canonical.sha256_hex(export.read_bytes()))


def _development_study(tmp_path, monkeypatch, *, opens=True):
    examples = tmp_path / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    declaration["final_test"] = {"opened_in_walk": opens}
    memberships = ("row_id,partition,fold\n" + "".join(
        f"dev-{item},dev,{(item - 1) // 3 + 1}\n" for item in range(1, 7)
    ) + "final-7,public_check,\nfinal-8,public_check,\n").encode()
    assignment = tmp_path / "assignment.csv"
    assignment.write_bytes(memberships)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(memberships), "dev": 6, "public_check": 2, "folds": 2}
    (directory / "workload.json").write_bytes(canonical.dumps(declaration))
    study = tmp_path / "study"
    initialize((examples, directory / "workload.json", assignment), study)
    development = tmp_path / "development.csv"
    _write_export(development, [_row(f"dev-{item}", (item - 1) // 3 + 1, item, 2 * item + 1) for item in range(6, 0, -1)])
    _authorize(monkeypatch, development)
    return study, development


@pytest.fixture
def opened_walk(tmp_path, monkeypatch, request):
    study, development = _development_study(tmp_path, monkeypatch, opens=getattr(request, "param", True))
    final = tmp_path / "final.csv"
    _write_export(final, [_row(f"final-{item}", "", item, mpg) for item, mpg in FINAL_TARGETS.items()])
    _authorize(monkeypatch, final, final=True)
    return study, development, final


def command(*args):
    code, payload, err = run_json(*args)
    assert code == 0, (payload, err)
    return payload


def sequence(study):
    return command("status", "--study", study)["write_sequence"]


def fit(study, configuration, partition="dev", request_id=None):
    return run_json(
        "run", "ml", "--study", study, "--config", configuration, "--partition", partition,
        "--request-id", request_id or f"{partition}-{configuration}", "--read-sequence", str(sequence(study)),
    )


def assess(study, observation_set_id):
    return run_json(
        "assess", "--study", study, "--observations", observation_set_id, "--scorer", "regression_mae_v1",
        "--references", "tabular_dev", "--read-sequence", str(sequence(study)),
    )


def compare(study, control, candidate):
    return run_json(
        "compare", "--study", study, "--control", control, "--candidate", candidate, "--read-sequence", str(sequence(study)),
    )


def develop(study):
    attempts = {}
    for configuration in ("mean_baseline", "linear"):
        code, payload, err = fit(study, configuration)
        assert code == 0, (payload, err)
        attempts[configuration] = payload["attempt"]["attempt_id"]
    return attempts


def pause(study, spec):
    return {"id": "final_test", "kind": "action", "question": QUESTION, "options": [{"id": "continue", "label": OPTION}]}


def open_final_test(study, cited, *, author="human", request_id="open-final-test"):
    return decisions.decide(
        study, question=QUESTION, option=OPTION, author=author, cited_ids=cited, request_id=request_id,
        read_sequence=sequence(study), question_id="journey:final_test", option_id="continue",
        words=[("text", WORDS)] if author == "human" else [], source=None if author == "human" else "rule",
        journey_pause=pause,
    )


def refused(result):
    code, payload, _ = result
    return code != 0 and payload["error"]["code"] == "PUBLIC_CHECK_REFUSED"


def printed_values(payload):
    text = json.dumps(payload)
    return [value for value in FINAL_TARGETS.values() if repr(value) in text]


def test_the_first_row_access_records_the_opening_and_later_study_changes(tmp_path, monkeypatch):
    from _parity_late_walk import answer, read_pause
    from hypotrail.core import attempts, write_journal
    from hypotrail.ml.tabular import development

    study, _ = _development_study(tmp_path, monkeypatch)
    development_attempt = develop(study)["linear"]
    opening, _ = open_final_test(study, [development_attempt])
    assert "opened_at" not in command("journey", "--study", study, "--part", "all")["pills"]["final_test"]
    before_opening = sequence(study)
    instant = "2026-02-01T10:12:34+00:00"
    monkeypatch.setattr(attempts, "now", lambda: instant)
    empty = tmp_path / "opening-probe"
    empty.touch()
    _authorize(monkeypatch, empty, final=True)
    probe_inode = empty.stat().st_ino
    fdopen = os.fdopen
    events_at_access = []

    class Probe:
        def __init__(self, stream):
            self.fileno = stream.fileno

        def read(self):
            events_at_access.append([
                entry["final_test_opening"] for entry in write_journal.entries(study)
                if "final_test_opening" in entry
            ])
            raise OSError("Stop at the row access boundary")

    @contextmanager
    def stop_before_rows(fd, *args):
        with fdopen(fd, *args) as stream:
            yield Probe(stream) if os.fstat(fd).st_ino == probe_inode else stream

    # Only the tabular source reader uses this proxy. Journal and lock writes use the real os module.
    proxy = SimpleNamespace(**{**vars(os), "fdopen": stop_before_rows})
    monkeypatch.setattr(development, "os", proxy)

    code, stale, _ = run_json(
        "run", "ml", "--study", study, "--config", "linear", "--partition", "public_check",
        "--request-id", "stale-opening", "--read-sequence", before_opening - 1,
    )
    assert code != 0 and stale["error"]["code"] == "STUDY_CHANGED"
    assert events_at_access == [] and sequence(study) == before_opening

    code, refused_access, _ = fit(study, "linear", "public_check")
    assert code != 0 and refused_access["error"]["code"] == "DATA_MISSING", refused_access
    event = {"decision_id": opening["decision_id"], "opened_at": instant}
    assert events_at_access == [[event]]
    assert write_journal.entries(study)[before_opening]["final_test_opening"] == event
    ordinary = command("journey", "--study", study, "--part", "all")["pills"]["final_test"]
    assert ordinary.keys() == {"state", "rows", "exposures"}
    opened = command("journey", "--study", study, "--part", "all", "--opening-history")["pills"]["final_test"]
    assert opened == {"state": "opened", "rows": 2, "exposures": 0, "opened_at": instant, "changed_after": []}

    monkeypatch.setattr(attempts, "now", lambda: "2026-02-02T10:12:34+00:00")
    assert fit(study, "linear", "public_check")[0] != 0
    assert events_at_access == [[event], [event]]
    observation = attempts.read_observation_set(study, layout.read_manifest(study, development_attempt))
    assert assess(study, observation["observation_set_id"])[0] == 0
    assert command("journey", "--study", study, "--part", "all", "--opening-history")["pills"]["final_test"] == opened

    assert answer(study, read_pause(study), option="continue", request_id="later-continue")[0] == 0
    assert answer(study, read_pause(study), option="adopt", request_id="later-prediction")[0] == 0
    changed = command("journey", "--study", study, "--part", "all", "--opening-history")["pills"]["final_test"]
    assert changed == {**opened, "state": "changed", "changed_after": ["prediction_time"]}


def test_later_results_are_the_current_result_slots_and_keep_variant_ordinals(tmp_path, monkeypatch):
    from hypotrail.ml.tabular import handle

    monkeypatch.setattr(decisions, "history", lambda study: [])
    journal = [
        {"phase": "begin"},
        {"phase": "end", "outcome": "completed", "written": [
            {"id": "stale-split"}, {"id": "current-comparison"}, {"id": "current-second-variant"},
        ]},
    ]
    steps = {"list": [
        {"step": "split", "results": ["previous-split"]},
        {"step": "model_choice", "results": ["current-comparison"]},
    ]}
    fit_slots = {"fit.variant": "previous-first-variant", "fit.variant:2": "current-second-variant"}
    assert handle.changes_after_opening(tmp_path, journal, steps, 1, fit_slots) == ["evaluate.regression", "fit.variant:2"]


def test_the_final_test_is_refused_before_the_opening_decision(opened_walk, monkeypatch):
    study, _, final = opened_walk
    develop(study)
    before = sequence(study)
    final.unlink()  # the refusal comes before any final-test read
    for configuration in ("linear", "mean_baseline"):
        assert refused(fit(study, configuration, "public_check"))
    assert sequence(study) == before
    assert all(layout.read_manifest(study, a)["effective_config"]["partition"] == "dev" for a in layout.attempt_ids(study))


def test_a_proxy_cannot_open_the_final_test(opened_walk):
    study, _, _ = opened_walk
    attempts = develop(study)
    with pytest.raises(HypotrailError, match="human Decision only"):
        open_final_test(study, [attempts["linear"]], author="proxy")
    assert refused(fit(study, "linear", "public_check"))


@pytest.mark.parametrize("opened_walk", [False], indirect=True)
def test_a_workload_that_does_not_declare_the_opening_stays_sealed(opened_walk):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["linear"]])
    code, payload, _ = fit(study, "linear", "public_check")
    assert code != 0 and payload["error"]["code"] == "PUBLIC_CHECK_REFUSED"
    assert "does not open its final test" in payload["error"]["message"]


def test_the_opening_runs_two_fits_two_assessments_and_one_comparison(opened_walk):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["mean_baseline"], attempts["linear"]])

    observations = {}
    for configuration in ("linear", "mean_baseline"):
        code, payload, err = fit(study, configuration, "public_check")
        assert code == 0, (payload, err)
        config = payload["attempt"]["effective_config"]
        assert config["partition"] == "public_check" and config["bounds"] == {"fit_partition": "dev", "validation": "final_test"}
        assert payload["attempt"]["item_counts"] == {"produced": 2, "failed": 0, "missing": 0}
        assert printed_values(payload) == []
        observations[configuration] = payload["observation_set_id"]

    # A third Configuration and a second fit of an opened one are refused.
    assert refused(fit(study, "ridge_stronger", "public_check"))
    assert refused(fit(study, "linear", "public_check", request_id="another-linear"))
    # Replaying the same request returns the recorded fit and runs nothing.
    code, replay, _ = fit(study, "linear", "public_check")
    assert code == 0 and replay["replayed"] is True

    assessments = {}
    for configuration, observation in observations.items():
        code, payload, err = assess(study, observation)
        assert code == 0, (payload, err)
        assert printed_values(payload) == []
        assessments[configuration] = payload["assessment"]
    assert refused(assess(study, observations["linear"]))
    assert {name: record["metrics"][0]["value"] for name, record in assessments.items()} == pytest.approx(
        {"linear": 2.03125, "mean_baseline": 10.03125}, abs=1e-6,
    )

    assert refused(compare(study, assessments["linear"]["assessment_id"], assessments["mean_baseline"]["assessment_id"]))
    code, payload, err = compare(study, assessments["mean_baseline"]["assessment_id"], assessments["linear"]["assessment_id"])
    assert code == 0, (payload, err)
    assert printed_values(payload) == []
    tabular = payload["comparison"]["tabular"]
    assert tabular["models"]["candidate"]["mae"] == pytest.approx(2.03125, abs=1e-6)
    assert tabular["relative_reductions"]["mae"]["point"] == pytest.approx(1 - 2.03125 / 10.03125, abs=1e-6)
    assert refused(compare(study, assessments["mean_baseline"]["assessment_id"], assessments["linear"]["assessment_id"]))

    status = command("status", "--study", study)
    assert status["exposures"]["recorded_in_this_study"] == 3
    entries = status["exposures"]["entries"]
    assert [len(e["assessment_ids"]) for e in entries] == [1, 1, 2] and [len(e["comparison_ids"]) for e in entries] == [0, 0, 1]
    assert printed_values(status) == []


def test_a_second_opening_decision_opens_nothing_more(opened_walk):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["linear"]])
    code, payload, err = fit(study, "linear", "public_check")
    assert code == 0, (payload, err)
    code, ridge, err = fit(study, "ridge_stronger")
    assert code == 0, (ridge, err)
    open_final_test(study, [ridge["attempt"]["attempt_id"]], request_id="open-again")
    assert refused(fit(study, "ridge_stronger", "public_check"))
    assert refused(fit(study, "linear", "public_check", request_id="linear-again"))


def test_the_opening_names_one_development_configuration(opened_walk):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["mean_baseline"]])
    assert refused(fit(study, "mean_baseline", "public_check"))


def test_the_development_reader_cannot_open_the_final_export(opened_walk, monkeypatch):
    study, _, final = opened_walk
    _authorize(monkeypatch, final)  # the final rows offered where development rows are read
    code, payload, err = fit(study, "linear")
    assert code != 0 and payload["error"]["code"] == "DATA_INTEGRITY"
    assert printed_values(payload) == [] and "final-7" not in json.dumps(payload) + err


def test_the_opened_fit_needs_the_pinned_final_export(opened_walk, monkeypatch):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["linear"]])
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE")
    code, payload, _ = fit(study, "linear", "public_check")
    assert code != 0 and payload["error"]["code"] == "DATA_MISSING"



def test_the_run_tool_cannot_start_a_temporal_public_check_run(tmp_path, monkeypatch):
    study = tmp_path / "bike"
    command("init", "--workload", "bike_day", "--study", study)
    monkeypatch.setenv("HYPOTRAIL_RUN_TOOL", "1")
    code, payload, _ = run_json(
        "run", "ml", "--study", study, "--config", "seasonal_7", "--partition", "public_check",
        "--request-id", "tool-public", "--read-sequence", str(sequence(study)),
    )
    assert (code, payload["error"]["code"]) == (2, "PUBLIC_CHECK_REFUSED")
    assert layout.attempt_ids(study) == []


def test_the_run_tool_starts_an_opened_tabular_fit(opened_walk, monkeypatch):
    study, _, _ = opened_walk
    attempts = develop(study)
    monkeypatch.setenv("HYPOTRAIL_RUN_TOOL", "1")
    assert refused(fit(study, "linear", "public_check"))
    open_final_test(study, [attempts["linear"]])
    code, payload, err = fit(study, "linear", "public_check")
    assert code == 0, (payload, err)


def test_a_study_without_a_journey_cannot_record_an_opening(tmp_path):
    study = tmp_path / "bike"
    command("init", "--workload", "bike_day", "--study", study)
    code, payload, _ = run_json(
        "decide", "--study", study, "--author", "human", "--question", QUESTION, "--option", OPTION,
        "--question-id", "journey:final_test", "--option-id", "continue", "--words", WORDS,
        "--artifact", "anything", "--request-id", "bike-open", "--read-sequence", str(sequence(study)),
    )
    assert code != 0 and payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert command("status", "--study", study)["decisions"] == []
