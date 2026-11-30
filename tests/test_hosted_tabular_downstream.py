from contextlib import contextmanager
import runpy
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "parity"


@pytest.fixture
def downstream():
    return runpy.run_path(str(SCRIPTS / "run_hosted_tabular_downstream.py"))["replay"]


def test_unknown_profile_refuses_before_staging(downstream, monkeypatch):
    def forbidden(*args):
        pytest.fail("An unadmitted profile must not stage inputs.")

    monkeypatch.setitem(downstream.__globals__, "verified_study", forbidden)
    with pytest.raises(ValueError):
        downstream("final-test", *([None] * 5))


@pytest.mark.parametrize(("profile", "function", "verdict"), [
    ("tabular-ebm", "replay_ebm", "T15B_EBM_PASS"),
    ("tabular-diagnostics", "replay_flags", "T15C_FLAGS_PASS"),
])
def test_verified_context_supplies_only_fixed_profile_verdict(downstream, monkeypatch, profile, function, verdict):
    command, reader, study = object(), object(), object()

    @contextmanager
    def verified(*args):
        assert args == ("source", "workload", "assignment", "export", "pin")
        yield command, reader, study, {"development_rows": 318, "folds": 5}, "mpg"

    def check(*args, **kwargs):
        assert args == ((command, study) if profile == "tabular-ebm" else (command, reader, study))
        assert kwargs == {"rows": 318, "folds": 5, "unit": "mpg"}
        return verdict

    monkeypatch.setitem(downstream.__globals__, "verified_study", verified)
    monkeypatch.setitem(downstream.__globals__, function, check)
    assert downstream(profile, "source", "workload", "assignment", "export", "pin") == verdict
    monkeypatch.setitem(downstream.__globals__, function, lambda *args, **kwargs: "unbounded output")
    with pytest.raises(ValueError):
        downstream(profile, "source", "workload", "assignment", "export", "pin")


def test_comparison_profile_requires_a_trusted_oracle(downstream, monkeypatch):
    @contextmanager
    def forbidden(*args):
        pytest.fail("A comparison without an oracle must refuse before staging.")

    monkeypatch.setitem(downstream.__globals__, "verified_study", forbidden)
    with pytest.raises(ValueError):
        downstream("tabular-comparison", *([None] * 5))


def test_comparison_profile_invokes_the_bounded_reader(downstream, monkeypatch):
    command, study, oracle, result = object(), object(), object(), object()

    def reader(program, *args):
        assert "from hypotrail.ml.tabular.comparison import selection" in program
        assert args == (study, "linear", "ridge", "ebm")
        return result

    @contextmanager
    def verified(*args):
        assert args == ("source", "workload", "assignment", "export", "pin")
        yield command, reader, study, {"development_rows": 318, "folds": 5}, "mpg"

    def compare(actual_command, select, actual_study, **kwargs):
        assert (actual_command, actual_study) == (command, study)
        assert kwargs == {"rows": 318, "folds": 5, "unit": "mpg", "oracle": oracle}
        assert select(study, ("linear", "ridge", "ebm")) is result
        return "T16_COMPARISONS_PASS"

    monkeypatch.setitem(downstream.__globals__, "verified_study", verified)
    monkeypatch.setitem(downstream.__globals__, "replay_comparisons", compare)
    assert downstream("tabular-comparison", "source", "workload", "assignment", "export", "pin",
                      oracle=oracle) == "T16_COMPARISONS_PASS"


def test_preview_profile_requires_projection_and_uses_only_verified_development(downstream, monkeypatch):
    command, study, oracle = object(), object(), object()

    @contextmanager
    def verified(*args):
        assert args == ("source", "workload", "assignment", "export", "pin")
        yield command, object(), study, {"development_rows": 318, "folds": 5}, "mpg"

    def check(actual_command, actual_study, **kwargs):
        assert (actual_command, actual_study) == (command, study)
        assert kwargs == {"rows": 318, "unit": "mpg", "expected": oracle}
        return "T17_PREVIEWS_PASS"

    monkeypatch.setitem(downstream.__globals__, "verified_study", verified)
    monkeypatch.setitem(downstream.__globals__, "replay_previews", check)
    args = ("source", "workload", "assignment", "export", "pin")
    with pytest.raises(ValueError):
        downstream("tabular-previews", *args)
    assert downstream("tabular-previews", *args, oracle=oracle) == "T17_PREVIEWS_PASS"
