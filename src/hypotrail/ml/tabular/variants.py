"""Select declared variants and account for variants recorded by a Study."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from hypotrail.core import artifacts, canonical, contracts, decisions, evaluator, revisions, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import InvalidInputError
from hypotrail.core.journey import step_decisions
from hypotrail.ml.partitions import DEV
from hypotrail.ml.study import MODE


MAX_VARIANTS = 3
RIDGE_VARIANTS = frozenset({"ridge_nested_cv", "ridge_stronger", "ridge_weaker"})
MODEL_FAMILIES = frozenset({"ebm", "hgb"})
_CHOICE_PREFIX = "variants:"
_CHOICE_ERROR = "The Decision must name an ordered selection of one to three distinct declared variants."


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


def draft_variants(
    declaration: Mapping, spec: dict, manifests: Iterable[Mapping], diagnostics: Mapping | None,
) -> tuple[str, ...]:
    """Draft the ordered challengers from verified development diagnostics and recorded Attempts."""
    from hypotrail.ml.tabular.families import shortlist

    tuned = ("ridge_nested_cv",)
    if declared_variant(declaration, tuned[0]) is None:
        return ()
    used = used_variants(spec, manifests)
    remaining = MAX_VARIANTS - len(used)
    if remaining <= 0 and tuned[0] not in used:
        return ()
    if declared_variant(declaration, "ebm") is None or remaining < 2:
        return tuned
    if "ebm" in shortlist(declaration, diagnostics)["shortlist"]:
        return (*tuned, "ebm")
    return tuned


def _development_assessments(study: Path, revision: dict, manifests: Sequence[Mapping]) -> dict[str, str]:
    configurations = {"mean_baseline", "linear"}
    observations = {}
    for manifest in manifests:
        effective = manifest["effective_config"]
        configuration = (effective.get("configuration") or {}).get("id")
        if (
            manifest["operation"] != "execute" or manifest["mode"] != MODE or manifest["technical_status"] != "completed"
            or effective.get("partition") != DEV
            or configuration not in configurations
        ):
            continue
        for ref in layout.observation_set_refs(manifest):
            observation = canonical.loads(artifacts.read_verified(study, ref))
            contracts.validate(observation)
            if observation["provenance"].get("partition") == DEV:
                observations[observation["observation_set_id"]] = configuration
    pair = {}
    for assessment in reversed(decisions.assessments_in_order(study, journaled_only=True)):
        configuration = observations.get(assessment["observation_set_id"])
        if configuration is not None and assessment["study_revision"] == revision:
            pair.setdefault(configuration, assessment["assessment_id"])
        if pair.keys() == configurations:
            break
    return pair


def read_selection(study: Path, spec: dict, declaration: Mapping) -> dict:
    """Read the Step 11 selection and draft it from the newest verified development pair."""
    from hypotrail.ml.tabular import diagnostics

    evaluator.refuse_protected(spec, stage="journey")
    manifests = [layout.read_manifest(study, identifier) for identifier in layout.attempt_ids(study)]
    adopted = applied_variants(declaration, decisions.history(study, question_id="journey:model_variant"))
    pair = _development_assessments(study, revisions.identity(spec), manifests)
    if len(pair) != 2:
        return {"draft": (), "adopted": adopted, "cited_ids": (), "nonlinear_features": ()}
    baseline, linear = pair["mean_baseline"], pair["linear"]
    verified = diagnostics.read_development(study, baseline_assessment_id=baseline, linear_assessment_id=linear)
    return selection_from_diagnostics(declaration, spec, manifests, verified, (baseline, linear), adopted=adopted)


def selection_from_diagnostics(
    declaration: Mapping, spec: dict, manifests: Iterable[Mapping], verified: Mapping,
    assessment_ids: tuple[str, str], *, adopted: tuple[str, ...] = (), include_flags: bool = False,
) -> dict:
    """Draft the next proposal from the selected Development diagnostics."""
    flags = verified["linear_checks"]["flags"]
    nonlinear = tuple(dict.fromkeys(flag["feature"] for flag in flags if flag["check"] == "nonlinearity" and flag.get("feature")))
    return {
        "draft": draft_variants(declaration, spec, manifests, verified), "adopted": adopted,
        "cited_ids": assessment_ids, "nonlinear_features": nonlinear,
        **({"diagnostic_flags": tuple(flags)} if include_flags else {}),
    }


def variant_choice_id(declaration: Mapping, selection: Sequence[str]) -> str:
    """Encode the ordered selection, raising ValueError for an invalid selection."""
    if (
        not isinstance(selection, Sequence) or isinstance(selection, str)
        or not 1 <= len(selection) <= MAX_VARIANTS
        or any(not isinstance(identifier, str) or declared_variant(declaration, identifier) is None
               for identifier in selection)
        or len(set(selection)) != len(selection)
    ):
        raise ValueError(_CHOICE_ERROR)
    return f'{_CHOICE_PREFIX}{canonical.dumps(list(selection)).decode("utf-8")}'


def applied_variants(declaration: Mapping, history: Sequence[dict]) -> tuple[str, ...]:
    """Resolve the ordered closed selection of the applicable Step 11 Decision."""
    _, applicable = step_decisions(history)
    choice = applicable.get("model_variant")
    if choice is None:
        return ()
    option_id = choice["option_id"]
    if not isinstance(option_id, str) or not option_id.startswith(_CHOICE_PREFIX):
        raise ValueError(_CHOICE_ERROR)
    try:
        selected = canonical.loads(option_id.removeprefix(_CHOICE_PREFIX))
    except InvalidInputError:
        raise ValueError(_CHOICE_ERROR) from None
    if not isinstance(selected, list) or option_id != variant_choice_id(declaration, selected):
        raise ValueError(_CHOICE_ERROR)
    return tuple(selected)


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
