"""Check the handbook's account of the tabular data-card fold."""

from pathlib import Path


def test_the_data_card_describes_its_frozen_values_and_ported_row_definition_separately():
    handbook = Path(__file__).resolve().parents[1] / "docs" / "handbook" / "handbook.html"
    parts = handbook.read_text(encoding="utf-8").splitlines()
    [paragraph] = [part for part in parts if "the pause offers the data card as a fold" in part]

    assert paragraph.count("what one row is") == 1
    assert "The frozen Workload supplies the counts and columns." in paragraph
    assert "The ported Auto MPG text explains what one row is." in paragraph
