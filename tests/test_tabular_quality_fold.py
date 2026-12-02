"""Check the Quality fold's English rendering and exact citation paths."""

import json

from hypotrail.core.cite import parse_path
from hypotrail.ml.tabular.journey import _catalog
from hypotrail.ml.tabular.quality_fold import quality_fold_lines, quality_fold_parts


def test_quality_fold_orders_columns_and_cites_every_rendered_number():
    record_id = "exploration-" + "f" * 64
    record = {
        "values": {
            "n_rows": 100,
            "missing": [
                {"column": column, "n_missing": missing, "share": missing / 100}
                for column, missing in (("origin", 0), ("weight", 0), ("horsepower", 2), ("model_year", 0))
            ],
            "ranges": [
                {"column": "weight", "skewness": -0.2, "max": 5140.0, "extreme_tail_bound": 14830.05, "n_outside": None},
                {"column": "horsepower", "skewness": 1.23, "max": 230.0, "extreme_tail_bound": 540.0, "n_outside": 2},
            ],
            "cardinality": [{"column": "origin", "n_rare": 0, "rare_rows": 5}],
            "preparation_rules": {
                "missing_min_share": 0.05, "skew_log_min": 1.0, "extreme_tail_ratio": 3, "extreme_tail_quantile": 0.99,
            },
        },
    }
    draft = {"reasons": [{"column": "horsepower", "parameter": "log_transform"}]}
    copy = _catalog("texts")["python"]["preparation"]
    lines = quality_fold_lines(record_id, record["values"], draft, {"horsepower", "weight", "origin"}, copy)
    assert ["".join(segment["text"] for segment in line) for line in lines] == [
        "horsepower: 2 missing of 100 (2%) < 5%, skewness 1.23 ≥ 1, max 230 ≤ 3 × q99 (540), "
        "2 values outside the declared range: drafted: a signed log.",
        "origin: 0 missing of 100 (0%) < 5%, no category under 5 rows: no change.",
        "weight: 0 missing of 100 (0%) < 5%, skewness -0.2 < 1, max 5140 ≤ 3 × q99 (14830.05): no change.",
        "model_year: 0 missing of 100 (0%) < 5%: no change.",
    ]
    for line in lines:
        cited = [segment for segment in line if "record_id" in segment]
        assert cited
        for segment in cited:
            value = record
            for component in parse_path(segment["path"]):
                value = value[int(component)] if isinstance(value, list) else value[component]
            assert value == segment["value"]
            assert segment["record_id"] == record_id
        ordinary = "".join(segment["text"] for segment in line if "record_id" not in segment)
        assert not any(character.isascii() and character.isdigit() for character in ordinary)


def test_quality_fold_keeps_template_syntax_in_actual_column_names_literal():
    column = "{{fact:column|hidden}}"
    profile = {
        "n_rows": 1,
        "missing": [{"column": column, "n_missing": 0, "share": 0.0}],
        "ranges": [], "cardinality": [],
        "preparation_rules": {
            "missing_min_share": 0.05, "skew_log_min": 1.0, "extreme_tail_ratio": 3, "extreme_tail_quantile": 0.99,
        },
    }
    copy = _catalog("texts")["python"]["preparation"]
    line, = quality_fold_lines("exploration-" + "f" * 64, profile, {"reasons": []}, {column}, copy)
    assert json.dumps(line).count(column) == 1


def test_quality_fold_parts_split_inside_a_line_when_needed():
    record_id = "exploration-" + "f" * 64
    number = {
        "text": "1.9", "value": 0.019, "record_id": record_id,
        "path": "values.missing.0.share", "format": "compact_percent1",
    }
    lines = [
        [{"text": "First:"}, *([{"text": " "}, number] * 70)],
        [{"text": "Second row."}],
    ]
    first, second = quality_fold_parts(lines)
    assert first and second
    assert len([segment for segment in first if "record_id" in segment]) == 35
    assert "".join(segment["text"] for segment in first + second) == "First:" + " 1.9" * 70 + "\nSecond row."
    assert [segment for segment in first + second if "record_id" in segment] == [number] * 70
    for part in (first, second):
        answer = {"schema_version": "journey-preparation-quality/1", "write_sequence": 24, "segments": part}
        raw = f'Preparation Quality.\n{json.dumps(answer, ensure_ascii=False, separators=(",", ":"))}'
        assert len(raw.encode("utf-8")) < 8000
