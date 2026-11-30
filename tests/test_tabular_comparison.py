import csv
import json
import math

import numpy as np
import pytest
from _study_helpers import run_json
from test_tabular_run import authorize_export, development_study, execute

from hypotrail.core import artifacts, canonical, exposure, lock, study as layout
from hypotrail.core.errors import IntegrityError


def command(*args):
    code, payload, err = run_json(*args)
    assert code == 0, (payload, err)
    return payload


def assess(study, configuration):
    sequence = command("status", "--study", study)["write_sequence"]
    code, run, err = execute(study, configuration, sequence=sequence)
    assert code == 0, (run, err)
    assessment = command(
        "assess", "--study", study, "--observations", run["observation_set_id"],
        "--scorer", "regression_mae_v1", "--references", "tabular_dev", "--read-sequence", sequence + 2,
    )["assessment"]
    return run["attempt"], assessment


def compare(study, control, candidate, sequence):
    return "compare", "--study", study, "--control", control["assessment_id"], "--candidate", candidate["assessment_id"], "--read-sequence", sequence


def observations(study, attempt):
    folder = study / layout.ATTEMPTS_DIR / attempt["attempt_id"]
    with (folder / "references.csv").open(newline="") as source:
        refs = list(csv.DictReader(source))
    with (folder / "predictions.csv").open(newline="") as source:
        preds = list(csv.DictReader(source))
    assert [row["row_id"] for row in refs] == [row["row_id"] for row in preds]
    return np.array([float(ref["y_true"]) - float(pred["y_pred"]) for ref, pred in zip(refs, preds, strict=True)])


def metric_intervals(control, candidate):
    seed, count = 20261017, 2000
    draws = np.random.default_rng(seed).integers(len(control), size=(count, len(control)))

    def errors(residual):
        return np.column_stack((np.abs(residual[draws]).mean(axis=1), np.sqrt((residual[draws] ** 2).mean(axis=1))))

    left, right = errors(control), errors(candidate)
    return np.percentile(left, [2.5, 97.5], axis=0), np.percentile(right, [2.5, 97.5], axis=0), np.percentile(right - left, [2.5, 97.5], axis=0)


