import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
from _study_helpers import EXAMPLES, run_cli, run_json

from hypotrail.core import artifacts, canonical, contracts
from hypotrail.core.errors import EXIT_INTEGRITY_REFUSED, EXIT_INVALID_INPUT, EXIT_LOCK_OR_CONFLICT


MEMBERSHIPS = b"row_id,partition,fold\nsynthetic-dev-a,dev,1\nsynthetic-dev-b,dev,2\nsynthetic-private-key,public_check,\n"


@pytest.fixture
def inputs(tmp_path):
    return tabular_inputs(tmp_path)


def tabular_inputs(tmp_path, *, ordered_split=True):
    examples = tmp_path / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    if not ordered_split:
        declaration.pop("split_order_column", None)
    declaration["memberships"] = {
        "sha256": hashlib.sha256(MEMBERSHIPS).hexdigest(),
        "dev": 2,
        "public_check": 1,
        "folds": 2,
    }
    workload = directory / "workload.json"
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    membership = tmp_path / "private-assignment.csv"
    membership.write_bytes(MEMBERSHIPS)
    return examples, workload, membership


def init_arguments(inputs, study):
    examples, _, _ = inputs
    return ("init", "--workload", "auto_mpg", "--examples-dir", examples, "--study", study)


def initialize(inputs, study):
    code, payload, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2])
    assert code == 0, (payload, err)
    return payload


def members_ref(spec):
    return next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")


def test_init_freezes_the_workload_and_assignment_and_status_has_only_the_initial_write(tmp_path, inputs):
    study = tmp_path / "study"
    payload = initialize(inputs, study)
    spec = payload["study"]
    contracts.validate(spec)
    assert payload["ok"] and "references_id" not in payload
    assert spec["workload"] == "auto_mpg" and spec["domain"] == "regression"
    assert spec["dataset_refs"] == []
    assert (study / "study.json").read_bytes() == canonical.dumps(spec)
    assert study.stat().st_mode & 0o777 == 0o700
    refs = {entry["ref"]["role"]: entry["ref"] for entry in spec["artifacts"]}
    assert set(refs) == {"memberships", "tabular_workload", "tabular_sampling", "tabular_feature_availability"}
    assert canonical.loads(artifacts.read_verified(study, refs["tabular_feature_availability"])) == {
        "available": 5, "unavailable": 0, "uncertain": 1, "doubtful_columns": ["acceleration"],
    }
    assert canonical.loads(artifacts.read_verified(study, refs["tabular_sampling"]))["created_at"].endswith("+00:00")
    declared = json.loads(inputs[1].read_bytes())
    inputs[1].unlink()
    inputs[2].unlink()
    assert artifacts.read_verified(study, refs["memberships"]) == MEMBERSHIPS
    assert canonical.loads(artifacts.read_verified(study, refs["tabular_workload"])) == declared
    assert spec["protocol_digest"] == canonical.digest(declared)

    code, status, err = run_json("status", "--study", study, "--since", "0")
    assert code == 0, (status, err)
    assert status["study"]["revision"] == spec["revision"]
    assert status["study"]["revision_number"] == 1
    assert status["attempts"] == [] and status["freeze_records"] == []
    assert status["exposures"]["recorded_in_this_study"] == 0
    assert status["write_sequence"] == 2
    begin, end = status["writes_since"]
    assert (begin["phase"], end["phase"], end["outcome"]) == ("begin", "end", "completed")
    assert begin["command"] == end["command"] == "init"
    assert end["written"] == [{"kind": "revision", "id": spec["revision"]}]
    assert "synthetic-private-key" not in json.dumps(status)


def test_the_journey_panel_reads_a_synthetic_study_through_the_real_cli(tmp_path, inputs):
    from test_run_tool_end_to_end import the_tool

    study = tmp_path / "study"
    initialize(inputs, study)

    reply = the_tool(tmp_path, {}, panel_read=True)

    assert reply == {
        "text": "journey/1",
        "calls": [["status", f"--study={study}", "--since=0", "--json"], ["journey", f"--study={study}", "--part=all", "--opening-history", "--json"]],
    }


