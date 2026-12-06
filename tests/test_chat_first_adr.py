"""ADR 0012, chat first and the panel frozen: the owner's words, what is frozen, how a chat surface is accepted, and the pointers to it."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADR = ROOT / "docs" / "adr" / "0012-chat-first-the-panel-frozen.md"
LINK = "0012-chat-first-the-panel-frozen.md"


def _adr():
    return " ".join(ADR.read_text(encoding="utf-8").split())


def test_the_adr_quotes_the_owner_verbatim_and_says_what_is_frozen_what_stays_green_and_when_the_panel_returns():
    text = _adr()
    for words in (
        "\u00ab ce qu'on peut faire, c'est, nous concentrer sur le chat, que le chat marche très bien, qu'il marche de bout en bout, qu'on puisse aussi,"
        " lui donner la main pour qu'il fasse, tout le flux de façon complètement automatique et que ça puisse être tracé, qu'on puisse revenir"
        " par l'audit de tout ce qui a été fait \u00bb",
        "\u00ab il y aura uniquement le compagnon, en Marimo Notebook, en live \u00bb",
        "\u00ab pas du tout, prioriser pour le moment le panneau et l'intégrer dans un deuxième temps \u00bb",
    ):  # the French quotation marks are escapes: tests/ holds none (D-043 on chadlis/hypotrail#75)
        assert words in text, words
    assert "2026-12-06" in text and "D-981" in text
    assert "no new work" in text and "no new parity row" in text  # what is frozen
    # what stays green: the panel's tests on every pull request, the one test waiting for the owner's signatures apart, and no branch protection
    assert "the panel's tests keep running in CI on every pull request: a change that breaks one of them is fixed before merge" in text
    assert "the `client` job is red on `main` for one test" in text and "stays red until he signs" in text
    assert "open and waiting for the owner's choice, proposes to run that test apart in a job `parity-final-signoff`" in text
    assert "it is not the owner's decision and stays provisional until his review at the end of phase 1" in text
    assert "no branch protection: it is a rule for agents" in text
    assert "blocking" not in text
    assert "`panel-later`" in text
    assert re.search(r"returns after phase 1[^.]*owner", text)  # when the panel comes back


def test_the_adr_says_how_a_new_chat_surface_is_accepted_in_phase_1():
    text = _adr()
    assert "accepted by a journey test without a model, run in CI, and by a fresh review by a reviewer who did not build it" in text
    assert "the owner reviews these surfaces at the end of phase 1. This point is provisional until he signs it." in text


def test_the_roadmap_and_the_readme_point_to_the_adr():
    for path in (ROOT / "README.md", ROOT / "docs" / "product" / "ROADMAP.md"):
        assert LINK in path.read_text(encoding="utf-8"), path


def test_the_adr_records_d1_to_d7_of_d981_with_their_content():
    text = _adr()
    decided = {
        "D1": ("The automatic decision authority decides every step** (D1), the opening of the final test included, each as a traced proxy Decision",
               "This lifts OD-2 for that decision authority only", "model choice, the final test and the conclusion"),
        "D2": ("D2: no paid journey runs in CI", "at most USD 3 per journey"),
        "D3": ("D3: the chat writes the lesson page, the notebook and the workbench after the final test is opened",),
        "D4": ("D4: the senior guidance depth removes teaching layers and rewords no engine text",),
        "D5": ("(D5). The Study is to hold both, chosen at its creation and changed by a recorded act, and each Decision is to keep the values in force",),
        "D6": ("D6: the sample rows of step 1 go in the notebook, not in the chat",),
        "D7": ("D7: the write journal carries a declared time, outside the identity of the records",),
    }
    for decision, phrases in decided.items():
        for phrase in phrases:
            assert phrase in text, (decision, phrase)
    assert "Under `accompanied`, those three stay the person's, and the final test is still opened by a `human` Decision" in text


def test_the_adr_names_the_words_left_as_they_are_and_who_renames_them():
    text = _adr()
    assert "They are data ported from the old tool and are not reworded (ADR 0010, point 1)" in text
    assert '"the junior" (the person, not the `junior` guidance depth)' in text
    assert "are renamed by #628 when it adds the fields" in text
    assert 'its earlier name "the automatic mode"' in text and "is the earlier name of the `automatic` decision authority" in text