def test_cli_compares_three_matched_tabular_assessments_and_reads_selection(development_study, monkeypatch):
    study, export = development_study
    # A nonlinear synthetic target makes the pinned finite resample sensitive to row order.
    with export.open(newline="") as source:
        rows = list(csv.DictReader(source))
    for row, target in zip(rows, [19, 4, 12, 3, 9, 1], strict=True):
        row["mpg"] = target
    with export.open("w", newline="") as target:
        writer = csv.DictWriter(target, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, export)
    configurations = ("mean_baseline", "linear", "ridge_stronger", "ridge_weaker")
    assessments = {config: assess(study, config) for config in configurations}
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")

    before = command("status", "--study", study)["write_sequence"]
    baseline, control = assessments["mean_baseline"]
    comparison_ids = []
    for i, name in enumerate(configurations[1:]):
        attempt, candidate = assessments[name]
        record = command(*compare(study, control, candidate, before + 2 * i))["comparison"]
        assert record["schema_version"] == "comparison/1"
        assert record["roles"] == {"control_assessment_id": control["assessment_id"], "candidate_assessment_id": candidate["assessment_id"]}
        assert record["coverage"]["paired"] == 6
        comparison_ids.append(record["comparison_id"])
        tabular = record["tabular"]
        assert (tabular["method"], tabular["seed"], tabular["replicates"], tabular["level"]) == (
            "paired percentile bootstrap over validation rows", 20261017, 2000, 0.95,
        )
        assert record["delta"]["unit"] == "mpg"
        left, right = observations(study, baseline), observations(study, attempt)
        left_ci, right_ci, paired_ci = metric_intervals(left, right)
        for j, metric in enumerate(("mae", "rmse")):
            for role, interval in (("control", left_ci), ("candidate", right_ci)):
                assert [tabular["models"][role]["intervals"][metric][bound] for bound in ("low", "high")] == pytest.approx(interval[:, j])
            difference = tabular["differences"][metric]
            assert [difference["low"], difference["high"]] == pytest.approx(paired_ci[:, j])
        assert tabular["models"]["candidate"]["mean_residual"] == pytest.approx(right.mean())
        assert tabular["relative_reductions"]["mae"]["point"] == pytest.approx((np.abs(left).mean() - np.abs(right).mean()) / np.abs(left).mean())
        assert "synthetic-final" not in json.dumps(record)

    after = command("status", "--study", study, "--since", before)
    assert after["write_sequence"] == before + 6
    assert [entry["command"] for entry in after["writes_since"]] == ["compare"] * 6
    assert after["exposures"]["recorded_in_this_study"] == 0
    figures = command("figures", "--study", study)
    assert {entry["comparison_id"] for entry in figures["comparisons"]} == set(comparison_ids)

    from hypotrail.ml.tabular import comparison as tabular_comparison

    derived = tabular_comparison.selection(study, comparison_ids)
    assert set(derived["configurations"]) == set(configurations[1:])
    assert set(derived["differences"]) == set(configurations[2:])
    assert derived["one_se"]["pick"] in configurations[1:]
    best = derived["one_se"]["best"]
    rows = derived["configurations"][best]
    assert derived["one_se"]["bound"] == pytest.approx(
        np.abs(observations(study, assessments[best][0])).mean()
        + np.std([row["mae"] for row in rows], ddof=1) / math.sqrt(2)
    )
    spec = layout.read_spec(study)
    control_side = tabular_comparison._side(study, spec, control["assessment_id"])
    candidate_sides = {
        name: tabular_comparison._side(study, spec, assessments[name][1]["assessment_id"])
        for name in configurations[1:]
    }
    allowed = {control_side["population"]["path"], layout.tabular_workload_ref(spec)["path"]}
    for side in (control_side, *candidate_sides.values()):
        observation = side["observation"]
        allowed.update(reference["path"] for reference in (
            side["assessment"]["per_item_ref"], side["references"], observation["normalized_ref"], *observation["raw_refs"],
        ))

    original_read = artifacts.read_verified
    original_marks = exposure.marks

    def read_scoped(folder, reference):
        assert reference["path"] in allowed
        return original_read(folder, reference)

    def read_exposure(folder, relative):
        return layout.read_record(folder, relative)

    def check_marks(folder, manifests=(), assessments=(), *, read_record=None):
        assert read_record is read_exposure
        return original_marks(folder, manifests, assessments, read_record=read_record)

    def unexpected_inventory(*_args, **_kwargs):
        pytest.fail("Selection reopened a generic evidence inventory after the sides were bound")

    metadata = {}
    for name, (manifest, assessment) in assessments.items():
        observation_ref, = layout.observation_set_refs(manifest)
        observation = canonical.loads(artifacts.read_verified(study, observation_ref))
        metadata[name] = (assessment, observation, manifest)

    with lock.writer_lock(study):
        expected_record, expected_population, expected_pairs = tabular_comparison.prepare_comparison(
            study, spec, control["assessment_id"], assessments["linear"][1]["assessment_id"],
        )
    with monkeypatch.context() as guard:
        guard.setattr(artifacts, "read_verified", unexpected_inventory)
        guard.setattr(exposure, "marks", check_marks)
        for lookup in ("comparison_records", "assessment_records", "find_assessment", "find_observation_set"):
            guard.setattr(layout, lookup, unexpected_inventory)
        checked = {
            name: tabular_comparison.check_side(study, spec, values[0]["assessment_id"], *values)
            for name, values in metadata.items()
        }
        assert checked.pop("mean_baseline") == control_side and checked == candidate_sides
        with pytest.raises(IntegrityError):
            tabular_comparison.check_side(study, spec, control["assessment_id"], *metadata["linear"])
        assessment, observation, manifest = metadata["linear"]
        shifted = {**assessment, "observation_set_id": metadata["mean_baseline"][1]["observation_set_id"]}
        with pytest.raises(IntegrityError):
            tabular_comparison.check_side(study, spec, assessment["assessment_id"], shifted, observation, manifest)
        assert tabular_comparison.selection_from_sides(
            study, control_side, candidate_sides, metric="mae", read_verified=read_scoped,
        ) == derived
        with lock.writer_lock(study):
            record, population, pairs = tabular_comparison.prepare_comparison_from_sides(
                study, spec, control_side, candidate_sides["linear"], read_verified=read_scoped, read_record=read_exposure,
            )
        assert {**record, "comparison_id": expected_record["comparison_id"]} == expected_record
        assert population == expected_population and pairs == expected_pairs
    assert command("status", "--study", study)["write_sequence"] == after["write_sequence"]


