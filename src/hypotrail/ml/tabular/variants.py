"""Select declared variants and account for variants recorded by a Study."""

from collections.abc import Iterable, Mapping

from hypotrail.core import revisions, study_write
from hypotrail.core.errors import InvalidInputError
from hypotrail.ml.study import MODE


MAX_VARIANTS = 3
RIDGE_VARIANTS = frozenset({"ridge_nested_cv", "ridge_stronger", "ridge_weaker"})
MODEL_FAMILIES = frozenset({"ebm", "hgb"})


def _drop_group(configuration_id: str) -> str | None:
    kind, _, group = configuration_id.partition(":")
    return group if kind == "drop_group" and group else None


def declared_variant(declaration: Mapping, configuration_id: str) -> dict | None:
    """The numerical variant specification admitted by the Workload."""
    if configuration_id not in declaration["variant_kinds"]:
        return None
    if configuration_id in RIDGE_VARIANTS or configuration_id in MODEL_FAMILIES:
        return {"kind": configuration_id}
    group = _drop_group(configuration_id)
    return {"kind": "drop_group", "group": group} if group is not None else None


def _is_variant(configuration_id: object) -> bool:
    return isinstance(configuration_id, str) and (
        configuration_id in RIDGE_VARIANTS or configuration_id in MODEL_FAMILIES or _drop_group(configuration_id) is not None
    )


def used_variants(spec: dict, manifests: Iterable[Mapping]) -> frozenset[str]:
    """Distinct variant Configurations whose native Attempts started in this revision.

    The writer records the exact Study revision as `effective_config.study_revision`.
    Count a recorded Attempt regardless of its technical outcome.
    """
    revision = revisions.identity(spec)
    used = set()
    for manifest in manifests:
        if manifest["operation"] != "execute" or manifest["mode"] != MODE:
            continue
        effective = manifest["effective_config"]
        if effective.get("command") != study_write.RUN_ML or effective.get("study_revision") != revision:
            continue
        configuration = effective.get("configuration")
        configuration_id = configuration.get("id") if isinstance(configuration, Mapping) else None
        if _is_variant(configuration_id):
            used.add(configuration_id)
    return frozenset(used)


def require_variant_slot(spec: dict, manifests: Iterable[Mapping], configuration_id: str) -> None:
    """Admit a fresh request under the writer lock, after checking for exact replay.

    Repeating a counted Configuration keeps the same place. A retry link supplies
    provenance and does not give a distinct Configuration another place.
    """
    if not _is_variant(configuration_id):
        return
    used = used_variants(spec, manifests)
    if configuration_id not in used and len(used) >= MAX_VARIANTS:
        raise InvalidInputError(
            "VARIANT_BUDGET_EXHAUSTED",
            "The Study has reached the variant budget for this revision.",
            stage="request",
            details={"limit": MAX_VARIANTS, "used": len(used), "configuration": configuration_id},
        )
