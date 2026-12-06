"""Keep the journey's first-use vocabulary anchored to the glossary."""

import re
from pathlib import Path


GLOSSARY = Path(__file__).resolve().parents[1] / "GLOSSARY.md"
JOURNEY_TERMS = {
    "Study", "Write sequence", "Decision", "Pending decision", "Workload",
    "Track", "Protocol", "Exposure", "Partition", "Item", "Configuration",
    "Attempt", "Observation set", "Reference", "Scorer", "Metric", "Assessment",
    "Comparison", "Control", "Candidate", "Journey", "Target look",
}


def test_journey_terms_have_in_ml_lines_before_avoid():
    parts = re.split(r"^\*\*(.+?)\*\*:\s*$", GLOSSARY.read_text(encoding="utf-8"), flags=re.MULTILINE)
    entries = dict(zip(parts[1::2], parts[2::2], strict=True))
    missing = JOURNEY_TERMS.difference(entries)
    assert not missing
    for term in sorted(JOURNEY_TERMS):
        entry = entries[term]
        assert re.search(r"^_In ML_: \S[^\n]*\n_Avoid_: ", entry, re.MULTILINE), term


def _entries():
    parts = re.split(r"^\*\*(.+?)\*\*:\s*$", GLOSSARY.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {term: body.strip().split("\n\n", 1)[0] for term, body in zip(parts[1::2], parts[2::2], strict=True)}


def test_decision_authority_and_guidance_depth_are_entries_with_their_values_and_the_records_to_carry_them():
    entries = _entries()
    authority, depth = entries.get("Decision authority", ""), entries.get("Guidance depth", "")
    assert "`accompanied`" in authority and "`automatic`" in authority, authority
    assert "`junior`" in depth and "`senior`" in depth, depth
    for entry in (authority, depth):
        # the fields land with chadlis/hypotrail#624 and #628: the entry says which records are to carry them, not that they do
        assert "to be carried by the Study" in entry and "each Decision" in entry and "#624" in entry and "#628" in entry, entry
        assert "ADR 0012" in entry, entry
        assert not re.search(r"\bMode\b", entry.split("_Avoid_:", 1)[0].replace("**Mode**", "")), entry
        assert re.search(r"^_Avoid_: mode\b", entry, re.MULTILINE), entry
    # `automatic` is decided, not built: the entry says what the CLI does today and which ticket builds it
    assert "`PERSON_ONLY_STEPS`" in authority and "chadlis/hypotrail#630 builds the `automatic` value" in authority, authority
    assert '"the junior" is the person, not this value' in depth, depth


def test_mode_keeps_its_meaning_the_provenance_of_an_attempt():
    assert _entries()["Mode"] == (
        "How an Attempt's outputs came to exist: `native_ml`, `scripted_fixture`, `llm_live` or `external_unknown`.\n_Avoid_: profile, backend"
    )
