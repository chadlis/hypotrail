"""Freeze the declared Workload and its private membership assignment at init."""

from collections import Counter
from collections.abc import Mapping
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
_FEATURE_AVAILABILITY_PATH = "artifacts/feature-availability.json"
_FEATURE_AVAILABILITY_PREFIX = "feature-availability"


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


def _availability_integrity() -> IntegrityError:
    return IntegrityError(
        "ARTIFACT_INTEGRITY", "The feature availability artifact does not match the frozen Workload.",
        stage="artifact",
    )


def _verify_availability_file(study: Path, expected: bytes, *, allow_missing: bool = False) -> None:
    path = study / _FEATURE_AVAILABILITY_PATH
    if path.parent.is_symlink() or path.is_symlink():
        raise _availability_integrity()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(expected)
                or source.read(len(expected) + 1) != expected
            ):
                raise _availability_integrity()
    except FileNotFoundError:
        if not allow_missing:
            raise _availability_integrity() from None
    except OSError:
        raise _availability_integrity() from None


def feature_availability_source(study: Path, spec: Mapping, snapshot: dict) -> str | None:
    """Verify the fixed metadata artifact against the frozen Workload before citing it."""
    entries = [entry for entry in spec["artifacts"] if entry["ref"]["role"] == FEATURE_AVAILABILITY_ROLE]
    if not entries:
        return None
    payload = canonical.dumps(snapshot)
    ref = artifacts.ref_of_bytes(
        _FEATURE_AVAILABILITY_PATH, payload, media_type="application/json", role=FEATURE_AVAILABILITY_ROLE,
    )
    identifier = layout.short_id(_FEATURE_AVAILABILITY_PREFIX, ref["sha256"])
    if entries != [{"artifact_id": identifier, "ref": ref, "version": 1}]:
        raise _availability_integrity()
    _verify_availability_file(study, payload)
    return identifier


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


def init_study(
    workload: str, study: Path, examples: Path, memberships_file: Path | None, *, automation: str | None = None, axes: dict | None = None,
    through_final_test: bool = False,
) -> dict:
    """Check the declaration and private input before creating revision one; `axes` is the decision authority and the guidance depth chosen.
    `through_final_test` marks an automation that `journey automatic` may take past the final test (`init --decision-authority automatic`)."""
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
    feature_availability = canonical.dumps(feature_availability_snapshot(declared))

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
        _verify_availability_file(study, feature_availability, allow_missing=True)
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
                study, _FEATURE_AVAILABILITY_PREFIX, None, _FEATURE_AVAILABILITY_PATH, feature_availability,
                media_type="application/json", role=FEATURE_AVAILABILITY_ROLE,
            ),
        ]
        if automation is not None:
            from ...core.journey import AUTOMATION_ROLE

            spec["artifacts"].append(revisions.artifact_entry(
                study, "automation", None, "artifacts/journey-automation.json", canonical.dumps({"mode": automation, **({"final_test": "automatic"} if through_final_test else {})}),
                media_type="application/json", role=AUTOMATION_ROLE,
            ))
        if axes is not None:
            from ...core.decisions import AXES_ROLE

            spec["artifacts"].append(revisions.artifact_entry(
                study, "axes", None, "artifacts/journey-axes.json", canonical.dumps(axes),
                media_type="application/json", role=AXES_ROLE,
            ))
        spec["revision"] = canonical.digest({key: value for key, value in spec.items() if key not in ("revision", "study_id")})
        contracts.validate(spec)
        artifacts.publish_record(study, layout.STUDY_FILE, spec, role="study_spec")
        write.wrote(study_write.REVISION, spec["revision"])
    return spec