@pytest.mark.parametrize(("alteration", "refusal"), [
    ("partition", "PUBLIC_CHECK_REFUSED"), ("dataset", "DATA_INTEGRITY"),
])
def test_tabular_compare_refuses_stale_and_conflicting_metadata_before_point_reads(development_study, monkeypatch, alteration, refusal):
    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    attempt, candidate = assess(study, "linear")
    current = command("status", "--study", study)["write_sequence"]
    manifest_path = study / layout.attempt_manifest_path(attempt["attempt_id"])
    manifest = json.loads(manifest_path.read_bytes())
    if alteration == "partition":
        manifest["effective_config"]["partition"] = "public_check"
    else:
        manifest["effective_config"]["input_digests"]["dataset"] = "f" * 64
    manifest_path.write_bytes(canonical.dumps(manifest))
    read_verified = artifacts.read_verified

    def only_metadata(study, ref):
        assert ref["role"] not in ("references", "observations", "predictions", "per_item")
        return read_verified(study, ref)

    monkeypatch.setattr(artifacts, "read_verified", only_metadata)
    code, stale, _ = run_json(*compare(study, control, candidate, current - 1))
    assert code and stale["error"]["code"] == "STUDY_CHANGED"
    code, refused, _ = run_json(*compare(study, control, candidate, current))
    assert code and refused["error"]["code"] == refusal
    assert command("status", "--study", study)["write_sequence"] == current
    assert not layout.comparison_records(study)


@pytest.mark.parametrize(("alteration", "refusal"), [
    ("missing", "ARTIFACT_MISSING"),
    ("wrong_digest", "ARTIFACT_INTEGRITY"),
    ("wrong_path", "DATA_INTEGRITY"),
    ("alias", "DATA_INTEGRITY"),
    ("unscored_and_missing", "DATA_INTEGRITY"),
    ("wrong_size", "DATA_INTEGRITY"),
    ("wrong_membership", "DATA_INTEGRITY"),
    ("wrong_status", "DATA_INTEGRITY"),
    ("wrong_error", "DATA_INTEGRITY"),
])
def test_tabular_comparison_and_selection_require_verified_assessment_items(development_study, monkeypatch, alteration, refusal):
    from hypotrail.ml.tabular.comparison import selection

    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    _, candidate = assess(study, "linear")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    sequence = command("status", "--study", study)["write_sequence"]
    comparison_id = command(*compare(study, control, candidate, sequence))["comparison"]["comparison_id"]
    current = sequence + 2
    assessment_path = study / layout.ASSESSMENTS_DIR / candidate["assessment_id"] / "assessment.json"
    per_item = study / candidate["per_item_ref"]["path"]
    if alteration == "wrong_path":
        candidate["per_item_ref"] = control["per_item_ref"]
    elif alteration == "alias":
        other_path = study / "synthetic-unrelated.csv"
        per_item.rename(other_path)
        per_item.symlink_to(other_path)
    elif alteration in ("missing", "unscored_and_missing"):
        per_item.unlink()
        if alteration == "unscored_and_missing":
            candidate["counts"].update(scored=0, unscored=6)
    elif alteration == "wrong_size":
        candidate["counts"].update(expected=5, attempted=5, produced=5, scored=5)
        for metric in candidate["metrics"]:
            metric["denominator"] = 5
    else:
        data = per_item.read_bytes()
        replace = {
            "wrong_digest": (b"dev-1", b"dev-9"),
            "wrong_membership": (b"dev-1", b"synthetic-final"),
            "wrong_status": (b",scored,", b",unscored,"),
            "wrong_error": (b",0.0,\n", b",42.0,\n"),
        }[alteration]
        assert replace[0] in data
        changed = data.replace(*replace, 1)
        per_item.write_bytes(changed)
        if alteration != "wrong_digest":
            candidate["per_item_ref"].update(sha256=canonical.sha256_hex(changed), size_bytes=len(changed))
    assessment_path.write_bytes(canonical.dumps(candidate))

    if alteration in ("wrong_path", "alias", "unscored_and_missing", "wrong_size"):
        read_verified = artifacts.read_verified

        def only_metadata(study, ref):
            assert ref["role"] not in ("references", "observations", "predictions", "per_item")
            return read_verified(study, ref)

        monkeypatch.setattr(artifacts, "read_verified", only_metadata)
    code, refused, err = run_json(*compare(study, control, candidate, current))
    with pytest.raises(IntegrityError) as selection_error:
        selection(study, [comparison_id])
    assert code and refused["error"]["code"] == selection_error.value.code == refusal
    assert "synthetic-final" not in json.dumps(refused) + err
    assert command("status", "--study", study)["write_sequence"] == current
    assert [record["comparison_id"] for record in layout.comparison_records(study)] == [comparison_id]


