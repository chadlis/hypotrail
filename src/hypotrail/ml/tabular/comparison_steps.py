"""Steps 10 to 12 of the tabular journey (Parity v1 T19b): Models, Variants and Model choice.

Each step's completion is read from the Study's records, never stored: the development `run ml` Attempts, their
Assessments and the Comparisons recorded after the Decision the step follows. A record counts only when a completed
write of the Write journal names it after that Decision, so evidence written before the step it serves is not reused,
and an Assessment counts only for the Study's current revision. The commands each step still needs are the ones `journey advance` runs.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from hypotrail.core import artifacts, canonical, contracts, revisions, write_journal
from hypotrail.core import study as layout
from hypotrail.ml.partitions import DEV
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import assess

BASELINE = "mean_baseline"
LINEAR = "linear"
MODELS = (BASELINE, LINEAR)


@dataclass(frozen=True)
class Fitted:
    """One development fit of a Configuration and, once scored, its Assessment."""

    configuration: str
    attempt_id: str
    observation_set_id: str
    assessment_id: str | None


@dataclass(frozen=True)
class Progress:
    """What a step's records hold and the commands it still needs, with one progress line per command."""

    fitted: dict[str, Fitted]
    commands: list[dict]
    lines: list[str]

    @property
    def complete(self) -> bool:
        return not self.commands


def scorer_id(measure: str) -> str:
    return f"regression_{measure}_v1"


def written_after(journal: Sequence[Mapping], sequence: int) -> dict[str, int]:
    """Each record ID a completed write named after `sequence`, with the Write sequence of that write."""
    found: dict[str, int] = {}
    for position, entry in enumerate(journal, 1):
        if position <= sequence or entry["phase"] != write_journal.END or entry.get("outcome") != write_journal.COMPLETED:
            continue
        for item in entry.get("written", ()):
            found.setdefault(item["id"], position)
    return found


def _configuration(manifest: Mapping) -> str | None:
    configuration = manifest["effective_config"].get("configuration")
    name = configuration.get("id") if isinstance(configuration, Mapping) else None
    return name if isinstance(name, str) else None


def fits(
    study, spec: dict, configurations: Sequence[str], recorded: Mapping[str, int], measure: str, *, partition: str = DEV,
) -> dict[str, Fitted]:
    """The latest development fit of each Configuration among the records written after a Decision, with its Assessment.

    An Assessment counts when it scores that fit with the step's measure for the Study's current revision.
    """
    revision = revisions.identity(spec)
    latest: dict[str, tuple[int, Fitted]] = {}
    for attempt_id in layout.attempt_ids(study):
        if attempt_id not in recorded:
            continue
        manifest = layout.read_manifest(study, attempt_id)
        effective = manifest["effective_config"]
        name = _configuration(manifest)
        if (
            name not in configurations or manifest["operation"] != "execute" or manifest["mode"] != MODE
            or manifest["technical_status"] != "completed" or effective.get("partition") != partition
        ):
            continue
        for ref in layout.observation_set_refs(manifest):
            observation = canonical.loads(artifacts.read_verified(study, ref))
            contracts.validate(observation)
            if observation["provenance"].get("partition") != partition:
                continue
            position = recorded[attempt_id]
            if name not in latest or latest[name][0] < position:
                latest[name] = (position, Fitted(name, attempt_id, observation["observation_set_id"], None))
    scorer = scorer_id(measure)
    found = {}
    for name, (_, fit) in latest.items():
        scored = [
            record for record in layout.assessment_records(study)
            if record["observation_set_id"] == fit.observation_set_id and record["assessment_id"] in recorded
            and record["scorer"]["id"] == scorer and record["study_revision"] == revision
        ]
        scored.sort(key=lambda record: recorded[record["assessment_id"]])
        found[name] = Fitted(name, fit.attempt_id, fit.observation_set_id, scored[-1]["assessment_id"] if scored else None)
    return found


def fit_progress(
    study, spec: dict, configurations: Sequence[str], recorded: Mapping[str, int], measure: str, lines: Mapping[str, Sequence[str]],
    *, partition: str = DEV,
) -> Progress:
    """The fits and Assessments of `configurations` still due, in order: `run ml` then `assess` for each.

    `lines` gives, for each Configuration, the progress line of its `run ml` and of its Assessment.
    """
    fitted = fits(study, spec, configurations, recorded, measure, partition=partition)
    scoring = [f"--scorer={scorer_id(measure)}", f"--references={assess.REFERENCES_ID}"]
    commands, shown = [], []
    for name in configurations:
        fit = fitted.get(name)
        run_line, assess_line = lines[name]
        if fit is None:
            commands.append({"command": "run", "arguments": ["ml", f"--config={name}", f"--partition={partition}"]})
            commands.append({"command": "assess", "arguments": list(scoring)})
            shown += [run_line, assess_line]
        elif fit.assessment_id is None:
            commands.append({"command": "assess", "arguments": [f"--observations={fit.observation_set_id}", *scoring]})
            shown.append(assess_line)
    return Progress(fitted, commands, shown)


def comparisons(study, baseline: str, candidates: Mapping[str, str], recorded: Mapping[str, int]) -> dict[str, str]:
    """The latest Comparison of each candidate Assessment against the reference's, among the records written after a Decision."""
    latest: dict[str, tuple[int, str]] = {}
    by_assessment = {assessment: name for name, assessment in candidates.items()}
    for record in layout.comparison_records(study):
        identifier = record["comparison_id"]
        name = by_assessment.get(record["right_assessment_id"])
        if identifier not in recorded or record["left_assessment_id"] != baseline or name is None or "tabular" not in record:
            continue
        if name not in latest or latest[name][0] < recorded[identifier]:
            latest[name] = (recorded[identifier], identifier)
    return {name: identifier for name, (_, identifier) in latest.items()}


def comparison_commands(baseline: str, candidates: Mapping[str, str], compared: Mapping[str, str]) -> list[dict]:
    """One `compare` per candidate not yet compared with the reference, the reference as Control."""
    return [
        {"command": "compare", "arguments": [f"--control={baseline}", f"--candidate={assessment}"]}
        for name, assessment in candidates.items() if name not in compared
    ]


def as_text(lines: Sequence[str]) -> str:
    """The work's progress text: one line per command, as `journey advance` reads it."""
    return "\n".join(lines)
