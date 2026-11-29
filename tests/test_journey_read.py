"""Exercise the first tabular journey read through the command line."""

import json

import pytest

from _study_helpers import ROOT, run_cli, run_json
from test_tabular_init import initialize, inputs, members_ref

from hypotrail.core import canonical, lock


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/01-discover_data.json"


@pytest.fixture
def study(tmp_path, inputs):
    folder = tmp_path / "study"
    initialize(inputs, folder)
    return folder


def test_pause_matches_the_first_kept_english_state_without_a_lock_or_a_write(study, monkeypatch):
    def snapshot():
        return {path.relative_to(study): path.read_bytes() for path in study.rglob("*") if path.is_file()}

    baseline = run_cli("status", "--study", study, "--since", "0", "--json")
    before = snapshot()

    def fail_lock(*_args, **_kwargs):
        pytest.fail("A journey read must never take or probe the Study lock")

    with monkeypatch.context() as scoped:
        scoped.setattr(lock, "writer_lock", fail_lock)
        scoped.setattr(lock, "is_held", fail_lock)
        code, out, err = run_cli(
            "journey", "--study", study, "--part", "pause", "--step", "current", "--lang", "en", "--json",
        )

    assert code == 0 and err == ""
    assert len(out.encode("utf-8")) <= 6000
    result = json.loads(out)
    assert result["schema_version"] == "journey/1"
    assert result["language"] == "en"
    assert result["write_sequence"] == 2
    assert result["steps"]["current"] == {"step": "discover_data", "n": 1}
    assert result["steps"]["total"] == 1
    assert result["ledger"]["target_looks"] == 0
    old_pause = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]["pause"]
    pause = result["pause"]
    assert pause["schema_version"] == "journey-pause/1"
    assert pause["position"] == {"step_id": old_pause["position"]["step_id"], "n": 1, "total": 1, "completed": 0}
    assert (pause["kind"], pause["question"]) == (old_pause["kind"], old_pause["question"])
    assert pause["options"] == [
        {"id": option, "label": old_pause["option_labels"][option], "recommended": option == old_pause["recommended_option"]}
        for option in old_pause["options"]
    ]
    assert snapshot() == before
    assert run_cli("status", "--study", study, "--since", "0", "--json") == baseline


def test_card_and_path_use_the_frozen_declaration_without_opening_memberships(study):
    spec = canonical.loads((study / "study.json").read_bytes())
    (study / members_ref(spec)["path"]).unlink()
    code, result, err = run_json("journey", "--study", study, "--part", "all", "--step", "discover_data", "--since", 0)
    assert code == 0 and err == ""
    assert result["cards"]["schema_version"] == "step-cards/1"
    card, = result["cards"]["steps"]
    assert card["step"] == "discover_data"
    assert card["picture"]["caption"]
    assert "mpg" in card["picture"]["data"]["columns"]
    assert result["glossary"]
    assert [entry["phase"] for entry in result["since"]] == ["begin", "end"]
    for part in ("cards", "path", "glossary", "whatif"):
        code, result, err = run_json("journey", "--study", study, "--part", part)
        assert code == 0 and err == ""
        assert part in result or part == "path" and "steps" in result


@pytest.mark.parametrize(("domain", "workload"), [("regression", "bike_day"), ("agentic", "chinook")])
def test_unsupported_tracks_refuse_journey(study, domain, workload):
    path = study / "study.json"
    spec = canonical.loads(path.read_bytes())
    spec.update(domain=domain, workload=workload, artifacts=[])
    path.write_bytes(canonical.dumps(spec))
    code, output, _ = run_json("journey", "--study", study)
    assert code != 0 and output["error"]["code"] == "UNSUPPORTED_CAPABILITY"


@pytest.mark.parametrize(("args", "refusal"), [
    (("--step", "split"), "INVALID_ARGUMENTS"),
    (("--value", "undeclared"), "INVALID_ARGUMENTS"),
    (("--lang", "fr"), "INVALID_ARGUMENTS"),
    (("--part", "unknown"), "INVALID_ARGUMENTS"),
    (("--since", "-1"), "INVALID_ARGUMENTS"),
    (("--since", "3"), "WRITE_SEQUENCE_AHEAD"),
])
def test_invalid_selectors_refuse(study, args, refusal):
    code, output, _ = run_json("journey", "--study", study, *args)
    assert code != 0 and output["error"]["code"] == refusal