@pytest.mark.parametrize("configuration", [None, "", 17], ids=("missing", "empty", "nonstring"))
def test_tabular_compare_refuses_invalid_configuration_before_points_or_write(development_study, monkeypatch, configuration):
    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    attempt, candidate = assess(study, "linear")
    current = command("status", "--study", study)["write_sequence"]
    manifest_path = study / layout.attempt_manifest_path(attempt["attempt_id"])
    manifest = json.loads(manifest_path.read_bytes())
    observation_ref, = layout.observation_set_refs(manifest)
    observation_path = study / observation_ref["path"]
    observation = json.loads(observation_path.read_bytes())
    declared = manifest["effective_config"]["configuration"]
    if configuration is None:
        declared.pop("id")
        observation["provenance"].pop("configuration")
    else:
        declared["id"] = observation["provenance"]["configuration"] = configuration
    observed = canonical.dumps(observation)
    observation_path.write_bytes(observed)
    observation_ref.update(sha256=canonical.sha256_hex(observed), size_bytes=len(observed))
    manifest["effective_config_digest"] = canonical.digest(manifest["effective_config"])
    manifest_path.write_bytes(canonical.dumps(manifest))

    points = []
    read_verified = artifacts.read_verified

    def observe_point_reads(study, ref):
        if ref["role"] in ("references", "observations", "predictions", "per_item"):
            points.append(ref["role"])
        return read_verified(study, ref)

    monkeypatch.setattr(artifacts, "read_verified", observe_point_reads)
    code, refused, _ = run_json(*compare(study, control, candidate, current))
    assert command("status", "--study", study)["write_sequence"] == current
    assert not list((study / layout.COMPARISONS_DIR).glob("*"))
    assert not points
    assert code and refused["error"]["code"] == "DATA_INTEGRITY"


@pytest.mark.parametrize("change", ("configuration", "status", "workload"))
def test_compare_and_selection_require_a_current_completed_attempt(development_study, monkeypatch, change):
    from hypotrail.ml.tabular.comparison import selection

    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    attempt, candidate = assess(study, "linear")
    sequence = command("status", "--study", study)["write_sequence"]
    comparison_id = command(*compare(study, control, candidate, sequence))["comparison"]["comparison_id"]
    assert selection(study, [comparison_id])["one_se"]["pick"] == "linear"
    manifest_path = study / layout.attempt_manifest_path(attempt["attempt_id"])
    manifest = json.loads(manifest_path.read_bytes())
    if change == "configuration":
        manifest["effective_config"]["configuration"]["declared"]["kind"] = "hgb"
    elif change == "status":
        manifest["technical_status"] = "failed"
    else:
        workload = layout.tabular_workload_ref(layout.read_spec(study))
        manifest["input_refs"].remove(workload)
    manifest_path.write_bytes(canonical.dumps(manifest))

    reads = []
    read_verified = artifacts.read_verified

    def log_points(study, ref):
        if ref["role"] in ("references", "observations", "predictions", "per_item"):
            reads.append(ref["role"])
        return read_verified(study, ref)

    monkeypatch.setattr(artifacts, "read_verified", log_points)
    code, refusal, _ = run_json(*compare(study, control, candidate, sequence + 2))
    with pytest.raises(IntegrityError) as selection_error:
        selection(study, [comparison_id])
    assert code and refusal["error"]["code"] == selection_error.value.code == "DATA_INTEGRITY"
    assert not reads
    assert command("status", "--study", study)["write_sequence"] == sequence + 2
    assert [record["comparison_id"] for record in layout.comparison_records(study)] == [comparison_id]


def test_tabular_compare_validates_the_entire_record_before_starting_the_write(development_study, monkeypatch):
    from hypotrail.ml.tabular import comparison

    study, _ = development_study
    _, control = assess(study, "mean_baseline")
    _, candidate = assess(study, "linear")
    current = command("status", "--study", study)["write_sequence"]
    prepare = comparison.prepare_comparison

    def malformed(*args):
        record, population, pairs = prepare(*args)
        del record["coverage"]
        return record, population, pairs

    monkeypatch.setattr(comparison, "prepare_comparison", malformed)
    code, refused, _ = run_json(*compare(study, control, candidate, current))
    assert code and refused["error"]["code"] == "CONTRACT_VIOLATION"
    assert command("status", "--study", study)["write_sequence"] == current
    assert not list((study / layout.COMPARISONS_DIR).glob("*"))