def test_a_bike_study_uses_the_same_legacy_document_through_the_real_bridge(tmp_path, monkeypatch):
    from test_journey_advance import synthetic_workload
    from test_run_tool_end_to_end import the_tool

    from hypotrail import cli

    # The child processes resolve their default Workloads beside this isolated
    # package. Give them a Bike declaration with only invented train and dev rows.
    source = tmp_path / "src"
    shutil.copytree(Path(cli.__file__).parent, source / "hypotrail", ignore=shutil.ignore_patterns("__pycache__", "examples"))
    monkeypatch.setenv("PYTHONPATH", str(source))
    examples = tmp_path / "examples"
    synthetic_workload(examples)
    (examples / "synthetic").rename(examples / "bike_day")

    study = tmp_path / "bike"
    code, initialized, err = run_json("init", "--workload", "bike_day", "--examples-dir", examples, "--study", study)
    assert code == 0 and initialized["study"]["workload"] == "bike_day", (initialized, err)

    reply = the_tool(tmp_path, {}, panel_read="legacy_fallback")

    legacy_reads = [
        ["status", f"--study={study}", "--since=0", "--json"],
        *[[command, f"--study={study}", "--json"] for command in ("figures", "profile", "lesson")],
    ]
    assert reply == {
        "text": "LEGACY_DOCUMENT_MATCH",
        "calls": [legacy_reads[0], ["journey", f"--study={study}", "--part=all", "--opening-history", "--json"], *legacy_reads[1:], *legacy_reads],
    }


