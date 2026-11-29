"""Freeze the declared Workload and its private membership assignment at init."""

from collections import Counter
import os
from pathlib import Path
import stat
import uuid

from jsonschema import Draft202012Validator

from hypotrail.core import artifacts, attempts, canonical, contracts, revisions, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.tabular.memberships import validate_memberships


SAMPLING_ROLE = "tabular_sampling"
FEATURE_AVAILABILITY_ROLE = "tabular_feature_availability"


def feature_availability_snapshot(declared: dict) -> dict:
    """Summarize declared feature timings without reading any Observations."""
    timings = {
        name: column["availability"]["value"] for name, column in declared["columns"].items()
        if column["role"] == "feature" and name != declared["target_column"]
    }
    counts = Counter(timings.values())
    return {
        "available": counts["available_at_prediction"],
        "unavailable": counts["not_available"],
        "uncertain": counts["unknown"] + counts["uncertain"],
        "doubtful_columns": sorted(name for name, value in timings.items() if value in ("unknown", "uncertain")),
    }


def _outside_git(path: Path) -> Path:
    resolved = path.resolve()
    if any((parent / ".git").exists() for parent in (resolved, *resolved.parents)):
        raise study_write.invalid_arguments("Keep the tabular Study and its memberships file outside Git.", study_write.INIT)
    return resolved


def _private_directory(study: Path) -> None:
    if not study.is_dir() or study.stat().st_mode & 0o077:
        raise study_write.invalid_arguments("The tabular Study must be a directory accessible only to its owner.", study_write.INIT)


def split_order_column(declared: dict) -> str | None:
    """Return the explicit numeric time column for a Workload's ordered split."""
    name = declared.get("split_order_column")
    if name is not None:
        column = declared["columns"].get(name, {})
        if name == declared["target_column"] or column.get("role") != "time" or column.get("type") not in ("numeric", "integer"):
            raise InvalidInputError(
                "WORKLOAD_DECLARATION_INVALID", "The ordered split must name a numeric time column.", stage="config",
            )
    return name


def _declaration(path: Path) -> dict:
    try:
        declared = canonical.loads((path / "workload.json").read_bytes())
    except OSError:
        raise IntegrityError("DATA_MISSING", "The tabular Workload declaration is unreadable.", stage="integrity") from None
    schema = canonical.loads(Path(__file__).with_name("workload.schema.json").read_bytes())
    if not Draft202012Validator(schema).is_valid(declared):
        raise InvalidInputError("WORKLOAD_DECLARATION_INVALID", "The tabular Workload declaration is invalid.", stage="config")
    split_order_column(declared)
    return declared


def _read_memberships(path: Path, pin: dict) -> bytes:
    try:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise OSError
            raw = source.read()
    except OSError:
        raise IntegrityError("DATA_MISSING", "The private memberships file is unreadable.", stage="integrity") from None
    try:
        validate_memberships(raw, pin)
    except ValueError as error:
        raise IntegrityError("DATA_INTEGRITY", str(error), stage="integrity") from None
    return raw


def init_study(workload: str, study: Path, examples: Path, memberships_file: Path | None) -> dict:
    """Check the declaration and private input before creating revision one."""
    if memberships_file is None:
        raise study_write.invalid_arguments("Give --memberships-file for the tabular Workload.", study_write.INIT)
    study = _outside_git(study)
    membership_path = _outside_git(memberships_file)
    if study.exists():
        _private_directory(study)
        if (study / layout.STUDY_FILE).exists():
            with study_write.locked(study, study_write.INIT):
                layout.refuse_existing(study)
    declared = _declaration(examples / workload)
    memberships = _read_memberships(membership_path, declared["memberships"])
    sampling = {"created_at": attempts.now(), "columns": list(declared["columns"])}

    brief = declared["brief"]
    target = brief["target_error"]
    spec = {
        "kind": "study",
        "schema_version": "study/1",
        "study_id": str(uuid.uuid4()),
        "revision": "0" * 64,
        "revision_number": 1,
        "question": brief["decision"],
        "objective": brief["objective"].replace("{target_error}", f"{target['value']:g} {target['unit']}"),
        "domain": declared["domain"],
        "protocol_id": f"{workload}-v1",
        "protocol_digest": canonical.digest(declared),
        "dataset_refs": [],
        "primary_metric": {"id": target["measure"], "direction": "lower_is_better", "unit": declared["target_unit"]},
        "limitations": list(brief["out_of_scope_and_risks"].values()),
        "workload": workload,
        "artifacts": [],
    }

    study.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private_directory(study)
    with study_write.locked(study, study_write.INIT) as write:
        if (study / layout.STUDY_FILE).exists():
            layout.refuse_existing(study)
        write.begin()
        workload_role = layout.TABULAR_WORKLOAD_ROLE
        spec["artifacts"] = [
            revisions.artifact_entry(
                study, "workload", None, "artifacts/workload.json", canonical.dumps(declared),
                media_type="application/json", role=workload_role,
            ),
            revisions.artifact_entry(
                study, "memberships", None, "artifacts/memberships.csv", memberships,
                media_type="text/csv", role="memberships",
            ),
            revisions.artifact_entry(
                study, "sampling", None, "artifacts/sampling.json", canonical.dumps(sampling),
                media_type="application/json", role=SAMPLING_ROLE,
            ),
            revisions.artifact_entry(
                study, "feature-availability", None, "artifacts/feature-availability.json",
                canonical.dumps(feature_availability_snapshot(declared)),
                media_type="application/json", role=FEATURE_AVAILABILITY_ROLE,
            ),
        ]
        spec["revision"] = canonical.digest({key: value for key, value in spec.items() if key not in ("revision", "study_id")})
        contracts.validate(spec)
        artifacts.publish_record(study, layout.STUDY_FILE, spec, role="study_spec")
        write.wrote(study_write.REVISION, spec["revision"])
    return spec
