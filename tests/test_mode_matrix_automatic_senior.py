"""The matrix of modes (ADR 0012): the automatic decision authority with the senior guidance depth, on the default path, walked
once to the end on a synthetic final export without a model (`tests/_mode_matrix.py`); each test reads the walked Study.
"""

import pytest
from _mode_matrix import check_audit, check_decisions, check_notebook, check_provenance, check_served_pauses, walked_journey

AUTHORITY, DEPTH = "automatic", "senior"


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    yield from walked_journey(tmp_path_factory.mktemp("automatic-senior"), AUTHORITY, DEPTH)


@pytest.fixture
def study(walked):
    return walked[0]


def test_every_pause_served_to_the_chat_has_the_senior_form_without_the_data_card_fold_and_explain_first(walked):
    check_served_pauses(walked[1], AUTHORITY, DEPTH)


def test_the_engine_s_default_decides_every_step_of_the_default_path_and_each_decision_keeps_automatic_and_senior(study):
    check_decisions(study, AUTHORITY, DEPTH)


def test_each_decision_names_the_agent_its_client_declared_never_authenticated(study):
    check_provenance(study)


def test_the_audit_gives_one_line_per_write_in_write_order_and_automatic_and_senior_in_force(study):
    check_audit(study, AUTHORITY, DEPTH)


def test_report_notebook_writes_a_python_file_whose_decisions_chapter_matches_the_audit(study, tmp_path):
    check_notebook(study, tmp_path)
