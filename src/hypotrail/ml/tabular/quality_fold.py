"""Render the cited column-by-column Quality reading."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from itertools import accumulate
import json

from ...core.cite import CitedValue, NamedValue, Segment, Unavailable, fill


def quality_fold_lines(
    record_id: str, profile: Mapping, draft: Mapping, kept: Collection[str], copy: Mapping,
) -> list[list[Segment]]:
    """Render the legacy changed-first ordering using paths in the verified Quality record."""
    rules = profile["preparation_rules"]
    checks: dict[str, list[list[Segment]]] = defaultdict(list)
    decimal = "compact_decimal2"

    def cited(path: str, value: int | float, format_name: str = decimal) -> CitedValue:
        return CitedValue(value, f"values.{path}", record_id, format_name)

    def rule(name: str, format_name: str = decimal) -> CitedValue:
        return cited(f"preparation_rules.{name}", rules[name], format_name)

    def named(template: str, **values: NamedValue) -> list[Segment]:
        return fill(template, lambda *_: Unavailable.MISSING, values=values)

    for i, item in enumerate(profile["missing"]):
        share = item["share"]
        checks[item["column"]].append(named(
            copy["missing_check"],
            missing=cited(f"missing.{i}.n_missing", item["n_missing"]),
            rows=cited("n_rows", profile["n_rows"]),
            share_percent=cited(f"missing.{i}.share", share, "compact_percent1"),
            comparison="≥" if share >= rules["missing_min_share"] else "<",
            minimum_share_percent=rule("missing_min_share", "pts0"),
        ))
    for i, item in enumerate(profile["ranges"]):
        column = checks[item["column"]]
        path = f"ranges.{i}"
        skew = item["skewness"]
        if skew is not None:
            column.append(named(
                copy["skew_check"].replace("{skew_limit:g}", "{skew_limit}"),
                skewness=cited(f"{path}.skewness", skew),
                comparison="≥" if skew >= rules["skew_log_min"] else "<",
                skew_limit=rule("skew_log_min"),
            ))
        bound = item["extreme_tail_bound"]
        if bound is not None:
            maximum = item["max"]
            column.append(named(
                copy["tail_check"].replace("{tail_multiplier:g}", "{tail_multiplier}"),
                maximum=cited(f"{path}.max", maximum),
                comparison=">" if maximum > bound else "≤",
                tail_multiplier=rule("extreme_tail_ratio"),
                tail_percent=rule("extreme_tail_quantile", "pts0"),
                bound=cited(f"{path}.extreme_tail_bound", bound),
            ))
        outside = item["n_outside"]
        if outside is not None:
            column.append(named(copy["range_check"], outside=cited(f"{path}.n_outside", outside)))
    for i, item in enumerate(profile["cardinality"]):
        count = item["n_rare"]
        checks[item["column"]].append(named(
            copy["rare_check_some" if count else "rare_check_none"],
            count=cited(f"cardinality.{i}.n_rare", count),
            threshold=cited(f"cardinality.{i}.rare_rows", item["rare_rows"]),
        ))

    parameters = defaultdict(dict)
    for reason in draft["reasons"]:
        parameters[reason["column"]][reason["parameter"]] = None
    verdict = copy["quality_verdict"]
    before, _, after = verdict["line"].partition("{checks}")
    order = sorted(checks, key=lambda name: (name not in parameters, name not in kept))
    lines = []
    for name in order:
        outcome = copy["no_change"]
        if name in parameters:
            labels = verdict["parameter_words"]
            outcome = copy["drafted_prefix"] + verdict["parameter_separator"].join(
                labels.get(parameter, parameter) for parameter in parameters[name]
            )
        line = named(before, column=name)
        for index, check in enumerate(checks[name]):
            if index:
                line.append({"text": verdict["check_separator"]})
            line.extend(check)
        line.extend(named(after, outcome=outcome))
        lines.append(line)
    return lines


def quality_fold_parts(lines: Sequence[Sequence[Segment]]) -> tuple[list[Segment], list[Segment]]:
    """Keep the exact newlines and balance two parts by their compact JSON encoding."""
    segments: list[Segment] = []
    for index, line in enumerate(lines):
        preceding = ({"text": "\n"},) if index else ()
        for segment in (*preceding, *line):
            if segments and "record_id" not in segments[-1] and "record_id" not in segment:
                segments[-1] = {"text": segments[-1]["text"] + segment["text"]}
            else:
                segments.append(segment)

    sizes = [
        len(json.dumps(segment, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
        for segment in segments
    ]
    offsets = list(accumulate(sizes))
    cut = min(range(1, len(segments)), key=lambda i: abs(offsets[i - 1] * 2 - offsets[-1]), default=len(segments))
    return segments[:cut], segments[cut:]
