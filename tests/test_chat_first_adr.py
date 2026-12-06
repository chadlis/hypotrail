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
    assert "`client`" in text and "blocking" in text  # what stays green
    assert "`panel-later`" in text
    assert re.search(r"returns after phase 1[^.]*owner", text)  # when the panel comes back


def test_the_adr_says_how_a_new_chat_surface_is_accepted_in_phase_1():
    text = _adr()
    assert "accepted by a journey test without a model, run in CI, and by a fresh review by a reviewer who did not build it" in text
    assert "the owner reviews these surfaces at the end of phase 1. This point is provisional until he signs it." in text


def test_the_roadmap_and_the_readme_point_to_the_adr():
    for path in (ROOT / "README.md", ROOT / "docs" / "product" / "ROADMAP.md"):
        assert LINK in path.read_text(encoding="utf-8"), path
