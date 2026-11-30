"""Exercise the first tabular journey read through the command line."""

import json

import pytest

from _study_helpers import ROOT, run_cli, run_json
from test_tabular_init import initialize, inputs, members_ref

from hypotrail.core import canonical, lock, write_journal


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/01-discover_data.json"
CONTENT = ROOT / "src/hypotrail/ml/tabular/journey"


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
    assert result["steps"]["total"] == 14
    assert result["ledger"]["target_looks"] == 0
    next_action = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = next_action["pause"]
    assert result["steps"]["recap"] == next_action["plan_recap"]
    pause = result["pause"]
    assert pause["schema_version"] == "journey-pause/1"
    assert pause["position"] == {**old_pause["position"], "n": 1}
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
    assert [(item["write_sequence"], item["text"]) for item in result["since"]] == [(2, "The study was created.")]
    for part in ("cards", "path", "glossary", "whatif"):
        code, result, err = run_json("journey", "--study", study, "--part", part)
        assert code == 0 and err == ""
        assert part in result or part == "path" and "steps" in result
        if part == "path":
            steps = result["steps"]
            assert len(steps["list"]) == steps["total"] == 14
            assert [item["state"] for item in steps["list"]] == ["current", *["upcoming"] * 13]


def test_pause_stays_bounded_with_a_long_write_journal(study):
    for number in range(18):
        with write_journal.writing(study, "report", f"synthetic-report-{number}") as writing:
            writing.begin()
    code, out, err = run_cli("journey", "--study", study, "--part", "pause", "--since", 0, "--json")
    assert code == 0 and err == ""
    assert len(out.encode("utf-8")) <= 6000
    pause = json.loads(out)
    assert pause["write_sequence"] == 38 and pause["since"] == []
    code, path, err = run_json("journey", "--study", study, "--part", "path", "--since", 0)
    assert code == 0 and err == ""
    # One change per ended write (T19d): `init`, then the eighteen reports, each "The study changed." in the old digest's words.
    assert path["write_sequence"] == 38 and len(path["since"]) == 19
    assert [item["kind"] for item in path["since"]] == ["other"] * 19


def test_explain_first_serves_the_old_development_glossary_and_step_copy(study):
    glossary = json.loads((CONTENT / "glossary.json").read_bytes())["data"]["terms"]["development_rows"]
    step = json.loads((CONTENT / "steps.json").read_bytes())["data"]["steps"]["discover_data"]
    code, data, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    parts = "".join(segment["text"] for segment in data["pause"]["explain"])
    assert glossary["term"] in parts
    assert glossary["definition"] in parts
    assert step["method"] in parts and step["interpretation"] in parts
    # The English twin's step 1 explanation, word for word: the term in bold, and the Auto MPG observation unit (T25).
    twin = json.loads(REFERENCE.with_name("01-discover_data.chat.json").read_bytes())[2]["explain"]
    assert parts == "\n\n".join(part["text"] for part in twin if part["k"] == "eng")


@pytest.mark.parametrize(("domain", "workload"), [("regression", "bike_day"), ("agentic", "chinook")])
def test_unsupported_tracks_refuse_journey(study, domain, workload):
    path = study / "study.json"
    spec = canonical.loads(path.read_bytes())
    spec.update(domain=domain, workload=workload, artifacts=[])
    path.write_bytes(canonical.dumps(spec))
    code, output, _ = run_json("journey", "--study", study)
    assert code != 0 and output["error"]["code"] == "UNSUPPORTED_CAPABILITY"


@pytest.mark.parametrize(("args", "refusal", "message"), [
    (("--step", "split"), "INVALID_ARGUMENTS", "step is unavailable"),
    (("--value", "undeclared"), "INVALID_ARGUMENTS", "has no choice value"),
    (("--lang", "fr"), "INVALID_ARGUMENTS", "argument --lang: invalid choice"),
    (("--part", "unknown"), "INVALID_ARGUMENTS", "argument --part: invalid choice"),
    (("--since", "-1"), "INVALID_ARGUMENTS", "takes a non-negative integer"),
    (("--since", "3"), "WRITE_SEQUENCE_AHEAD", "above the Study's"),
])
def test_invalid_selectors_refuse(study, args, refusal, message):
    code, output, _ = run_json("journey", "--study", study, *args)
    assert code != 0 and output["error"]["code"] == refusal
    assert message in output["error"]["message"]