def test_init_refuses_a_feature_count_alias_before_writing(tmp_path, inputs):
    study = tmp_path / "study"
    study.mkdir(mode=0o700)
    artifact_dir = study / "artifacts"
    artifact_dir.mkdir()
    unrelated = artifact_dir / "unrelated.json"
    snapshot = {"available": 5, "unavailable": 0, "uncertain": 1, "doubtful_columns": ["acceleration"]}
    unrelated.write_bytes(canonical.dumps(snapshot))
    (artifact_dir / "feature-availability.json").symlink_to(unrelated)

    code, response, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2])
    assert code == EXIT_INTEGRITY_REFUSED and response["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert err.startswith("ARTIFACT_INTEGRITY")
    assert not (study / "study.json").exists()
    assert set(artifact_dir.iterdir()) == {unrelated, artifact_dir / "feature-availability.json"}


def test_missing_or_altered_assignment_is_refused_before_study_creation(tmp_path, inputs):
    study = tmp_path / "study"
    code, payload, err = run_json(*init_arguments(inputs, study))
    assert code == EXIT_INVALID_INPUT and payload["error"]["code"] == "INVALID_ARGUMENTS"
    assert not study.exists()
    inputs[2].write_bytes(MEMBERSHIPS + b"wrong,dev,1\n")
    code, stdout, stderr = run_cli(*init_arguments(inputs, study), "--memberships-file", inputs[2], "--json")
    assert code != 0 and not json.loads(stdout)["ok"]
    assert str(inputs[2]) not in stdout + stderr and "synthetic-private-key" not in stdout + stderr
    assert not study.exists()


def test_assignment_and_study_must_stay_outside_git(tmp_path, inputs):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    in_checkout = checkout / "membership.csv"
    in_checkout.write_bytes(MEMBERSHIPS)
    for study, source in ((checkout / "study", inputs[2]), (tmp_path / "study", in_checkout)):
        code, payload, _ = run_json(*init_arguments(inputs, study), "--memberships-file", source)
        assert code == EXIT_INVALID_INPUT and payload["error"]["code"] == "INVALID_ARGUMENTS"
        assert "outside Git" in payload["error"]["message"]
        assert not study.exists()


def test_tabular_study_uses_existing_reads_without_opening_or_linking_private_memberships(tmp_path, inputs):
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    private_ref = members_ref(spec)
    (study / private_ref["path"]).unlink()
    for command in ("profile", "lesson"):
        code, payload, _ = run_json(command, "--study", study)
        assert code == EXIT_INVALID_INPUT and payload["error"]["code"] == "UNSUPPORTED_CAPABILITY"
    code, payload, _ = run_json("lesson", "--track", "tabular_regression")
    assert code == EXIT_INVALID_INPUT and payload["error"]["code"] == "INVALID_ARGUMENTS"

    code, figures, err = run_json("figures", "--study", study)
    assert code == 0, (figures, err)
    assert figures["comparisons"] == [] and figures["write_sequence"] == 2
    output = tmp_path / "study.html"
    code, report, err = run_json("report", "--study", study, "--out", output)
    assert code == 0 and report["report"]["exposure"]["recorded"] is False, (report, err)
    html = output.read_text(encoding="utf-8")
    assert private_ref["path"] not in html and "synthetic-private-key" not in html
    table, = re.findall(r'<table id="partitions".*?</table>', html, re.S)
    assert "First date" not in table and "Last date" not in table
    assert re.search(r">dev</td>.*?>2</td>", table, re.S)
    assert re.search(r">public_check</td>.*?>1</td>", table, re.S)


def test_tabular_attempt_refuses_an_unknown_configuration_before_opening_artifacts(tmp_path, inputs):
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    (study / members_ref(spec)["path"]).unlink()
    code, payload, _ = run_json(
        "run", "ml", "--study", study, "--config", "unused", "--partition", "dev", "--request-id", "synthetic"
    )
    assert code == EXIT_INVALID_INPUT and payload["error"]["code"] == "CONFIGURATION_NOT_DECLARED"
    code, status, _ = run_json("status", "--study", study)
    assert code == 0 and status["write_sequence"] == 2 and status["attempts"] == []


def test_figures_serves_a_synthetic_comparison_on_the_tabular_study(tmp_path, inputs):
    study = tmp_path / "study"
    initialize(inputs, study)
    folder = "comparisons/synthetic-comparison"
    population = artifacts.publish_record(study, f"{folder}/population.json", {"partition": "dev"}, role="population")
    paired = artifacts.publish_bytes(
        study, f"{folder}/paired_deltas.csv",
        b"row_id,control_abs_error,candidate_abs_error,delta_abs_error\nsynthetic-dev-a,3,2,-1\n",
        media_type="text/csv", role="paired_deltas",
    )
    record = {
        "kind": "comparison",
        "schema_version": "comparison/1",
        "comparison_id": "synthetic-comparison",
        "left_assessment_id": "synthetic-control",
        "right_assessment_id": "synthetic-candidate",
        "comparability": {"status": "compatible", "checks": []},
        "population_ref": population,
        "paired_deltas_ref": paired,
        "coverage": {},
        "limitations": [],
        "delta": {"metric": "mae", "value": -1, "unit": "mpg", "definition": "candidate minus control"},
    }
    contracts.validate(record)
    artifacts.publish_record(study, f"{folder}/comparison.json", record, role="comparison")

    code, read, err = run_json("figures", "--study", study)
    assert code == 0, (read, err)
    result, = read["comparisons"]
    assert result["comparison_id"] == record["comparison_id"] and result["unavailable"] is None
    assert result["paired_deltas"] == [
        {"row_id": "synthetic-dev-a", "control_abs_error": 3.0, "candidate_abs_error": 2.0, "delta_abs_error": -1.0},
    ]


@pytest.mark.parametrize(("command", "arguments", "lookup", "refusal", "exit_code"), [
    ("assess", ("--observations", "unused", "--scorer", "regression_mae_v1", "--references", "unused"), "find_observation_set", "REFERENCES_NOT_FOUND", EXIT_INVALID_INPUT),
    ("compare", ("--control", "unused", "--candidate", "unused", "--read-sequence", "1"), "find_assessment", "STUDY_CHANGED", EXIT_LOCK_OR_CONFLICT),
])
def test_writers_refuse_invalid_references_or_stale_sequence_before_looking_up_artifacts(tmp_path, inputs, monkeypatch, command, arguments, lookup, refusal, exit_code):
    from hypotrail.core import study as layout

    study = tmp_path / "study"
    initialize(inputs, study)

    def forbidden(*args):
        pytest.fail("The refused writer looked for a record")

    monkeypatch.setattr(layout, lookup, forbidden)
    code, payload, _ = run_json(command, "--study", study, *arguments)
    assert code == exit_code and payload["error"]["code"] == refusal
    code, status, _ = run_json("status", "--study", study)
    assert code == 0 and status["write_sequence"] == 2
    assert status["attempts"] == status["assessments"] == status["comparisons"] == []
