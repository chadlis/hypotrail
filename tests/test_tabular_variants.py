import pytest


CURRENT = {"revision": "2" * 64, "revision_number": 2, "protocol_digest": "f" * 64}
EARLIER = {**CURRENT, "revision": "1" * 64, "revision_number": 1}
DECLARATION = {"variant_kinds": [
    "ridge_nested_cv", "ridge_stronger", "ridge_weaker", "drop_group:Body and performance", "ebm",
]}


def manifest(configuration_id, *, spec=CURRENT, status="completed", operation="execute", mode="native_ml", retry_of=None, revision=True):
    from hypotrail.core import revisions

    return {
        "kind": "attempt", "mode": mode, "operation": operation, "technical_status": status, "retry_of": retry_of,
        "effective_config": {
            "command": "run ml",
            "configuration": {"id": configuration_id, "declared": {"kind": configuration_id}},
            **({"study_revision": revisions.identity(spec)} if revision else {}),
        },
    }


@pytest.mark.parametrize(("identifier", "expected"), [
    ("ridge_nested_cv", {"kind": "ridge_nested_cv"}),
    ("ridge_stronger", {"kind": "ridge_stronger"}),
    ("ridge_weaker", {"kind": "ridge_weaker"}),
    ("drop_group:Body and performance", {"kind": "drop_group", "group": "Body and performance"}),
    ("drop_group:Unknown", None),
    ("drop_group:", None),
    ("ebm", None),
    ("ridge_unlisted", None),
])
def test_only_linear_variants_declared_by_the_workload_are_selected(identifier, expected):
    from hypotrail.ml.tabular.variants import declared_linear_variant

    assert declared_linear_variant(DECLARATION, identifier) == expected


def test_selection_refuses_a_catalogue_member_the_workload_does_not_declare():
    from hypotrail.ml.tabular.variants import declared_linear_variant

    assert declared_linear_variant({"variant_kinds": ["ridge_nested_cv"]}, "ridge_weaker") is None


def test_variant_use_is_distinct_per_revision_and_independent_of_attempt_status():
    from hypotrail.ml.tabular.variants import used_variants

    attempts = [
        manifest("mean_baseline", revision=False),
        manifest("linear"),
        manifest("ridge_nested_cv", status="running"),
        manifest("ridge_nested_cv", status="completed", retry_of="nested-first"),
        manifest("ridge_stronger", status="failed"),
        manifest("ridge_stronger", status="interrupted", retry_of="stronger-first"),
        manifest("drop_group:Body and performance", status="completed", spec=EARLIER),
        manifest("ridge_weaker", operation="import", mode="external_unknown"),
        manifest("ridge_weaker", operation="import"),
        manifest("ridge_weaker", mode="scripted_fixture"),
        manifest("ridge_weaker", revision=False),
    ]

    assert used_variants(CURRENT, iter(attempts)) == {"ridge_nested_cv", "ridge_stronger"}
    assert used_variants(EARLIER, iter(attempts)) == {"drop_group:Body and performance"}


def test_repeated_variant_can_reuse_the_budget_but_a_fourth_distinct_choice_is_refused():
    from hypotrail.core.errors import InvalidInputError
    from hypotrail.ml.tabular.variants import require_variant_slot

    attempts = [
        manifest("ridge_nested_cv", status="completed"),
        manifest("ridge_stronger", status="failed"),
        manifest("ebm", status="interrupted"),
    ]
    require_variant_slot(CURRENT, iter(attempts), "ridge_stronger")
    require_variant_slot(CURRENT, iter(attempts), "linear")
    with pytest.raises(InvalidInputError) as failure:
        require_variant_slot(CURRENT, iter(attempts), "ridge_weaker")
    assert failure.value.code == "VARIANT_BUDGET_EXHAUSTED"
    assert failure.value.stage == "request"
    assert failure.value.details == {"limit": 3, "used": 3, "configuration": "ridge_weaker"}
    require_variant_slot(EARLIER, iter(attempts), "ridge_weaker")


def test_third_variant_is_admitted_with_two_distinct_predecessors():
    from hypotrail.ml.tabular.variants import require_variant_slot

    attempts = [
        manifest("ridge_nested_cv"),
        manifest("ridge_nested_cv", status="failed", retry_of="nested-first"),
        manifest("ridge_stronger", status="interrupted"),
    ]
    require_variant_slot(CURRENT, iter(attempts), "ridge_weaker")
