"""The matrix of modes (ADR 0012): the alternatives path, under the accompanied decision authority with the junior guidance depth,
walked once to the end on a synthetic final export without a model (`tests/_mode_matrix.py`); each test reads the walked Study.
"""

import pytest
from _mode_matrix import check_audit, check_decisions, check_notebook, check_provenance, walked_journey

AUTHORITY, DEPTH = "accompanied", "junior"
PATH = "alternatives"


@pytest.fixture(scope="module")
def study(tmp_path_factory):
    yield from walked_journey(tmp_path_factory.mktemp("alternatives"), AUTHORITY, DEPTH, path=PATH)


def test_the_person_decides_every_step_of_the_alternatives_path_and_each_decision_keeps_accompanied_and_junior(study):
    check_decisions(study, AUTHORITY, DEPTH, path=PATH)


def test_each_decision_names_the_agent_its_client_declared_never_authenticated(study):
    check_provenance(study)


def test_the_audit_gives_one_line_per_write_in_write_order_and_accompanied_and_junior_in_force(study):
    check_audit(study, AUTHORITY, DEPTH)


def test_report_notebook_writes_a_python_file_whose_decisions_chapter_matches_the_audit(study, tmp_path):
    check_notebook(study, tmp_path)
