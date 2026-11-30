import pytest

from hypotrail.ml.tabular.final_opening import bind_opening_choice


def context():
    variants = ("hgb", "ridge_weaker", "ebm")
    comparisons = ("c1", "c2", "c3", "c4")
    def row(step, option, pos):
        return dict(question_id="journey:" + step, option_id=option, write_sequence=pos,
                    revision="r1", decision_id=f"d{pos}", applies=True)
    selected = {
        "adopted": variants, "comparisons": comparisons,
        "decision": row("model_variant", 'variants:["hgb","ridge_weaker","ebm"]', 3),
        "model_choice": dict(row("model_choice", "fit.linear", 21), cited_ids=[*comparisons, "r1"]),
    }
    declaration = {
        "variant_kinds": list(variants),
        "final_test": {"opened_in_walk": True},
        "memberships": {"public_check": 4},
    }
    return dict(revision="r1", declaration=declaration, selection=selected,
                criterion=row("success_criterion", "mae:0.1", 1))


@pytest.mark.parametrize("slot,config", [("fit.baseline", "mean_baseline"), ("fit.linear", "linear"),
                                         ("fit.variant", "hgb"), ("fit.variant:2", "ridge_weaker"),
                                         ("fit.variant:3", "ebm")])
def test_binds_slot_and_regression_rule(slot, config):
    inputs = context()
    inputs["selection"]["model_choice"]["option_id"] = slot
    bound = bind_opening_choice(**inputs, value={"rule": None, "model": slot})
    assert bound.configuration == config
    assert bound.option_id == '{"model":"' + slot + '","rule":null}'
    assert (bound.revision, bound.choice_id, bound.criterion_id) == ("r1", "d21", "d1")


@pytest.mark.parametrize("value", [None, {}, {"model": "fit.linear"}, {"model": "fit.linear", "rule": False},
                                  {"model": "linear", "rule": None}, {"model": "fit.variant", "rule": None},
                                  {"model": "fit.linear", "rule": None, "extra": None}])
def test_rejects_unbound_opening_value(value):
    assert bind_opening_choice(**context(), value=value) is None


@pytest.mark.parametrize("change", ["revision", "criterion", "choice", "variant", "citations", "order", "declared"])
def test_rejects_stale_or_incomplete_inputs(change):
    inputs = context()
    selection = inputs["selection"]
    if change == "revision":
        inputs["revision"] = "r2"
    elif change == "criterion":
        inputs["criterion"]["write_sequence"] = 23
    elif change == "choice":
        selection["model_choice"] = None
    elif change == "variant":
        selection["decision"]["applies"] = False
    elif change == "citations":
        selection["model_choice"]["cited_ids"].pop(0)
    elif change == "order":
        selection["adopted"] = selection["adopted"][::-1]
    else:
        inputs["declaration"]["variant_kinds"].remove("ebm")
    assert bind_opening_choice(**inputs, value={"model": "fit.linear", "rule": None}) is None


@pytest.mark.parametrize("slot", ["fit.variant:2", "fit.variant:1", "fit.variant:4", "hgb"])
def test_refuses_slot_outside_adopted_models(slot):
    inputs = context()
    selected = inputs["selection"]
    selected["adopted"] = ("hgb",)
    selected["decision"]["option_id"] = 'variants:["hgb"]'
    selected["comparisons"] = ("c1", "c2")
    selected["model_choice"].update(option_id=slot, cited_ids=["c1", "c2", "r1"])
    assert bind_opening_choice(**inputs, value={"model": slot, "rule": None}) is None



@pytest.mark.parametrize(("final_test", "memberships"), [
    (None, {"public_check": 4}),
    ({"opened_in_walk": False}, {"public_check": 4}),
    ({"opened_in_walk": 1}, {"public_check": 4}),
    ({"opened_in_walk": True}, {}),
    ({"opened_in_walk": True}, {"public_check": 0}),
    ({"opened_in_walk": True}, {"public_check": True}),
    ({"opened_in_walk": True}, {"public_check": 4.5}),
])
def test_opening_choice_requires_an_explicit_sealed_walk_partition(final_test, memberships):
    inputs = context()
    inputs["declaration"].update(final_test=final_test, memberships=memberships)
    assert bind_opening_choice(**inputs, value={"model": "fit.linear", "rule": None}) is None


def test_accepts_integral_float_membership_allowed_by_the_workload_schema():
    inputs = context()
    inputs["declaration"]["memberships"]["public_check"] = 4.0
    bound = bind_opening_choice(**inputs, value={"model": "fit.linear", "rule": None})
    assert bound is not None and bound.configuration == "linear"
