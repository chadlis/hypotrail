"""An unjournaled exploration must be refused before a chart opens its artifact."""

from hypotrail.core import artifacts
from hypotrail.ml.tabular.step_cards import Evidence


def test_chart_evidence_never_resolves_unjournaled_explorations(tmp_path, monkeypatch):
    evidence = Evidence.__new__(Evidence)
    evidence.study = tmp_path
    evidence.spec = {"revision": "r"}
    evidence.journal = []
    evidence._cache = {}
    evidence._explorations = {}

    def forbidden(*args):
        raise AssertionError("a chart tried to open an unregistered exploration artifact")

    monkeypatch.setattr(artifacts, "resolve", forbidden)
    assert evidence.exploration("exploration-" + "0" * 64) is None
