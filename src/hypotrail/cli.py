"""Command line entry point: `python -m hypotrail`.

With `--json`, stdout holds exactly one JSON object and human diagnostics go to
stderr. Every error has `code`, `message`, `stage` and `details`.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from hypotrail.core import evaluator
from hypotrail.core.errors import (
    EXIT_OK,
    HypotrailError,
    InvalidInputError,
    coded_error,
)
from hypotrail.core.factors import FACTORS


def _from_run_tool() -> bool:
    return os.environ.get("HYPOTRAIL_RUN_TOOL") == "1"


def _from_deliver_tool() -> bool:
    """A `report` the chat's deliver tool started: the run tool's guard, and the marker only that tool sets."""
    return _from_run_tool() and os.environ.get("HYPOTRAIL_DELIVER_TOOL") == "1"


class _ArgumentParser(argparse.ArgumentParser):
    """An argument error is a Hypotrail error, so `--json` can report it as one."""

    def error(self, message):
        self.print_usage(sys.stderr)
        raise InvalidInputError(
            "INVALID_ARGUMENTS", message, stage="config", details={"command": self.prog}
        )


class _InOrder(argparse.Action):
    """`--words` and `--words-file` append `("text", TEXT)` and `("file", FILE)` to one list, so the texts keep the order they were given in."""

    def __call__(self, parser, namespace, values, option_string=None):
        kind = "file" if option_string == "--words-file" else "text"
        setattr(namespace, self.dest, [*getattr(namespace, self.dest), (kind, values)])


def _read_sequence_value(text: str) -> int:
    """The value of `--read-sequence`: an integer when the text is one, which the rule of the write journal then judges (the library's rule)."""
    from hypotrail.core import write_journal  # imported when a value is given: `--help` loads no more than the standard library

    value = int(text) if re.fullmatch(r"-?[0-9]+", text) else text
    fault = write_journal.read_sequence_fault(value)
    if fault is not None:
        raise argparse.ArgumentTypeError(fault)
    return value


def _add_read_sequence(parser, *, required: bool = False) -> None:
    parser.add_argument(
        "--read-sequence",
        type=_read_sequence_value,
        required=required,
        metavar="N",
        help="the write sequence the author read (`status --json`, `write_sequence`): when the Study was written to since, "
        "the command is refused (STUDY_CHANGED) and writes nothing; "
        + ("required" if required else "not given, the command is not checked"),
    )


def build_parser() -> argparse.ArgumentParser:
    from hypotrail.ml.partitions import DEV

    parser = _ArgumentParser(
        prog="hypotrail",
        description="Small, explicit studies of predictive and agentic systems.",
    )
    parser.add_argument("--evaluator", action="store_true", help="declare an eligible CLI command of the protected ranking evaluator job")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    data = commands.add_parser("data", help="check the public datasets")
    data_commands = data.add_subparsers(dest="data_command", metavar="ACTION")
    verify = data_commands.add_parser(
        "verify", help="check the datasets against data-sources.lock.json"
    )
    verify.add_argument(
        "--workload",
        action="append",
        metavar="NAME",
        help="verify only this Workload (repeatable); default: all",
    )
    verify.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    source = verify.add_mutually_exclusive_group()
    source.add_argument("--build-dir", type=Path, metavar="DIR", help="verify the bytes of one private ranking build; a manifest alone remains declared")
    source.add_argument("--data-file", type=Path, metavar="FILE", help="verify the bytes of the external Auto MPG source; requires --workload auto_mpg")
    verify.add_argument("--json", action="store_true", help="print one JSON object")
    verify.set_defaults(handler=_data_verify)

    fetch = data_commands.add_parser(
        "fetch", help="acquire a Workload's public sources from the URLs of its lock, checked against the lock"
    )
    fetch.add_argument("--lock", required=True, type=Path, metavar="LOCK", help="the data-sources.lock.json to acquire")
    fetch.add_argument(
        "--dest",
        required=True,
        type=Path,
        metavar="DIR",
        help="the Workload directory the files are published in: each source lands at its lock's local_path under it (for example examples/bike_day)",
    )
    fetch.add_argument("--json", action="store_true", help="print one JSON object")
    fetch.set_defaults(handler=_data_fetch)

    init = commands.add_parser("init", help="create a Study for a Workload, or add a revision to a Study (--new-revision)")
    init.add_argument("--workload", metavar="NAME", help="the Workload to study (for example bike_day); required unless --new-revision")
    init.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study folder to create, or to add a revision to")
    init.add_argument(
        "--new-revision",
        action="store_true",
        help="add a StudySpec revision to the existing Study: the Protocol its Workload declares now "
        "(a corrected References set, for example); the Workload is the one the Study names, so --workload is not given",
    )
    init.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    init.add_argument("--build-dir", type=Path, metavar="DIR", help="private build outside Git, required for a ranking Study")
    init.add_argument(
        "--memberships-file", type=Path, metavar="FILE",
        help="private memberships file outside Git, required for a tabular regression Study",
    )
    init.add_argument("--partition", choices=(DEV, evaluator.HELD_OUT), help="ranking Study Partition (default: dev; held_out requires the declared evaluator)")
    init.add_argument(
        "--automation", choices=("until_final_test",),
        help="run a new tabular Journey automatically and stop before opening the final test, also in journey automatic until the person hands the decisions back",
    )
    init.add_argument(
        "--decision-authority", choices=("accompanied", "automatic"),
        help="who takes the Decisions of a new tabular Journey: the person (accompanied) or the agent (automatic: every Decision, the opening of the final test included, through journey automatic; with --automation until_final_test it stops before the final test until the person hands the decisions back)",
    )
    init.add_argument(
        "--guidance-depth", choices=("junior", "senior"), help="how much the chat teaches along a new tabular Journey",
    )
    _add_read_sequence(init)
    init.add_argument("--json", action="store_true", help="print one JSON object")
    init.set_defaults(handler=_init)

    run = commands.add_parser("run", help="run one Configuration as one Attempt of a Study")
    run_commands = run.add_subparsers(dest="run_command", metavar="TRACK")
    run_ml = run_commands.add_parser(
        "ml", help="run a Configuration of the temporal regression Track (for example seasonal_7, ridge_v1)"
    )
    run_ml.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the Attempt in")
    run_ml.add_argument("--config", required=True, metavar="NAME", help="the declared Configuration to run")
    run_ml.add_argument("--partition", required=True, metavar="NAME", help="the Partition to predict (for example dev)")
    run_ml.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same request returns the recorded Attempt, "
        "with another request it is refused (REQUEST_CONFLICT)",
    )
    run_ml.add_argument("--retry-of", metavar="ATTEMPT_ID", help="the earlier Attempt this new Attempt is made after, on purpose")
    run_ml.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    _add_read_sequence(run_ml)
    run_ml.add_argument("--json", action="store_true", help="print one JSON object")
    run_ml.set_defaults(handler=_run_ml)

    run_agent = run_commands.add_parser(
        "agent",
        help="run a Configuration of the tool-using agent Track: the scenarios (scripted_fixture) or a Partition against a model (llm_live, opt-in, paid)",
    )
    run_agent.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the Attempt in")
    run_agent.add_argument(
        "--mode",
        required=True,
        choices=["scripted_fixture", "llm_live"],
        help="scripted_fixture runs the Workload's scenarios with Inspect's mock model; llm_live runs one Partition against an explicit Anthropic model "
        "(needs --partition, --repeats and --model, and HYPOTRAIL_ANTHROPIC_API_KEY)",
    )
    run_agent.add_argument("--config", required=True, metavar="NAME", help="the declared Configuration to run (one the Workload declares)")
    run_agent.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same request returns the recorded Attempt, "
        "with another request it is refused (REQUEST_CONFLICT)",
    )
    run_agent.add_argument("--partition", metavar="NAME", help="llm_live only: the Partition to run, dev or public_check")
    run_agent.add_argument("--repeats", type=int, metavar="N", help="llm_live only: Repeats per Case, an integer from 1 to 3")
    run_agent.add_argument("--model", metavar="MODEL", help="llm_live only: the explicit model identifier, as anthropic/<model>; no default")
    run_agent.add_argument(
        "--cases",
        action="append",
        metavar="CASE_ID",
        help="llm_live only: a Case of the Partition (repeatable; default: every Case of the Partition)",
    )
    run_agent.add_argument(
        "--episode-cost-limit-usd",
        type=float,
        metavar="USD",
        help="llm_live only, with --price-list: the cost limit of each Episode in USD, enforced by Inspect's per-sample cost_limit "
        "(an Episode stopped by it is failed with the Reason cost_limit)",
    )
    run_agent.add_argument(
        "--price-list",
        type=Path,
        metavar="FILE",
        help='llm_live only, with --episode-cost-limit-usd: the prices of the model, {"source": {"url": ..., "read_on": "YYYY-MM-DD"}, '
        '"models": {MODEL: {"input", "output", "input_cache_write", "input_cache_read"}}} in USD per million tokens',
    )
    run_agent.add_argument("--retry-of", metavar="ATTEMPT_ID", help="the earlier Attempt this new Attempt is made after, on purpose")
    run_agent.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    _add_read_sequence(run_agent)
    run_agent.add_argument("--json", action="store_true", help="print one JSON object")
    run_agent.set_defaults(handler=_run_agent)

    import_ = commands.add_parser("import", help="adopt outputs produced elsewhere as an Import Attempt of a Study")
    import_commands = import_.add_subparsers(dest="import_command", metavar="TRACK")
    import_ml = import_commands.add_parser(
        "ml", help="import complete observations of a temporal regression or ranking Study from a CSV"
    )
    import_ml.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the Import in")
    import_ml.add_argument("--source", required=True, type=Path, metavar="CSV", help="the predictions file (UTF-8 CSV), kept as it is")
    import_ml.add_argument("--mapping", required=True, type=Path, metavar="MAPPING", help="JSON: which columns are row_id and y_pred, and the dataset digest")
    import_ml.add_argument("--population", required=True, type=Path, metavar="FILE", help='JSON {"item_ids": [...]}: the Items the file must hold, all of one Partition')
    import_ml.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same request returns the recorded Import, "
        "with another request it is refused (REQUEST_CONFLICT)",
    )
    import_ml.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    _add_read_sequence(import_ml)
    import_ml.add_argument("--json", action="store_true", help="print one JSON object")
    import_ml.set_defaults(handler=_import_ml)

    import_agent = import_commands.add_parser(
        "agent", help="import agent answers produced elsewhere, as JSON Lines, into a Study of the tool-using agent Track"
    )
    import_agent.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the Import in")
    import_agent.add_argument("--source", required=True, type=Path, metavar="SOURCE",
        help="the answers file (JSON Lines, UTF-8) or an Inspect log (.eval, needs Inspect), kept as it is",
    )
    import_agent.add_argument(
        "--population",
        required=True,
        type=Path,
        metavar="FILE",
        help='JSON {"episodes": [{"case_id", "repeat"}, ...]}: the Episodes the file must hold, all Cases of one Partition',
    )
    import_agent.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same request returns the recorded Import, "
        "with another request it is refused (REQUEST_CONFLICT)",
    )
    import_agent.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    _add_read_sequence(import_agent)
    import_agent.add_argument("--json", action="store_true", help="print one JSON object")
    import_agent.set_defaults(handler=_import_agent)

    assess = commands.add_parser("assess", help="apply one registered Scorer to one kept Observation set")
    assess.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study that keeps the Observation set")
    assess.add_argument("--observations", required=True, metavar="OBSERVATION_SET_ID", help="the Observation set to score")
    assess.add_argument(
        "--scorer", required=True, metavar="SCORER_ID", help="a registered Scorer (regression_mae_v1, regression_rmse_v1, chinook_contract_v1)"
    )
    assess.add_argument("--references", required=True, metavar="REFERENCES_ID", help="the References set of the Study to score against")
    assess.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag); read only for an Assessment of public_check Items, to freeze the Workload's digests",
    )
    _add_read_sequence(assess)
    assess.add_argument("--json", action="store_true", help="print one JSON object")
    assess.set_defaults(handler=_assess)

    compare = commands.add_parser("compare", help="compare two Assessments of a Study as Control and Candidate")
    compare.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study that keeps the Assessments")
    compare.add_argument("--control", required=True, metavar="ASSESSMENT_ID", help="the Assessment measured against (the Control)")
    compare.add_argument("--candidate", required=True, metavar="ASSESSMENT_ID", help="the Assessment measured (the Candidate)")
    compare.add_argument(
        "--factor",
        choices=FACTORS,
        default=None,
        help="the factor that is intentionally different between the two sides of an agent Comparison (default: configuration)",
    )
    compare.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag); read only for a Comparison of public_check Items, to freeze the Workload's digests",
    )
    _add_read_sequence(compare)
    compare.add_argument("--json", action="store_true", help="print one JSON object")
    compare.set_defaults(handler=_compare)

    status = commands.add_parser("status", help="show the local state of a Study: its Attempts and their artifacts (read only)")
    status.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to inspect")
    status.add_argument(
        "--since",
        type=_read_sequence_value,
        metavar="N",
        help="a write sequence, judged as --read-sequence is: the object also holds `writes_since`, the write-journal entries after it; "
        "a value above the Study's is refused (WRITE_SEQUENCE_AHEAD)",
    )
    status.add_argument("--json", action="store_true", help="print one JSON object")
    status.set_defaults(handler=_status)

    numbers = commands.add_parser("numbers", help="trace the numbers in English text to a Study's reads")
    number_commands = numbers.add_subparsers(dest="number_command", required=True)
    check_numbers = number_commands.add_parser("check", help="report numbers that have no source at the precision shown (read only)")
    check_numbers.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to read")
    check_numbers.add_argument("--text", required=True, metavar="FILE|-", help="UTF-8 text to check, or - for standard input")
    check_numbers.add_argument("--user-text", type=Path, metavar="FILE", help="UTF-8 text from the person whose numbers can also be repeated")
    check_numbers.add_argument(
        "--user-text-stdin", action="store_true",
        help="with --text=- and without --user-text, read a UTF-8 JSON object with text and user_text strings",
    )
    check_numbers.add_argument("--json", action="store_true", help="print one JSON object")
    check_numbers.set_defaults(handler=_check_numbers, number_check_parser=check_numbers)

    figures = commands.add_parser(
        "figures",
        help="show, for each Comparison of a Study, its paired deltas with the bins and the five numbers of a box computed from them (read only)",
    )
    figures.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to read")
    figures.add_argument("--json", action="store_true", help="print one JSON object")
    figures.set_defaults(handler=_figures)

    profile = commands.add_parser(
        "profile",
        help="show the data profile of a Bike Study's train Items: the target over time with the Partition band, one distribution per column, "
        "the association matrix of the columns and the target against each allowed feature (read only)",
    )
    profile.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to read")
    profile.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag); "
        "the Workload gives the names, the marks and the band, the Study's own data every value",
    )
    profile.add_argument("--json", action="store_true", help="print one JSON object")
    profile.set_defaults(handler=_profile)

    explore = commands.add_parser("explore", help="record a development analysis of a tabular Study")
    explore.add_argument("--study", required=True, type=Path, metavar="DIR")
    explore.add_argument("--analysis", required=True, metavar="NAME")
    explore.add_argument("--column", metavar="C", help="the feature or time column for distribution or mean_by")
    explore.add_argument("--request-id", required=True, metavar="ID")
    _add_read_sequence(explore, required=True)
    explore.add_argument("--json", action="store_true", help="print one JSON object")
    explore.set_defaults(handler=_explore)

    journey = commands.add_parser("journey", help="read the accompanied journey of a tabular Study")
    journey.add_argument("--study", type=Path, metavar="DIR", help="the Study to read")
    journey.add_argument("--part", choices=("pause", "cards", "path", "glossary", "whatif", "preparation-quality", "data-card", "step-card", "data", "evidence", "delivery-file", "audit", "all"), default="all")
    journey.add_argument("--receipt", metavar="SHA256", help="read the file named by a verified completed delivery receipt")
    journey.add_argument("--file-name", metavar="NAME", help="the exact file name in the delivery receipt")
    journey.add_argument("--quality-part", choices=("first", "second"))
    journey.add_argument("--at-sequence", type=_read_sequence_value, metavar="N")
    journey.add_argument("--step", default="current", metavar="ID|current")
    journey.add_argument("--value", metavar="ID")
    journey.add_argument("--since", type=_read_sequence_value, metavar="N")
    journey.add_argument("--opening-history", action="store_true", help="include the recorded final-test opening and later Study changes with --part all")
    journey.add_argument("--delegation", action="store_true", help="show whether the offered default can be delegated")
    journey.add_argument("--lang", choices=("en",), default="en")
    journey.add_argument("--json", action="store_true", help="print one JSON object")
    journey.set_defaults(handler=_journey, journey_parser=journey)

    journey_commands = journey.add_subparsers(dest="journey_command")
    journey_answer = journey_commands.add_parser("answer", help="record the person's reply to the current journey pause")
    journey_answer.add_argument("--study", type=Path, nargs="?", metavar="DIR")
    journey_answer.add_argument("--pause", nargs="?", metavar="ID")
    journey_answer.add_argument("--option", nargs="?", metavar="ID")
    journey_answer.add_argument("--value", nargs="?", const="", metavar="ID")
    journey_answer.add_argument("--words", nargs="?", const="", action="append", default=[], metavar="TEXT")
    journey_answer.add_argument("--channel", nargs="?", metavar="C")
    journey_answer.add_argument("--delegated", action="store_true", help="adopt the offered default with the person's relayed words")
    journey_answer.add_argument(
        "--restatement", nargs="?", const="", metavar="TEXT",
        help="the guide's restatement, shown to the person, for a value the read marks restatement_by guide",
    )
    journey_answer.add_argument(
        "--moment-message", nargs="?", const="", metavar="TEXT",
        help="at the prediction moment: the person's message that restates the moment, as they typed it",
    )
    journey_answer.add_argument("--read-sequence", nargs="?", metavar="N")
    journey_answer.add_argument("--request-id", nargs="?", metavar="ID")
    journey_answer.add_argument("--json", action="store_true", help="print one JSON object")
    journey_answer.set_defaults(handler=_journey_answer)

    journey_advance = journey_commands.add_parser("advance", help="run the journey's planned commands up to the next pause")
    journey_advance.add_argument("--study", required=True, type=Path, metavar="DIR")
    _add_read_sequence(journey_advance, required=True)
    journey_advance.add_argument("--request-id", required=True, metavar="ID")
    journey_advance.add_argument("--json", action="store_true", help="print one JSON object")
    journey_advance.set_defaults(handler=_journey_advance)

    journey_automatic = journey_commands.add_parser(
        "automatic",
        help="take the journey's Decisions with the engine's defaults, up to the next stop, while the decision authority in force is automatic",
    )
    journey_automatic.add_argument("--study", required=True, type=Path, metavar="DIR")
    _add_read_sequence(journey_automatic, required=True)
    journey_automatic.add_argument("--json", action="store_true", help="print one JSON object")
    journey_automatic.set_defaults(handler=_journey_automatic)

    lesson = commands.add_parser(
        "lesson",
        help="show the cards the Study's Track serves, one per kind of step the Study holds a record of: what the step is and how to read it (read only)",
    )
    lesson_source = lesson.add_mutually_exclusive_group()
    lesson_source.add_argument("--study", type=Path, metavar="DIR", help="the Study to read")
    lesson_source.add_argument("--track", choices=("temporal_regression", "tool_using_agent"), help="read the Track's pack without a Study")
    lesson.add_argument("action", nargs="?", choices=("check",), help="check a pack without opening a Study")
    lesson.add_argument("pack_dir", nargs="?", type=Path, metavar="PACK_DIR", help="the pack directory for lesson check")
    lesson.add_argument("--kept", type=Path, metavar="DIR", help="kept status and figures reads for lesson check")
    lesson.add_argument("--json", action="store_true", help="print one JSON object")
    lesson.set_defaults(handler=_lesson, lesson_parser=lesson)

    review = commands.add_parser("review", help="bring an aggregate ranking verdict to the Study for owner review")
    review_commands = review.add_subparsers(dest="review_command", required=True)
    review_import = review_commands.add_parser("import", help="keep an aggregate ranking review receipt as a citable Study artifact")
    review_import.add_argument("--study", required=True, type=Path, metavar="DIR", help="the ordinary ranking Study to record the receipt in")
    review_import.add_argument("--receipt", required=True, type=Path, metavar="FILE", help="the aggregate JSON receipt from the evaluator")
    _add_read_sequence(review_import, required=True)
    review_import.add_argument("--json", action="store_true", help="print one JSON object")
    review_import.set_defaults(handler=_review_import)

    decide = commands.add_parser(
        "decide", help="record one decision in a Study: the question it answers, the option chosen, its author and the ids it cites"
    )
    decide.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the decision in")
    decide.add_argument("--question", required=True, metavar="TEXT", help="the question the decision answers (free text, not empty)")
    decide.add_argument("--option", required=True, metavar="TEXT", help="the option chosen (free text, not empty)")
    decide.add_argument("--author", required=True, choices=["human", "proxy"], help="who decides: a human, or a proxy answering by rule")
    decide.add_argument("--source", metavar="TEXT", help="a declared source of the decision, for either author")
    decide.add_argument(
        "--artifact",
        required=True,
        action="append",
        metavar="ID",
        help="the id of a record of the Study the decision concerns (repeatable, at least one): an Attempt, Observation set, Assessment, "
        "Comparison, Study artifact, revision, freeze record, Exposure entry or decision",
    )
    decide.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same decision returns the recorded decision, "
        "with another decision it is refused (REQUEST_CONFLICT)",
    )
    _add_read_sequence(decide, required=True)
    decide.add_argument(
        "--question-id", metavar="ID", help="the id of the pending question answered (`status --json`); given with --option-id"
    )
    decide.add_argument("--option-id", metavar="ID", help="the id of the option chosen among the pending question's options; given with --question-id")
    decide.add_argument(
        "--words-file",
        dest="words",
        action=_InOrder,
        default=[],
        metavar="FILE",
        help="a file that holds one text of the person's own words, whole and as typed (repeatable, kept in the order given); needs --author human",
    )
    decide.add_argument(
        "--words", dest="words", action=_InOrder, default=[], metavar="TEXT", help="one text of the person's own words (repeatable, kept in the order given)"
    )
    decide.add_argument(
        "--channel",
        choices=["panel", "choice", "chat_relayed", "file_relayed", "chat_choice"],
        help="how the words reached the caller, as the caller declares it: chat_relayed when words are given without it; "
        "choice records the text of --option-id and takes no text; file_relayed, words the caller read from a file, needs --source",
    )
    decide.add_argument("--by", metavar="LABEL", help="a declared label of who gave the words, recorded as given")
    decide.add_argument("--json", action="store_true", help="print one JSON object")
    decide.set_defaults(handler=_decide)

    deviation = commands.add_parser(
        "deviation",
        help="record one Declared deviation in a Study: one known limit on what results of the Study show, declared in the Study because its records "
        "cannot establish it (for example an owner review of References still pending), with what is declared, its author and the ids of the "
        "Study's records it cites; or the withdrawal of an earlier one",
    )
    deviation.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to record the Declared deviation in")
    deviation.add_argument("--text", required=True, metavar="TEXT", help="what is declared (free text, not empty)")
    deviation.add_argument("--author", required=True, choices=["human", "proxy"], help="who declares: a human, or a proxy answering by rule")
    deviation.add_argument("--source", metavar="TEXT", help="a declared source of the Declared deviation, for either author")
    deviation.add_argument(
        "--artifact",
        required=True,
        action="append",
        metavar="ID",
        help="the id of a record of the Study the Declared deviation cites (repeatable, at least one): Attempts and References sets "
        "for a declaration, or the one Declared deviation it withdraws",
    )
    deviation.add_argument(
        "--request-id",
        required=True,
        metavar="ID",
        help="names the request: the same ID with the same Declared deviation returns the recorded one, "
        "with another request it is refused (REQUEST_CONFLICT)",
    )
    _add_read_sequence(deviation, required=True)
    deviation.add_argument("--json", action="store_true", help="print one JSON object")
    deviation.set_defaults(handler=_deviation)

    recover = commands.add_parser(
        "recover",
        help="record an Attempt left running by a writer that is gone as interrupted (nothing is resubmitted)",
    )
    recover.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study holding the Attempt")
    recover.add_argument("--attempt", required=True, metavar="ATTEMPT_ID", help="the running Attempt to record as interrupted")
    _add_read_sequence(recover)
    recover.add_argument("--words-stdin", action="store_true", help=argparse.SUPPRESS)
    recover.add_argument("--json", action="store_true", help="print one JSON object")
    recover.set_defaults(handler=_recover)

    report = commands.add_parser(
        "report",
        help="render one self-contained HTML page for a Study, from its records and, for a Bike Study, its data profile (a page that shows public_check Items is an Exposure)",
    )
    report.add_argument("--study", required=True, type=Path, metavar="DIR", help="the Study to report")
    delivery = report.add_mutually_exclusive_group()
    delivery.add_argument("--lesson", action="store_true", help="write the accompanied Journey lesson")
    delivery.add_argument("--handoff", action="store_true", help="write the accompanied Journey handoff pack")
    delivery.add_argument("--notebook", action="store_true",
                          help="write the accompanied Journey's Study notebook, a Marimo file (--out FILE.py), at any step; an edited copy is kept beside it")
    delivery.add_argument("--workbench", action="store_true",
                          help="write the accompanied Journey's workbench, a Marimo file (--out FILE.py) replaying the recorded development predictions; "
                          "an edited copy is kept beside it")
    report.add_argument("--out", required=True, type=Path, metavar="FILE", help="the page to write (an existing file is replaced; not inside the Study)")
    report.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag); read for a Bike Study's data profile, "
        "and when the page shows public_check Items, to freeze the Workload's digests",
    )
    _add_read_sequence(report)
    report.add_argument("--json", action="store_true", help="print one JSON object")
    report.set_defaults(handler=_report_command)

    spike = commands.add_parser("spike", help="feasibility spike entry points")
    spike_commands = spike.add_subparsers(dest="spike_command", metavar="ACTION")
    live = spike_commands.add_parser(
        "live",
        help="opt-in, paid: run the spike task against a real Anthropic model "
        "(at most 2 Episodes on dev Cases)",
    )
    live.add_argument(
        "--config",
        required=True,
        metavar="NAME",
        help="the declared Configuration to run, one per invocation (chinook: plain or verify)",
    )
    live.add_argument("--model", help="explicit model identifier, as anthropic/<model>; no default")
    live.add_argument(
        "--case",
        action="append",
        metavar="CASE_ID",
        help="a dev Case (repeatable; default: D03 and D05)",
    )
    live.add_argument("--repeats", type=int, default=1, help="Repeats per Case (default 1)")
    live.add_argument(
        "--examples-dir",
        type=Path,
        metavar="DIR",
        help="directory holding the Workloads (default: the source checkout's examples/ when it holds a Workload; any other install gives this flag)",
    )
    live.add_argument("--out", type=Path, required=True, metavar="DIR", help="empty output directory")
    live.add_argument("--json", action="store_true", help="print one JSON object")
    live.set_defaults(handler=_spike_live)
    return parser


def _emit(payload: dict, as_json: bool, human: str) -> None:
    print(json.dumps(payload, indent=2) if as_json else human)


def _emit_run_tool_write(args, payload: dict, human: str, *, details_line: str | None = None) -> None:
    """Attach the current panel line to a successful writer's chat receipt."""
    # Journey advance children share the writer guard and get their own pause in the parent.
    if args.json and _from_run_tool() and os.environ.get("HYPOTRAIL_RUN_TOOL_RECEIPT") == "1":
        try:
            pause = _advance_view(args.study).get("pause") or {}
            panel_line = pause.get("panel_line")
        except Exception:
            # An unavailable pause does not change the outcome of the completed write.
            panel_line = None
        payload = {**payload, "panel_line": panel_line, "details_line": details_line}
    _emit(payload, args.json, human)


def _run_details_line(configuration, request_id, observation_set_id) -> str:
    return f"Configuration {configuration} · request {request_id} · Observation set {observation_set_id or 'none'}"


def _data_verify(args) -> int:
    from hypotrail.core import data

    if args.data_file is not None and args.workload != ["auto_mpg"]:
        raise InvalidInputError("DATA_FILE_NEEDS_AUTO_MPG", "--data-file requires exactly one --workload auto_mpg", stage="config")
    examples = data.resolve_examples_dir(args.examples_dir)
    if args.data_file is not None:
        reports = [data.verify_auto_mpg(examples, args.data_file)]
    elif args.build_dir is None:
        reports = data.verify_workloads(examples, args.workload)
    else:
        from hypotrail.ml import ranking_study

        if args.workload is None or len(args.workload) != 1:
            raise InvalidInputError("RANKING_BUILD_NEEDS_WORKLOAD", "--build-dir needs exactly one --workload", stage="config")
        reports = ranking_study.verify(examples, args.workload[0], args.build_dir)
    lines = [
        f"{r['workload']}: {r['dataset_id']} verified "
        f"({r['file']}, sha256 {r['sha256'][:12]}..., licence {r['license']})"
        if r["status"] == "verified"
        else f"{r['workload']}: {r['dataset_id']} declared by its data manifest "
        f"(sha256 {r['sha256'][:12]}..., {r['size_bytes']} bytes, as of {r['as_of']}, licence {r['license']}; no data file opened)"
        for r in reports
    ]
    _emit({"ok": True, "datasets": reports}, args.json, "\n".join(lines))
    return EXIT_OK


def _data_fetch(args) -> int:
    from hypotrail.core import fetch

    reports = fetch.fetch(args.lock, args.dest)
    lines = []
    for r in reports:
        lines.append(f"{r['dataset_id']}: {r['file']} {r['status']} (sha256 {r['sha256'][:12]}..., checked against the lock)")
        lines.append(f"  notice {r['notice']['file'] or '(none)'}: {r['notice']['status']}")
    _emit({"ok": True, "sources": reports}, args.json, "\n".join(lines))
    return EXIT_OK


def _init(args) -> int:
    from hypotrail.core import data, study_write
    from hypotrail.core.study import declared_track

    if (args.partition == evaluator.HELD_OUT) != evaluator.inside() or (args.partition is not None and args.new_revision):
        raise evaluator.refusal("study")
    chosen = args.decision_authority is not None or args.guidance_depth is not None
    # The flags given that only a new tabular Study takes, named in their refusal.
    given = " and ".join(flag for flag, value in (
        ("--automation", args.automation), ("--decision-authority", args.decision_authority), ("--guidance-depth", args.guidance_depth),
    ) if value is not None)
    if args.new_revision:
        if given:
            raise study_write.invalid_arguments(f"Give {given} when creating a tabular Study.", study_write.INIT)
        if args.memberships_file is not None:
            raise study_write.invalid_arguments("--memberships-file applies only when creating a tabular Study.", study_write.INIT)
        return _new_revision(args)
    if args.read_sequence is not None:
        raise InvalidInputError(
            "INVALID_ARGUMENTS",
            "--read-sequence is for --new-revision: a Study that is created has no write sequence to read",
            stage="config",
            details={"command": "hypotrail init"},
        )
    if args.workload is None:
        raise InvalidInputError(
            "INVALID_ARGUMENTS",
            "init needs --workload NAME to create a Study (or --new-revision to add a revision to an existing one)",
            stage="config",
            details={"command": "hypotrail init"},
        )
    examples = data.resolve_examples_dir(args.examples_dir)
    track = declared_track(Path(examples) / args.workload)
    if given and track != "tabular_regression":
        raise study_write.invalid_arguments(f"Give {given} for a tabular regression Study.", study_write.INIT)
    if args.automation is not None and args.decision_authority == "accompanied":
        raise study_write.invalid_arguments(
            "--automation until_final_test is the automatic decision authority: do not give --decision-authority accompanied.", study_write.INIT,
        )
    through_final_test = args.decision_authority == "automatic" and args.automation is None
    if args.decision_authority == "automatic":
        args.automation = "until_final_test"  # init runs the same automation; journey automatic then goes past the final test
    build = {}
    if args.partition is not None:
        if track != "ranking":
            raise evaluator.refusal("study")
        build["partition"] = args.partition
    if args.build_dir is not None:
        if track != "ranking":
            raise InvalidInputError("RANKING_BUILD_UNSUPPORTED", "--build-dir is for ranking Workloads", stage="config")
        build["build_dir"] = args.build_dir
    if track == "tabular_regression":
        from hypotrail.ml.tabular import study as tabular

        axes = {
            "decision_authority": "automatic" if args.automation is not None else "accompanied", "guidance_depth": args.guidance_depth,
        } if chosen else None
        spec = tabular.init_study(args.workload, args.study, examples, args.memberships_file, automation=args.automation, axes=axes,
                                  through_final_test=through_final_test)
        human = (
            f"Study created in {args.study}: Workload {spec['workload']}, "
            f"protocol {spec['protocol_digest'][:12]}..., study_id {spec['study_id']}"
        )
        automation = _automatic_journey(args.study) if args.automation is not None else {}
        if automation:
            status = automation["automation"]
            if status["stopped_at"] is not None:
                human += f"\nAutomatic Journey stopped at {status['stopped_at']}."
            if "error" in status:
                human += f"\n{status['error']['message']}"
        _emit({"ok": True, "study": spec, **automation}, args.json, human)
        return EXIT_OK
    if args.memberships_file is not None:
        raise study_write.invalid_arguments("--memberships-file is for tabular regression Workloads.", study_write.INIT)
    if track == "tool_using_agent":
        from hypotrail.agentic import study
    else:
        from hypotrail.ml import study

    spec = study.init_study(args.workload, args.study, examples, **build)
    references = _references_id(spec)
    if evaluator.inside():
        _emit({"ok": True, "references_id": references}, args.json, "Protected ranking Study created.")
        return EXIT_OK
    human = (
        f"Study created in {args.study}: Workload {spec['workload']}, "
        f"protocol {spec['protocol_digest'][:12]}..., study_id {spec['study_id']}, references_id {references}"
    )
    _emit({"ok": True, "study": spec, "references_id": references}, args.json, human)
    return EXIT_OK


def _references_id(spec: dict) -> str:
    """The ID of the References set a StudySpec revision holds: the value `assess --references` takes."""
    return next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"]["role"] == "references")


def _observation_set_note(observation_set_id) -> str:
    """What the line of an Attempt writer ends with: the Observation set ID that `assess --observations` takes, or that there is none."""
    return "; no Observation set" if observation_set_id is None else f"; Observation set {observation_set_id}"


def _new_revision(args) -> int:
    from hypotrail.core import revisions
    from hypotrail.core import study as layout

    if args.workload is not None:
        raise InvalidInputError(
            "INVALID_ARGUMENTS",
            "--new-revision takes the Workload the Study names: do not give --workload",
            stage="config",
            details={"command": "hypotrail init", "workload": args.workload},
        )
    previous = layout.read_spec(args.study)
    domain = previous["domain"]
    if layout.tabular_workload_ref(previous) is not None:
        layout.require_domain(previous, "regression", "init --new-revision")
    build = {}
    if args.build_dir is not None:
        if domain != "ranking":
            raise InvalidInputError("RANKING_BUILD_UNSUPPORTED", "--build-dir is for ranking Workloads", stage="config")
        build["build_dir"] = args.build_dir
    if domain == "agentic":
        from hypotrail.agentic import study
    else:
        from hypotrail.ml import study

    spec = study.new_revision(args.study, args.examples_dir, read_sequence=args.read_sequence, **build)
    references = _references_id(spec)
    human = (
        f"Study {args.study} is at revision {revisions.revision_number(spec)}: Workload {spec['workload']}, "
        f"protocol {spec['protocol_digest'][:12]}..., study_id {spec['study_id']}, references_id {references}"
    )
    _emit({"ok": True, "study": spec, "references_id": references}, args.json, human)
    return EXIT_OK


def _run_ml(args) -> int:
    from hypotrail.core import attempts
    from hypotrail.ml import run

    manifest, replayed = run.run_ml(
        args.study,
        args.config,
        args.partition,
        args.request_id,
        retry_of=args.retry_of,
        examples_dir=args.examples_dir,
        read_sequence=args.read_sequence,
        run_tool=_from_run_tool(),
    )
    observation_set_id = attempts.observation_set_id(args.study, manifest)
    counts = manifest.get("item_counts")
    human = (
        f"Attempt {manifest['attempt_id']} {manifest['technical_status']}"
        + (f" ({counts['produced']} Items produced, {counts['failed']} failed, {counts['missing']} missing)" if counts else "")
        + (" (recorded earlier: nothing was recomputed)" if replayed else "")
        + _observation_set_note(observation_set_id)
    )
    _emit_run_tool_write(
        args, {"ok": True, "replayed": replayed, "attempt": manifest, "observation_set_id": observation_set_id}, human,
        details_line=_run_details_line(args.config, args.request_id, observation_set_id),
    )
    return EXIT_OK


def _run_agent(args) -> int:
    from hypotrail.agentic import run
    from hypotrail.core import attempts

    try:
        manifest, replayed, warnings = run.run_agent(
            args.study,
            mode=args.mode,
            config=args.config,
            request_id=args.request_id,
            partition=args.partition,
            repeats=args.repeats,
            model=args.model,
            cases=args.cases,
            retry_of=args.retry_of,
            examples_dir=args.examples_dir,
            read_sequence=args.read_sequence,
            episode_cost_limit_usd=args.episode_cost_limit_usd,
            price_list=args.price_list,
        )
    except HypotrailError as error:  # a refusal, or an Attempt that failed (then the Study was scanned and `details.warnings` holds what it found)
        _print_warnings(error.details.get("warnings", []))
        raise
    observation_set_id = attempts.observation_set_id(args.study, manifest)
    counts = manifest.get("item_counts")
    human = (
        f"Attempt {manifest['attempt_id']} {manifest['technical_status']} (Mode {manifest['mode']})"
        f" (model {manifest['effective_config']['model']}, served_model {manifest['effective_config']['served_model']})"  # both, as recorded
        + (f" ({counts['produced']} Episodes produced, {counts['failed']} failed, {counts['missing']} missing)" if counts else "")
        + (" (recorded earlier: nothing was run again)" if replayed else "")
        + _observation_set_note(observation_set_id)
    )
    _print_warnings(warnings)
    _emit_run_tool_write(
        args, {"ok": True, "replayed": replayed, "attempt": manifest, "observation_set_id": observation_set_id, "warnings": warnings}, human,
        details_line=_run_details_line(args.config, args.request_id, observation_set_id),
    )
    return EXIT_OK


def _import_ml(args) -> int:
    from hypotrail.core import attempts, scorers
    from hypotrail.ml import imports

    manifest, replayed = imports.import_ml(
        args.study, args.source, args.mapping, args.population, args.request_id, examples_dir=args.examples_dir, read_sequence=args.read_sequence
    )
    observation_set = attempts.read_observation_set(args.study, manifest)
    observation_set_id = observation_set["observation_set_id"] if observation_set is not None else None
    if evaluator.inside():
        _emit({"ok": True, "observation_set_id": observation_set_id}, args.json, "Protected ranking Import recorded.")
        return EXIT_OK
    counts = manifest["item_counts"]
    human = (
        f"Import {manifest['attempt_id']} {manifest['technical_status']} "
        f"({counts['produced']} Items produced, Mode {manifest['mode']})"
        + (" (recorded earlier: nothing was read again)" if replayed else "")
        + _observation_set_note(observation_set_id)
    )
    reply = {"ok": True, "replayed": replayed, "attempt": manifest, "observation_set_id": observation_set_id}
    if observation_set is not None and observation_set["domain"] == scorers.RANKING:
        reply["dataset_sha256"] = manifest["effective_config"]["input_digests"]["dataset"]
    _emit(reply, args.json, human)
    return EXIT_OK


def _import_agent(args) -> int:
    from hypotrail.agentic import imports
    from hypotrail.core import attempts

    manifest, replayed = imports.import_agent(
        args.study, args.source, args.population, args.request_id, examples_dir=args.examples_dir, read_sequence=args.read_sequence
    )
    observation_set_id = attempts.observation_set_id(args.study, manifest)
    counts = manifest["item_counts"]
    human = (
        f"Import {manifest['attempt_id']} {manifest['technical_status']} "
        f"({counts['produced']} Episodes produced, {counts['failed']} failed, {counts['missing']} missing; Mode {manifest['mode']})"
        + (" (recorded earlier: nothing was read again)" if replayed else "")
        + _observation_set_note(observation_set_id)
    )
    _emit({"ok": True, "replayed": replayed, "attempt": manifest, "observation_set_id": observation_set_id}, args.json, human)
    return EXIT_OK


def _rescoring_note(record: dict) -> str:
    """What the human line adds when the Assessment follows an earlier one that differs from it."""
    rescoring = record.get("rescoring")
    if rescoring is None:
        return ""
    return (
        f"; rescoring of Assessment {rescoring['earlier_assessment_id']}: cause {rescoring['cause']}, "
        f"{len(rescoring['changed_items'])} Criteria changed"
    )


def _assess(args) -> int:
    from hypotrail.core import scorers

    scorer = scorers.REGISTRY.get(args.scorer) if isinstance(args.scorer, str) else None
    if not evaluator.inside() and scorer is not None and scorer.domain == scorers.AGENTIC:
        return _assess_agent(args)
    from hypotrail.ml import assess

    notes = []
    record = assess.assess(
        args.study, args.observations, args.scorer, args.references, examples_dir=args.examples_dir, read_sequence=args.read_sequence, notes=notes, run_tool=_from_run_tool()
    )
    if evaluator.inside():
        from hypotrail.report import ranking

        _emit({"ok": True, "assessment": ranking.assessment(record)}, args.json, "Protected ranking Assessment recorded.")
        return EXIT_OK
    for note in notes:
        print(note, file=sys.stderr)
    counts, metric = record["counts"], record["metrics"][0]
    value = "no value" if metric["value"] is None else f"{metric['value']:.6g} {metric['unit']}"
    human = (
        f"Assessment {record['assessment_id']}: {metric['id']} {value} over {counts['scored']} of "
        f"{counts['expected']} expected Items ({counts['unscored']} unscored, {counts['errored']} errored)" + _rescoring_note(record)
    )
    _emit_run_tool_write(args, {"ok": True, "assessment": record}, human)
    return EXIT_OK


def _assess_agent(args) -> int:
    from hypotrail.agentic import assess

    record = assess.assess(
        args.study, args.observations, args.scorer, args.references, examples_dir=args.examples_dir, read_sequence=args.read_sequence, run_tool=_from_run_tool()
    )
    counts = record["counts"]
    quality, share = record["metrics"]

    def shown(rate):
        return "no value" if rate["value"] is None else f"{rate['value']:.3g}"

    human = (
        f"Assessment {record['assessment_id']}: primary Criterion {record['primary_criterion']}: {counts['correct']} correct of {counts['expected']} expected Episodes "
        f"({counts['scored']} scored, {counts['unscored']} unscored, {counts['errored']} errored); {quality['id']} {shown(quality)}, {share['id']} {shown(share)}" + _rescoring_note(record)
    )
    _emit_run_tool_write(args, {"ok": True, "assessment": record}, human)
    return EXIT_OK


def _live_basis(examples_dir):
    """What `compare` and `report` hand the core to freeze a Workload on an Exposure: the Study's Track reads it, the core imports no Track.

    It reads nothing itself: the core calls it with the spec it read under the writer lock.
    """

    def basis(spec: dict) -> dict:
        if spec["domain"] == "agentic":
            from hypotrail.agentic import study as track
        else:
            from hypotrail.ml import study as track
        return track.live_basis(examples_dir)(spec)

    return basis


def _profile_read(examples_dir):
    """What `report` hands the page of a regression Study to draw: the Track's `profile` read, or the code of what stopped it.

    The page never fails because of the profile, so any failure is handed over as its code, a refusal as its own.
    """

    def read(study) -> dict:
        try:
            from hypotrail.ml import profile

            return {"ok": True, **profile.profile(study, examples_dir)}
        except Exception as error:
            return {"ok": False, "code": coded_error(error).code}

    return read


def _compare(args) -> int:
    from hypotrail.core import agent_comparison, comparison, intervals

    def tabular_compare(study, spec, control, candidate):
        from hypotrail.ml.tabular.comparison import prepare_comparison

        return prepare_comparison(study, spec, control, candidate)

    record = comparison.compare(
        args.study, args.control, args.candidate, args.factor, live_basis=_live_basis(args.examples_dir),
        read_sequence=args.read_sequence, run_tool=_from_run_tool(), tabular_compare=tabular_compare,
    )
    if evaluator.inside():
        from hypotrail.report import ranking

        _emit({"ok": True, "comparison": ranking.comparison(record)}, args.json, "Protected ranking Comparison recorded.")
        return EXIT_OK
    delta, coverage = record["delta"], record["coverage"]
    value = "no value" if delta["value"] is None else f"{delta['value']:+.6g} {delta['unit']}"
    if delta.get("reason"):
        value += f" ({delta['reason']})"
    interval = record.get("interval") or {}
    if interval.get("lower") is not None:
        units = {"case": "Cases", "item": "Items", "group": "groups", "entity": "entities"}[interval["unit"]]
        value += f", {interval['level']:g} interval [{interval['lower']:+.6g}, {interval['upper']:+.6g}] over {interval['units']} {units}"
        if interval["block_length"] is not None:
            value += f" in blocks of {interval['block_length']} days"
    ranking = interval.get("unit") == intervals.ENTITY
    if ranking:
        if interval["lower"] is None:
            value += ", interval unavailable"
        value += f", {interval['usable_resamples']}/{interval['resamples']} usable draws, {interval['omitted_dates']} date omissions"
    direction = "better" if ranking or record.get("primary_criterion") else "worse"
    unit = "paired Episodes" if record.get("primary_criterion") else "paired Items"
    status = record["comparability"]["status"]
    deviations = [w["code"] for w in record["warnings"] if w["code"] in comparison.DEVIATIONS + agent_comparison.DEVIATIONS]
    if deviations:
        status += f", with warning {', '.join(deviations)}"
    human = (
        f"Comparison {record['comparison_id']} ({status}): delta {delta['metric']} {value} "
        f"(Candidate minus Control; positive means the Candidate is {direction}) over {coverage['paired']} of {coverage['expected']} {unit}"
    )
    if "settings" in record:
        states = [entry["state"] for entry in record["settings"]["keys"]]
        human += "; settings: " + ", ".join(f"{states.count(state)} {state}" for state in agent_comparison.SETTING_STATES)
    _print_warnings(record["warnings"])
    _emit_run_tool_write(args, {"ok": True, "comparison": record}, human)
    return EXIT_OK


def _report_command(args) -> int:
    from hypotrail.report import command

    if args.lesson or args.handoff or args.notebook or args.workbench:
        from hypotrail.core import artifacts, audit, canonical, decisions, write_journal
        from hypotrail.core import study as layout
        from hypotrail.ml.tabular import final_test, journey
        from hypotrail.report import handoff, lesson, notebook

        kind = "handoff" if args.handoff else "notebook" if args.notebook else "workbench" if args.workbench else "lesson"
        parts = {"journey": "all", "evidence": "evidence", **({"data": "data"} if kind == "notebook" else {}),
                 **({"whatif": "whatif"} if kind == "workbench" else {})}

        def after_recorded_opening() -> bool:
            # The journey's own opening, never a legacy public_check Attempt that only has_opened_before counts.
            return (_from_deliver_tool() and kind in command.CHAT_DELIVERABLES
                    and final_test.recorded_opening(write_journal.entries(args.study)) is not None)

        def read_parts(spec):
            workload = layout.tabular_workload_ref(spec)
            if workload is None:
                raise InvalidInputError("UNSUPPORTED_CAPABILITY", "This Study's Track does not serve a journey.", stage="report")
            opened = final_test.has_opened_before(args.study)
            if opened and _from_run_tool() and not after_recorded_opening():
                raise InvalidInputError("PUBLIC_CHECK_REFUSED", "The run tool cannot report on final-test evidence.", stage="report")
            reads = {name: journey.read(args.study, spec, workload, part=part, since=None, language="en")
                     for name, part in parts.items()}
            if args.handoff:
                reads["decisions"] = {"write_sequence": write_journal.write_sequence(args.study),
                                      "decisions": decisions.history(args.study)}
            else:
                reads["journey"]["lesson_opened"] = opened
            if kind in ("lesson", "notebook"):
                # The Decisions chapter's read, checked against the Write sequence with the others.
                reads["audit"] = audit.read(args.study, rows=reads["journey"]["steps"]["list"])
            return reads

        def basis(spec):
            workload = canonical.loads(artifacts.read_verified(args.study, layout.tabular_workload_ref(spec)))
            return final_test.freeze_basis(args.study, workload)(spec)

        renderers = {
            "handoff": handoff.render,
            "lesson": lambda reads: lesson.render(reads["journey"], journey.lesson_catalog(), reads["audit"]),
            "notebook": lambda reads: notebook.render_notebook(reads["journey"], journey.lesson_catalog(), reads["data"], reads["audit"]),
            "workbench": lambda reads: notebook.render_workbench(reads["journey"], reads["whatif"].get("whatif"), journey.lesson_catalog()),
        }
        result = command.publish_delivery(
            args.study, args.out, read_sequence=args.read_sequence, kind=kind, read=read_parts,
            render_delivery=renderers[kind], live_basis=basis, run_tool=_from_run_tool(),
            deliver_after_opening=after_recorded_opening(),
        )
        names = {"handoff": "Handoff pack", "lesson": "Lesson", "notebook": "Study notebook", "workbench": "Workbench"}
        human = f"{names[kind]} written to {result['out']}"
        if result.get("kept_edits"):
            human += f"; your edited copy is kept at {result['kept_edits']}"
        _emit_run_tool_write(args, {"ok": True, "report": result}, human)
        return EXIT_OK

    result = command.report(
        args.study, args.out, live_basis=_live_basis(args.examples_dir), read_sequence=args.read_sequence, profile=_profile_read(args.examples_dir), run_tool=_from_run_tool()
    )
    if evaluator.inside():
        _emit({"ok": True, "report": result}, args.json, "Protected ranking aggregate report written.")
        return EXIT_OK
    recorded = result["exposure"]
    human = f"Report written to {result['out']}" + (f" (an Exposure: journal entry {recorded['entry_id']})" if recorded["recorded"] else " (no public_check Item shown: no Exposure recorded)")
    _emit_run_tool_write(args, {"ok": True, "report": result}, human)
    return EXIT_OK


def _review_import(args) -> int:
    from hypotrail.core import ranking_reviews

    review = ranking_reviews.import_receipt(args.study, args.receipt, read_sequence=args.read_sequence)
    _emit({"ok": True, "review": review}, args.json, f"Ranking review {review['artifact_id']}: {review['option']}")
    return EXIT_OK


def _status(args) -> int:
    from hypotrail.core import state

    report = state.status(args.study, since=args.since)
    lines = [f"Study {report['study']['study_id']} ({report['study']['workload']}); a writer is {'active' if report['writer_alive'] else 'not active'}"]
    exposures = report["exposures"]
    lines.append(
        f"  {exposures['recorded_in_this_study']} Exposures recorded in this Study; any earlier exposure to public_check is {exposures['earlier_exposure']}"
        + (f"; marked check_informed: {len(report['check_informed'])}" if report["check_informed"] else "")
    )
    if report["decisions"]:
        outdated = sum(1 for decision in report["decisions"] if not decision["applies"])
        lines.append(f"Decisions: {len(report['decisions'])} recorded, {outdated} no longer {'applies' if outdated == 1 else 'apply'}")
    for attempt in report["attempts"]:
        lines.append(
            f"  {attempt['attempt_id']} {attempt['technical_status']} request {attempt['request_id']}, "
            f"{len(attempt['artifacts'])} artifacts"
            + (" (no live writer: `recover` can record it as interrupted)" if attempt["recoverable"] else "")
        )
    if args.since is not None:
        writes = report["writes_since"]
        lines.append(f"{len(writes)} write-journal {'entry' if len(writes) == 1 else 'entries'} after {args.since}, up to {report['write_sequence']}:")
        for position, entry in enumerate(writes, args.since + 1):
            lines.append(f"  {position} {entry['phase']} {entry['command']}" + (f" ({entry['outcome']})" if "outcome" in entry else ""))
    _emit({"ok": True, **report}, args.json, "\n".join(lines))
    return EXIT_OK


def _number_evidence(study, revision):
    from hypotrail.core import attempts, comparison, figures, numtrace
    from hypotrail.core import study as layout

    # Read the same aggregate records that status lists without probing its lock or walking its Attempt artifacts.
    development = set()
    for attempt_id in layout.attempt_ids(study):
        observation_set = attempts.read_observation_set(study, layout.read_manifest(study, attempt_id))
        if observation_set and observation_set.get("provenance", {}).get("partition") == comparison.DEV:
            development.add(observation_set["observation_set_id"])

    results = {}
    eligible = set()
    for assessment in layout.assessment_records(study):
        if assessment["observation_set_id"] not in development or (assessment.get("study_revision") or {}).get("revision") != revision:
            continue
        record_id = assessment["assessment_id"]
        eligible.add(record_id)
        counts = {key: {"n_rows": value} for key, value in assessment["counts"].items()}
        results[f"assessment.{record_id}"] = numtrace.evidence_result(record_id, {"counts": counts})
        for metric in assessment["metrics"]:
            if metric["status"] == "scored":
                metric_id = metric["id"]
                results[f"assessment.{record_id}.{metric_id}"] = numtrace.evidence_result(record_id, {
                    "metric": metric_id, "unit": metric["unit"], "value": metric["value"], "n_rows": metric["denominator"],
                })

    for record in layout.comparison_records(study):
        if not set(record["roles"].values()) <= eligible:
            continue
        record_id = record["comparison_id"]
        for delta in (record["delta"], *record.get("secondary_deltas", ())):
            metric_id = delta["metric"]
            results[f"comparison.{record_id}.{metric_id}"] = numtrace.evidence_result(record_id, {
                "metric": metric_id, "unit": delta["unit"], "delta": delta["value"],
            })
        aggregates = {"coverage": {key: {"n_rows": value} for key, value in record["coverage"].items()}}
        if interval := record.get("interval"):
            aggregates["interval"] = {
                "delta_lower": interval["lower"], "delta_upper": interval["upper"], "level": interval["level"], "n_rows": interval.get("units"),
            }
        figure = figures.entry(study, record)
        if figure["unavailable"] is None:
            aggregates["delta_quartiles"] = figure["quartiles"]
            aggregates["delta_histogram"] = [
                {"low": bucket["low"], "high": bucket["high"], "n_rows": bucket["count"]} for bucket in figure["histogram"]
            ]
        results[f"comparison.{record_id}"] = numtrace.evidence_result(record_id, aggregates)
    return results


def _check_numbers(args) -> int:
    from hypotrail.core import canonical, numtrace, study

    spec = study.read_spec(args.study)
    evaluator.refuse_protected(spec, stage="numbers_check")
    if args.user_text_stdin:
        if args.text != "-" or args.user_text is not None:
            args.number_check_parser.error("Use --user-text-stdin with --text=- and without --user-text.")
        try:
            texts = canonical.loads(sys.stdin.buffer.read())
        except InvalidInputError:
            texts = None
        if (
            not isinstance(texts, dict)
            or set(texts) != {"text", "user_text"}
            or not all(isinstance(value, str) for value in texts.values())
        ):
            args.number_check_parser.error("Give one JSON object with string text and user_text fields on standard input.")
        text, user_text = texts["text"], texts["user_text"]
    else:
        text = sys.stdin.read() if args.text == "-" else Path(args.text).read_text(encoding="utf-8")
        user_text = args.user_text.read_text(encoding="utf-8") if args.user_text else ""
    results = _number_evidence(args.study, spec["revision"])
    findings = numtrace.findings(text, results, user_text=user_text)
    clean = not findings
    human = "Every number is traceable." if clean else "\n".join(finding["message"] for finding in findings)
    _emit({"ok": True, "clean": clean, "findings": findings}, args.json, human)
    return EXIT_OK


def _figures(args) -> int:
    from hypotrail.core import figures

    report = figures.read(args.study)
    lines = []
    for entry in report["comparisons"]:
        if entry["unavailable"] is None:
            numbers = ", ".join(f"{name} {value:.6g}" for name, value in entry["quartiles"].items())
            lines.append(f"{entry['comparison_id']}: {len(entry['paired_deltas'])} pairs, {numbers}")
        else:
            lines.append(f"{entry['comparison_id']}: no figures ({entry['unavailable']})")
    _emit({"ok": True, **report}, args.json, "\n".join(lines) or "no Comparison in this Study")
    return EXIT_OK


def _profile(args) -> int:
    from hypotrail.ml import profile

    read = profile.profile(args.study, args.examples_dir)
    _emit({"ok": True, **read}, args.json, "\n".join(_profile_lines(read)))
    return EXIT_OK


def _explore(args) -> int:
    from hypotrail.ml.tabular.explore import explore

    receipt, replayed = explore(
        args.study, args.analysis, args.column, request_id=args.request_id, read_sequence=args.read_sequence,
    )
    _emit_run_tool_write(args, {"ok": True, "exploration": receipt, "replayed": replayed}, f"Exploration {receipt['exploration_id']}")
    return EXIT_OK


def _journey(args) -> int:
    from hypotrail.core import study as layout
    from hypotrail.core import write_journal
    from hypotrail.ml.tabular import journey

    if args.study is None:
        args.journey_parser.error("the following arguments are required: --study")
    spec = layout.read_spec(args.study)
    evaluator.refuse_protected(spec, stage="journey")
    workload = layout.tabular_workload_ref(spec)
    if workload is None:
        raise InvalidInputError(
            "UNSUPPORTED_CAPABILITY",
            "`journey` reads the accompanied journey of a tabular Study",
            stage="study",
            details={"command": "journey", "study_domain": spec["domain"]},
        )
    if args.part == "audit":
        # The writes in order, read from the journal and the Decisions only: no lock, no write, no look.
        from hypotrail.core import audit

        if args.value is not None or args.step != "current" or args.opening_history or args.delegation or any(
            value is not None for value in (args.receipt, args.file_name, args.quality_part, args.at_sequence)
        ):
            args.journey_parser.error("Read the audit with --part audit, and --since to start after a write.")
        # The steps of the journey say which Decisions still apply to it (`step_applies`). The audit reads the journal and the Decisions
        # only: where the steps cannot be read, it says null rather than refusing.
        try:
            steps = journey.read(args.study, spec, workload, part="pause", since=None, language="en")["steps"]["list"]
        except HypotrailError:
            steps = None
        read = audit.read(args.study, args.since, steps)
        _emit({"ok": True, "schema_version": "journey/1", "language": args.lang, **read}, args.json, audit.text(read))
        return EXIT_OK
    if args.opening_history and args.part != "all":
        args.journey_parser.error("Read opening history with --part all.")
    if args.delegation and args.part not in ("pause", "all"):
        args.journey_parser.error("Read delegation with --part pause or all.")
    if args.part == "delivery-file":
        from hypotrail.core import deliverables

        if not args.json or not args.receipt or not args.file_name or any(
            value is not None for value in (args.value, args.since, args.quality_part, args.at_sequence)
        ) or args.step != "current":
            args.journey_parser.error("Read a delivery file with --receipt, --file-name and --json.")
        file = deliverables.open_file(args.study, args.receipt, args.file_name)
        _emit({"ok": True, "file": file}, True, "")
        return EXIT_OK
    if args.receipt is not None or args.file_name is not None:
        args.journey_parser.error("Select --part delivery-file to read a file by its receipt.")
    quality_read = args.part == journey.PREPARATION_QUALITY_PART
    card_read = args.part == journey.DATA_CARD_PART
    if quality_read:
        if args.quality_part is None or args.at_sequence is None or args.since is not None or args.step != "current" or args.value is not None:
            args.journey_parser.error("Read one Preparation Quality part at the pause sequence.")
    elif card_read or args.part == journey.STEP_CARD_PART:
        if args.quality_part is not None or args.at_sequence is None or args.since is not None or args.step != "current" or args.value is not None:
            args.journey_parser.error(f"Read the {'data' if card_read else 'step'} card at the pause sequence.")
    elif args.quality_part is not None or args.at_sequence is not None:
        args.journey_parser.error("Select --part preparation-quality, data-card or step-card to read a fold.")
    picked = None
    prefetched = None
    selected_from = None
    marked_preparation = False
    named_pause = args.part == "pause" and args.step in (
        "discover_data", "train_eda", *_TYPED_PROPOSALS, *_CHOICE_STEPS,
    )
    if named_pause and args.step == "success_criterion":
        from hypotrail.core import decisions

        # A standalone criterion review can be requested before an error measure has been adopted.
        named_pause = bool(decisions.history(args.study, question_id="journey:error_metric"))
    if named_pause:
        review = None
        if args.step in ("preprocessing", "model_variant") and journey.argument_error(args.step, args.value, part="pause") is None:
            # Validate explicit review evidence before looking through the rest of the Study.
            review = journey.read(
                args.study, spec, workload, part="pause", since=args.since, language=args.lang,
                step=args.step, delegation=args.delegation and args.value is None,
            )
            if args.value is None:
                prefetched = review
        active = journey.read(
            args.study, spec, workload, part="pause", since=args.since, language=args.lang,
            delegation=args.delegation and args.value is None,
        )
        active_pause = active["pause"] or {}
        # A guided Preparation preview can inspect other evidence. An automatic review cites the proxy Decision.
        historical_review = (
            args.step == "preprocessing"
            and review is not None
            and not active_pause.get("automatic_review")
            and (review["pause"] or {}).get("cited_ids") != active_pause.get("cited_ids")
        )
        if active_pause.get("id") == args.step and not historical_review:
            args.step = "current"
            prefetched = active if args.value is None else None
    if args.part == "pause" and args.step == "current" and args.value is not None:
        named = journey.argument_error(args.step, args.value, part=args.part) is not None
        # The waiting pause supplies the offer. An invalid selection never enters the selected-value read.
        current_read = active if named_pause else journey.read(
            args.study, spec, workload, part="pause", since=args.since if named else None, language=args.lang,
            step="current", value=None,
            quality_part=None, at_sequence=None,
        )
        selected_from = current_read
        waiting = current_read["pause"] or {}
        offered = [option["id"] for option in waiting.get("choice_options") or ()]
        shown = (waiting.get("value") or {}).get("id")
        if waiting.get("automatic_review"):
            if args.value not in offered and not (waiting.get("choice_max") and args.value.startswith("variants:")):
                args.journey_parser.error("That value is not offered at this pause")
            picked = args.step = waiting["id"]
            marked_preparation = picked == "preprocessing"
        elif not named:
            if waiting.get("id") != "success_criterion" or args.value not in offered:
                args.journey_parser.error("This pause has no choice value")
        elif waiting.get("id") in ("error_metric", "preprocessing") and waiting.get("kind") == "decision" and shown == args.value:
            prefetched = current_read
            args.value = None
        else:
            if not offered or waiting.get("kind") not in ("choice", "decision"):
                args.journey_parser.error("This pause has no choice value")
            # A pause with `choice_max` offers parts that compose one value; its own step checks the composed set.
            if args.value not in offered and not (waiting.get("choice_max") and args.value.startswith("variants:")):
                args.journey_parser.error("That value is not offered at this pause")
            picked = args.step = waiting["id"]
    whole_choice = None
    if args.part == "all" and args.value is not None:
        # The panel's read once the chat picked a value at the waiting choice: it serves the pause of that pick.
        waiting = {} if args.step != "current" else journey.read(
            args.study, spec, workload, part="pause", since=None, language=args.lang, step="current", value=None,
            quality_part=None, at_sequence=None,
        )["pause"] or {}
        if (
            waiting.get("kind") != "choice" or waiting.get("id") not in journey.WHOLE_READ_CHOICES
            or waiting.get("automatic_review") or waiting.get("choice_max")
        ):
            args.journey_parser.error("This pause has no choice value")
        if args.value not in [option["id"] for option in waiting.get("choice_options") or ()]:
            args.journey_parser.error("That value is not offered at this pause")
        whole_choice = waiting["id"]
    if error := journey.argument_error(args.step, args.value, part=args.part):
        args.journey_parser.error(error)
    if args.part in ("data", "evidence", "whatif") and not args.json:
        args.journey_parser.error("The data, evidence and whatif parts are read with --json.")
    read = prefetched if prefetched is not None else journey.read(
        args.study, spec, workload, part=args.part, since=args.since, language=args.lang,
        step=args.step, value=args.value, quality_part=args.quality_part, at_sequence=args.at_sequence,
        opening_history=args.opening_history, marked_preparation=marked_preparation,
        **({"delegation": True} if args.delegation else {}),
    )
    if args.part in ("data", "evidence", "whatif"):
        # The panel's views of the registered values (#306): a JSON object, never a chat answer.
        print(json.dumps({"ok": True, **read}, ensure_ascii=False, separators=(",", ":")))
        return EXIT_OK
    if quality_read or card_read or args.part == journey.STEP_CARD_PART:
        if args.json:
            print(json.dumps({"ok": True, **read}, ensure_ascii=False, separators=(",", ":")))
        else:
            print("".join(segment["text"] for segment in read["segments"]))
        return EXIT_OK
    pause = read["pause"] or {}
    if selected_from is not None and read["write_sequence"] != selected_from["write_sequence"]:
        sequence = selected_from["write_sequence"]
        current, writes = write_journal.since(args.study, sequence)
        raise write_journal.study_changed(sequence, current, writes)
    if picked is not None and (pause.get("id"), pause.get("kind")) != (picked, "decision"):
        # The step read with the value does not propose it (a choice whose comparisons are still pending): nothing takes the value.
        args.journey_parser.error("This pause has no choice value")
    if picked is not None and selected_from is not None:
        pause["position"] = selected_from["pause"]["position"]
        steps = selected_from["steps"]
        read["steps"] = {**steps, "list": [row for row in steps["list"] if row["step"] == picked]}
    if args.step == "current" and args.value is not None and (pause.get("id"), pause.get("kind")) != (whole_choice or "success_criterion", "decision"):
        args.journey_parser.error("This pause has no choice value")
    if args.step in ("structural_eda", "train_eda", "model_choice", "conclusion") and not pause:
        args.journey_parser.error("That step is unavailable in this journey")
    payload = {"ok": True, **read}
    if args.json and picked is not None and selected_from is not None:
        print(json.dumps(payload, separators=(",", ":")))
    elif args.json and args.part == "pause" and args.step in ("current", "structural_eda", "train_eda", "model_choice", "conclusion") and read["steps"]["total"] > 1:
        steps = read["steps"]
        current = (steps["current"] or {}).get("step")
        pause_kind = pause.get("kind")
        if pause.get("id") == "train_eda":
            current = "train_eda"
        if current == "train_eda" or (current, pause_kind) in {
            ("success_criterion", "choice"), ("success_criterion", "decision"), ("preprocessing", "decision"),
        }:
            # Leave room for the full explanation within the chat read's byte limit.
            payload["steps"] = {**steps, "list": [row for row in steps["list"] if row["step"] == current]}
        elif current is None and pause_kind == "complete":
            # A finished journey has no current step: the chat's read keeps no row, the path read has every row.
            payload["steps"] = {**steps, "list": []}
        elif current in {"models", "model_variant", "model_choice", "final_test", "conclusion"}:
            # The chat's read keeps the current step's row; the path read has every row.
            payload["steps"] = {**steps, "list": [row for row in steps["list"] if row["step"] == current]}
        elif current in {"discover_data", "prediction_time", "feature_availability", "structural_eda", "preprocessing"} or (
            current, pause_kind
        ) in {("error_metric", "decision"), ("split", "decision")}:
            payload["steps"] = {**steps, "list": [row for row in steps["list"] if row["state"] != "upcoming"]}
        encoded = json.dumps(payload, separators=(",", ":"))
        if current == "split" and pause and len(encoded.encode("utf-8")) >= 6000:
            digest = []
            for segment in pause["digest"]:
                if digest and digest[-1].keys() == segment.keys() == {"text"}:
                    digest[-1] = {"text": digest[-1]["text"] + segment["text"]}
                else:
                    digest.append(segment)
            pause["digest"] = digest
            encoded = json.dumps(payload, separators=(",", ":"))
        print(encoded)
    else:
        _emit(payload, args.json, read["steps"]["recap"])
    return EXIT_OK


_TYPED_PROPOSALS = {
    "prediction_time": ("declared",),
    "feature_availability": ('keep:[]', 'keep:["acceleration"]'),
    "split": ("declared",),
    "error_metric": ("mae", "rmse"),
    "preprocessing": ("draft", "default"),
    "model_variant": ('variants:["ridge_nested_cv","ebm"]', 'variants:["ridge_nested_cv"]'),
    "final_test": ("open",),
}


def _typed_proposal(step: str, option_id: str | None) -> bool:
    """Whether an adopted value id is one the step's Decision pause may record; the read checks a composed variant set."""
    if step == "model_variant" and isinstance(option_id, str) and option_id.startswith("variants:"):
        return True
    return option_id in _TYPED_PROPOSALS.get(step, ())


# Steps whose pause is a free choice: the person picks a value, then adopts its proposal (`--value`).
_CHOICE_STEPS = ("success_criterion", "model_choice", "conclusion")
# The Variants picker is a choice when only the tuned ridge is drafted (D-620, lifted by owner decision "A").
_PICKED_STEPS = (*_CHOICE_STEPS, "model_variant")
_RESTATEMENT_LIMIT = 2000


# The quote pairs a restated moment may be wrapped in, opening then closing, and the whitespace around it; the chat tool
# (`clients/vscode/src/journey-tools.ts`) trims with the same sets.
_QUOTE_PAIRS = ('""', "''", "\u201c\u201d", "\u2018\u2019", "\u00ab\u00bb")
_SPACES = " \t\r\n\u00a0"


def _restated_moment(message: str) -> str:
    """The moment a person restated: their whole message, without the whitespace around it and at most one matched pair
    of quotes that wraps all of it (a quote of that pair inside the message keeps it whole)."""
    moment = message.strip(_SPACES)
    pair = next((pair for pair in _QUOTE_PAIRS if len(moment) >= 2 and moment[0] == pair[0] and moment[-1] == pair[1]), None)
    if pair is not None and not set(pair) & set(moment[1:-1]):
        moment = moment[1:-1].strip(_SPACES)
    return moment


def _journey_answer(args) -> int:
    from hypotrail.core import decisions, journey as guide, requests
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import journey

    if args.study is None:
        raise InvalidInputError("STUDY_NOT_FOUND", "Give the Study to answer with --study.", stage="study")
    spec = layout.read_spec(args.study)
    evaluator.refuse_protected(spec, stage="journey")
    if layout.tabular_workload_ref(spec) is None:
        raise InvalidInputError("NO_JOURNEY", "This Study's Track does not serve a journey.", stage="journey")
    invalid = InvalidInputError(
        "ARGUMENTS_NOT_VALID", "Give a valid pause, option, channel, Write sequence and request ID.", stage="config",
    )
    if (
        not all((args.pause, args.option, args.channel, args.request_id, args.read_sequence))
        or not args.request_id.strip()
        or args.value == ""
        or (args.restatement is not None and (not args.restatement.strip() or len(args.restatement) > _RESTATEMENT_LIMIT))
        or re.fullmatch(r"-?[0-9]+", args.read_sequence) is None
        or args.channel not in (decisions.CHAT_CHOICE, decisions.CHAT_RELAYED)
        or bool(args.words) != (args.channel == decisions.CHAT_RELAYED)
        or any(not text for text in args.words)
        or sum(len(text) for text in args.words) > 16000
    ):
        raise invalid
    try:
        read_sequence = int(args.read_sequence)
    except ValueError:
        raise invalid from None
    if read_sequence < 0:
        raise invalid
    if args.pause in decisions.AXES:
        return _journey_axis_answer(args, read_sequence, invalid)
    if args.delegated and (args.pause in guide.PERSON_ONLY_STEPS or args.option != "adopt"
                           or args.channel != decisions.CHAT_RELAYED or not any(text.strip() for text in args.words)
                           or args.value is not None or args.restatement is not None):
        raise _advance_refusal("DELEGATION_REFUSED", "Delegate an offered default in your own words. Model choice, final test and conclusion stay yours.")

    if args.moment_message is not None and (
        args.pause != "prediction_time" or args.restatement is None
        or _restated_moment(args.moment_message) != args.restatement
    ):
        raise InvalidInputError(
            "RESTATEMENT_NOT_ACCEPTED",
            "A restated moment is the person's whole message, as they typed it: give it, and the same moment as restatement.",
            stage="journey",
        )
    if args.moment_message is not None and any(
        _restated_moment(text) == _restated_moment(args.moment_message) for text in args.words
    ):
        # The adoption answers the closed question asked after the moment was shown back: it is another message.
        raise InvalidInputError(
            "RESTATEMENT_NOT_ACCEPTED",
            "A typed adoption is the person's answer to the closed question, not their moment message again.",
            stage="journey",
        )

    def read_pause(*, step="current", value=None, **proof):
        current = layout.read_spec(args.study)
        evaluator.refuse_protected(current, stage="journey")
        return journey.read(
            args.study, current, layout.tabular_workload_ref(current), part="pause", since=None, language="en",
            step=step, value=value, **proof,
        )

    before = {}  # the steps as the writer read them under the lock, before a new Decision

    def prepare(recorded):
        question_id = f"journey:{args.pause}"
        option_id = args.option
        if recorded is not None and recorded.get("source") in guide.AUTOMATION_ANSWER_SOURCES:
            if args.delegated:
                raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["source"])
            history = decisions.history(args.study, question_id=question_id)
            proxy = next((row for row in history if row["decision_id"] in recorded["cited_ids"]
                          and row.get("source") == guide.AUTOMATION_SOURCE), None)
            return _automatic_review_answer(args, read_pause, proxy, recorded)
        if recorded is None:
            current_read = read_pause()
            before["steps"] = current_read["steps"]["list"]
            pause = current_read["pause"]
            if any(row.get("holds") for row in current_read["steps"]["list"]):
                raise _advance_refusal("PAUSE_NOT_WAITING", "This pause is no longer waiting. Read the Study again.")
            pending = (current_read.get("automation") or {}).get("to_review", ())
            if args.delegated:
                selection = _automatic_choice(args.study, spec, pause) if (
                    not pending and pause is not None and pause["id"] == args.pause and guide.can_delegate(pause)
                ) else None
                if selection is None:
                    raise _advance_refusal("DELEGATION_REFUSED", "This pause does not offer a default to delegate.")
                question = selection["question"]
                if isinstance(question, list):
                    question = "".join(segment["text"] for segment in question)
                return {
                    "question": question, "option": selection["option"], "author": "human",
                    "source": guide.DELEGATED_SOURCE, "cited_ids": sorted(set(selection["cited_ids"])),
                    "question_id": question_id, "option_id": selection["option_id"],
                    "words": {"texts": args.words, "channel": args.channel, "by": None, "authenticated": False},
                }
            if pending:
                identifier = pending[0]["decision_id"]
                proxy = next((row for row in decisions.history(args.study, question_id=question_id)
                              if row["decision_id"] == identifier), None)
                return _automatic_review_answer(args, read_pause, proxy, review_pause=pause)
            criterion = None
            if (
                args.pause == "success_criterion" and args.option == "adopt" and args.value is not None
                and (pause is None or pause["id"] != args.pause)
            ):
                named = read_pause(step=args.pause)
                criterion = named.get("revisable_criterion")
                if criterion is not None:
                    pause = named["pause"]
            if pause is None:
                raise InvalidInputError("PAUSE_NOT_WAITING", "This pause is no longer waiting. Read the Study again.", stage="journey")
            selection = None
            if pause["id"] == args.pause and args.option == "adopt":
                if pause["id"] in _TYPED_PROPOSALS and pause["kind"] != "choice":
                    offered = (pause.get("value") or {}).get("id")
                    selected = args.value if args.value is not None else offered
                    if selected is not None:
                        selection = _verified_journey_proposal(pause, selected, read_pause)
                elif args.value is not None:
                    selection = _criterion_reply(pause, args.value, read_pause)
            if criterion is not None and (selection is None or selection["option_id"] == criterion):
                raise InvalidInputError(
                    "PAUSE_NOT_WAITING", "Choose a different offered success criterion to revise it.", stage="journey",
                )
            if selection is None:
                option = guide.answer_option(pause, args.pause, args.option, args.value)
                question, citations = pause["question"], pause["cited_ids"]
                label = option
            else:
                question, option, citations = (selection[key] for key in ("question", "option", "cited_ids"))
                option_id = selection["option_id"]
                label = selection.get("label", option)
            guided = selection is not None and selection.get("restatement_by") == "guide"
            # The prediction moment changes no computation: the person's own moment, proposed back verbatim, is recorded
            # as the option text (spec v2 §4.2: "At the prediction moment after "Change something": the person's restated
            # moment").
            moment = selection is not None and not guided and args.moment_message is not None
            if guided and args.restatement is None:
                raise InvalidInputError(
                    "RESTATEMENT_REQUIRED", "This value has no fixed restatement: give the guide's, as shown to the person.",
                    stage="journey",
                )
            if not guided and not moment and args.restatement is not None:
                raise InvalidInputError(
                    "RESTATEMENT_NOT_ACCEPTED", "This answer records the engine's own restatement: give none.", stage="journey",
                )
            if moment:
                question = f"{args.restatement}\n\n{question.rsplit(chr(10) * 2, 1)[-1]}"
                option = args.restatement
            if guided:
                # Owner decision "A" (chadlis/hypotrail#75, comment 7282959254): the guide's sentence, verbatim.
                question = f"{args.restatement}\n\n{question}"
                if pause["id"] == "conclusion":
                    option = args.restatement  # the conclusion's text (spec v2 §4.2), as for the verdicts without one
        else:
            if args.delegated:
                if recorded.get("source") != guide.DELEGATED_SOURCE or recorded["question_id"] != question_id:
                    raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["source", "question_id"])
                return {**{key: recorded.get(key) for key in decisions.IDENTITY_FIELDS},
                        "words": {"texts": args.words, "channel": args.channel, "by": None, "authenticated": False}}
            option_id = _replayed_journey_option(args, recorded)
            if option_id is None:
                raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["option_id"])
            question, option, citations = (recorded[key] for key in ("question", "option", "cited_ids"))
            label = guide.adoption_label() if args.option == "adopt" else option
            if args.restatement is not None:
                question = f'{args.restatement}\n\n{question.rsplit(chr(10) * 2, 1)[-1]}'
                if args.pause in ("conclusion", "prediction_time"):
                    option = args.restatement
            guided = args.restatement is not None and args.pause != "prediction_time"
        return {
            "question": question, "option": option, "author": "human",
            "source": decisions.GUIDE_RESTATEMENT_SOURCE if guided else None, "cited_ids": sorted(set(citations)),
            "question_id": question_id, "option_id": option_id,
            # A pick records the picked label, never the option's text (spec v2 §4.2): at the conclusion that text is the
            # engine's or the guide's, not the person's words.
            "words": {"texts": args.words or [label], "channel": args.channel, "by": None, "authenticated": False},
        }

    record, replayed = decisions.decide(
        args.study, author="human", request_id=args.request_id, read_sequence=read_sequence, prepare_answer=prepare,
        agent=_declared_agent(),
    )
    view = read_pause()
    step_id = record["question_id"].removeprefix("journey:")
    step_name = next((row["name"] for row in view["steps"]["list"] if row["step"] == step_id), None)
    if step_name is None:
        step_name = journey.step_name(step_id)
    pause = view["pause"]
    if step_id == "success_criterion":
        card = journey.recorded_criterion(args.study, step_name, record)
    elif step_id in _TYPED_PROPOSALS or step_id in ("model_choice", "conclusion"):
        card = journey.recorded_proposal(args.study, step_name, record)
    else:
        card = guide.recorded_action(step_name, record)
    if pause is None:
        then, panel_line = (view["steps"]["current"] or {}).get("work"), None
    else:
        then, panel_line = pause["then"], pause["panel_line"]
    gone = None
    if record.get("source") == guide.AUTOMATION_CHANGE_SOURCE and "steps" in before:
        gone = _no_longer_apply(args.study, spec, before["steps"], view["steps"]["list"])
    _emit(
        {"ok": True, "recorded": card, "decision": record, "replayed": replayed,
         "write_sequence": view["write_sequence"], "pause": pause,
         "then": then, "panel_line": panel_line, **({"no_longer_apply": gone} if gone else {})},
        args.json, "\n".join([card, *([gone["line"], gone["redo"]] if gone else [])]),
    )
    return EXIT_OK


NO_LONGER_APPLY_LINE = "After this change, these no longer apply: {steps}. The earlier Decisions and results stay recorded, marked as no longer applying."
REDO_AUTOMATIC_LINE = "Ask to continue and the engine's defaults redo them, under the automatic decision authority."
REDO_ACCOMPANIED_LINE = "Continue the journey to redo them: each comes back at its own step."
FINAL_TEST_STAYS_LINE = "The final test was opened once and is not opened again: what depends on it is not redone."


def _no_longer_apply(study, spec, before: list, after: list) -> dict | None:
    """After the person changed a default: the steps done before the change that are no longer done after it, in the plan's order, each
    with the Decision its step held and the results it listed, then the offer to redo them; None when the change left every step done."""
    from hypotrail.core import decisions, write_journal
    from hypotrail.ml.tabular import final_test

    state = {row["step"]: row for row in after}
    gone = [
        {"step": row["step"], "name": row["name"], "decisions": [row["decision"]["decision_id"]] if row.get("decision") else [],
         "results": list(row["results"])}
        for row in before if row["state"] == "done" and state.get(row["step"], {}).get("state") != "done"
    ]
    if not gone:
        return None
    automatic = decisions.axes_in_force(study, spec)["decision_authority"] == decisions.AUTOMATIC
    redo = REDO_AUTOMATIC_LINE if automatic else REDO_ACCOMPANIED_LINE
    if any(item["step"] == "final_test" for item in gone) and final_test.recorded_opening(write_journal.entries(study)) is not None:
        redo = f"{redo} {FINAL_TEST_STAYS_LINE}"
    return {"steps": gone, "line": NO_LONGER_APPLY_LINE.format(steps=", ".join(item["name"] for item in gone)), "redo": redo}


def _journey_axis_answer(args, read_sequence: int, invalid) -> int:
    """Record the person's change of the decision authority or the guidance depth (`--pause` names the axis, `--option` its new value),
    in their words relayed by the chat; a value already in force is refused under the lock."""
    from hypotrail.core import decisions, requests
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import journey

    axis = args.pause
    if (args.channel != decisions.CHAT_RELAYED or not any(text.strip() for text in args.words) or args.delegated
            or args.value is not None or args.restatement is not None or args.moment_message is not None):
        raise invalid
    if args.option not in decisions.AXES[axis]:
        raise _advance_refusal("OPTION_NOT_OFFERED", f"The {axis.replace('_', ' ')} is one of {', '.join(decisions.AXES[axis])}.")

    def prepare(recorded):
        spec = layout.read_spec(args.study)
        if recorded is not None:
            if recorded.get("question_id") != decisions.AXIS_QUESTION_PREFIX + axis:
                raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["question_id"])
            return {**decisions.axis_answer(axis, args.option, args.words, spec), "cited_ids": recorded["cited_ids"]}
        # In a Study created to stop before the final test, handing the decisions back lifts that bound, so it is a change.
        lifts_the_bound = axis == "decision_authority" and args.option == decisions.AUTOMATIC and decisions.automation_bound(args.study, spec)
        if decisions.axes_in_force(args.study, spec)[axis] == args.option and not lifts_the_bound:
            raise _advance_refusal("OPTION_NOT_OFFERED", f"The {axis.replace('_', ' ')} is already {args.option}.")
        return decisions.axis_answer(axis, args.option, args.words, spec)

    record, replayed = decisions.decide(
        args.study, author="human", request_id=args.request_id, read_sequence=read_sequence, prepare_answer=prepare,
        agent=_declared_agent(),
    )
    spec = layout.read_spec(args.study)
    view = journey.read(args.study, spec, layout.tabular_workload_ref(spec), part="pause", since=None, language="en")
    pause = view["pause"]
    text = "\n".join(record["words"]["texts"])
    card = (f'Recorded · {axis.replace("_", " ").capitalize()}: {record["option_id"]} · your words: "{text}" · '
            "typed in the chat, relayed, not authenticated")
    if (axis == "decision_authority" and record["option_id"] == decisions.AUTOMATIC
            and view["pills"]["final_test"]["state"] == "sealed"):
        card += " · it will also open the final test once, which cannot be undone"
    _emit(
        {"ok": True, "recorded": card, "decision": record, "replayed": replayed, "write_sequence": view["write_sequence"],
         "pause": pause, "then": pause["then"] if pause else (view["steps"]["current"] or {}).get("work"),
         "panel_line": pause["panel_line"] if pause else None},
        args.json, card,
    )
    return EXIT_OK


_ADVANCE_COMMAND_OPTIONS = {
    ("run", "ml"): {"--config", "--partition", "--request-id", "--retry-of"},
    ("run", "agent"): {"--mode", "--config", "--request-id", "--retry-of"},
    ("assess",): {"--observations", "--scorer", "--references"},
    ("compare",): {"--control", "--candidate", "--factor"},
    ("explore",): {"--analysis", "--request-id"},
}
_ADVANCE_EXPLORATIONS = {
    "structural_eda": (("quality", None), ("distribution", "horsepower")),
}
_ADVANCE_LIVE_OPTIONS = (
    "--partition", "--repeats", "--model", "--cases", "--episode-cost-limit-usd", "--price-list",
)


def _advance_refusal(code, message):
    return InvalidInputError(code, message, stage="journey")


def _advance_view(study, *, automatic_progress=False):
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import journey

    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage="journey")
    workload = layout.tabular_workload_ref(spec)
    if workload is None:
        raise _advance_refusal("NO_JOURNEY", "This Study's Track does not serve a journey.")
    return journey.read(study, spec, workload, part="pause", since=None, language="en", training_execution=True,
                        **({"automatic_progress": True} if automatic_progress else {}))


def _advance_options(plan, *, exploration: tuple[str, str | None] | None = None, final: bool = False):
    if not isinstance(plan, dict):
        raise _advance_refusal("ARGUMENTS_NOT_VALID", "A planned command requires a command and its arguments.")
    command = plan.get("command")
    if command == "import":
        raise _advance_refusal("IMPORT_REFUSED", "A person starts an Import directly.")
    if command not in ("run", "assess", "compare", "explore") or (exploration is not None and command != "explore"):
        raise _advance_refusal("COMMAND_NOT_ALLOWED", "The journey cannot start that command.")
    arguments = plan.get("arguments")
    if not isinstance(arguments, list) or any(not isinstance(argument, str) for argument in arguments):
        raise _advance_refusal("ARGUMENTS_NOT_VALID", "A planned command requires a list of argument strings.")
    normalized = [re.sub(r"[\s_-]", "", argument).lower() for argument in arguments]
    agent = command == "run" and arguments[:1] == ["agent"]
    if any("llmlive" in argument for argument in normalized):
        raise _advance_refusal("LIVE_MODE_REFUSED", "The journey cannot start a live Attempt.")
    if agent:
        allowed = _ADVANCE_COMMAND_OPTIONS["run", "agent"]
        for index, argument in enumerate(arguments[1:], 1):
            name, equals, value = argument.partition("=")
            mode = value if equals else next(iter(arguments[index + 1:index + 2]), "")
            if (
                name == "--mode" and mode != "scripted_fixture"
                or name.startswith("-") and name not in allowed
                and any(option.startswith(name.strip().lower()) for option in _ADVANCE_LIVE_OPTIONS)
            ):
                raise _advance_refusal("LIVE_MODE_REFUSED", "The journey cannot start a live Attempt.")
    # The opened final test's own fits name public_check; `run ml` checks the opening again under the writer lock.
    opened_fit = final and command == "run" and arguments[:1] == ["ml"] and "--partition=public_check" in arguments
    if not opened_fit and any("publiccheck" in argument for argument in normalized):
        raise _advance_refusal("PUBLIC_CHECK_REFUSED", "The journey cannot read this Partition.")
    prefix = (command, *arguments[:1]) if command == "run" else (command,)
    if command == "run" and prefix not in _ADVANCE_COMMAND_OPTIONS:
        raise _advance_refusal("ARGUMENTS_NOT_VALID", "A planned run requires the ml or agent Track.")
    arguments = arguments[1:] if command == "run" else arguments
    allowed = {"--analysis", "--column"} if exploration is not None else _ADVANCE_COMMAND_OPTIONS[prefix]
    options = []
    words = iter(arguments)
    for argument in words:
        name, equals, value = argument.partition("=")
        if not name.startswith("-"):
            raise _advance_refusal("ARGUMENTS_NOT_VALID", "A planned option requires a name.")
        if name not in allowed:
            raise _advance_refusal("OPTION_NOT_ALLOWED", "The journey cannot pass that option to this command.")
        if not equals:
            value = next(words, None)
            if value is None or value.startswith("--"):
                raise _advance_refusal("ARGUMENTS_NOT_VALID", "A planned option requires a value.")
        options.append((name, value))
    values = dict(options)
    if len(values) != len(options):
        raise _advance_refusal("OPTION_REPEATED", "A planned option is repeated.")
    if command == "explore" and (values.get("--analysis"), values.get("--column")) != (exploration or ("split", None)):
        raise _advance_refusal("COMMAND_NOT_ALLOWED", "The journey cannot start that command.")
    partition = re.sub(r"[\s_-]", "", values.get("--partition", "")).lower()
    if partition == "heldout":
        raise evaluator.refusal("journey")
    return prefix, values


def _advance_child(arguments):
    try:
        result = subprocess.run(
            [sys.executable, "-m", "hypotrail", *arguments], capture_output=True, timeout=120, check=False,
            env={**os.environ, "HYPOTRAIL_RUN_TOOL": "1"},
        )
        reply = json.loads(result.stdout)
        if isinstance(reply, dict) and (
            result.returncode == 0 and reply.get("ok") is True
            or result.returncode != 0 and isinstance(reply.get("error"), dict)
        ):
            return result.returncode, reply
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    message = "The command gave no usable answer. Read the Study again."
    error = HypotrailError("INFRASTRUCTURE_FAILURE", message, stage="infrastructure")
    return error.exit_code, {"ok": False, "error": error.to_dict()}


ADVANCE_PROGRESS_PREFIX = "hypotrail-progress "
# A client that shows the planned work as it runs asks for its progress lines with this variable set to "1".
ADVANCE_PROGRESS_ENV = "HYPOTRAIL_PROGRESS"


def _advance_progress(index, total, step, row, steps_total, command):
    """One line on stderr before each planned command starts, when the client asks: it shows "command n of N" (#589).

    Stderr decides nothing (the outcome stays the JSON on stdout); a client that does not ask gets no line.
    """
    if os.environ.get(ADVANCE_PROGRESS_ENV) != "1":
        return
    line = {
        "index": index, "total": total, "step": step, "step_n": row.get("n"), "steps_total": steps_total,
        "step_name": row.get("name"), "command": " ".join(command),
    }
    try:
        print(ADVANCE_PROGRESS_PREFIX + json.dumps(line, ensure_ascii=False), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # A closed stderr never stops the advance.


def _advance_exploration_matches(record, values, written, expected):
    from hypotrail.core import study_write
    from hypotrail.ml.tabular.explore import TARGET_ANALYSES

    analysis = values.get("--analysis")
    reads_target = analysis in TARGET_ANALYSES
    access_mark = study_write.TARGET_LOOK if reads_target else study_write.EXPLORATION_WITHOUT_TARGET
    return (
        record.get("analysis") == analysis and record.get("column") == values.get("--column")
        and (analysis == "split" or "column" in record)
        and record.get("reads_target") is reads_target
        and written == [expected, {"kind": access_mark, "id": expected["id"]}]
    )


def _advance_sequence(study, sequence, prefix, values, reply, *, allow_replay=True):
    from hypotrail.core import study_write, write_journal

    label = " ".join(prefix)
    request_id = values.get("--request-id")
    replayed = reply.get("replayed") is True
    current = sequence
    if replayed:
        if label != study_write.EXPLORE:
            return sequence
        if allow_replay:
            history = write_journal.entries(study)
        else:
            current, history = write_journal.since(study, sequence, include_previous=True)
        entries = next((
            (begin, end) for begin, end in zip(history, history[1:])
            if end["command"] == label and end["request_id"] == request_id
            and end.get("outcome") == write_journal.COMPLETED
        ), ())
    else:
        _, entries = write_journal.since(study, sequence)
    if len(entries) >= 2:
        begin, end = entries[:2]
        kind = {"run": "attempt", "assess": "assessment", "compare": "comparison", "explore": study_write.EXPLORATION}[prefix[0]]
        record = reply.get(kind)
        expected = {"kind": kind, "id": record.get(f"{kind}_id")} if isinstance(record, dict) else None
        observation = reply.get("observation_set_id")
        written = end.get("written", [])
        if (
            begin["phase"] == "begin" and end["phase"] == "end"
            and begin["command"] == end["command"] == label
            and begin["request_id"] == end["request_id"] == request_id
            and end["outcome"] == "completed"
            and expected and expected["id"] and expected in written
            and (kind != study_write.EXPLORATION or _advance_exploration_matches(record, values, written, expected))
            and (observation is None or {"kind": "observation_set", "id": observation} in written)
        ):
            if not replayed or allow_replay:
                return sequence if replayed else sequence + 2
            # Planned work already excludes verified receipts from its read sequence.
            if current > sequence:
                raise write_journal.study_changed(sequence, current, history[sequence:])
    raise HypotrailError("INFRASTRUCTURE_FAILURE", "The command's write could not be verified. Read the Study again.", stage="infrastructure")


def _journey_advance(args) -> int:
    exit_code, payload, text = _advance_journey_steps(args)
    _emit(payload, args.json, text)
    return exit_code


def _advance_journey_steps(args, *, automatic_progress=False, through_final_test=False):
    from hypotrail.core import study as layout, write_journal
    from hypotrail.ml.partitions import DEV
    from hypotrail.ml.tabular.development import PIN_ENV
    from hypotrail.ml.tabular.exploration_records import TRAIN_EXPLORATIONS, training_progress

    read_view = (lambda study: _advance_view(study, automatic_progress=True)) if automatic_progress else _advance_view
    view = read_view(args.study)
    pause = view.get("pause") or {}
    current = (view.get("steps") or {}).get("current") or {}
    if automatic_progress and not through_final_test and current.get("step") in ("final_test", "conclusion"):
        raise _advance_refusal("NOTHING_TO_ADVANCE", "The automatic decision authority stops before opening the final test.")
    work = (pause.get("then") if pause else current.get("work")) or {}
    planned = work.get("commands", [])
    if pause.get("kind") in ("decision", "choice") or not planned:
        raise _advance_refusal("NOTHING_TO_ADVANCE", "No command can run before the next pause is answered.")
    autonomous = view.get("pause") is None
    training = autonomous and current.get("step") == "train_eda"
    exploration = TRAIN_EXPLORATIONS if training else _ADVANCE_EXPLORATIONS.get(current.get("step")) if autonomous else None
    if exploration is not None and (not isinstance(planned, list) or len(planned) != len(exploration)):
        raise _advance_refusal("COMMAND_NOT_ALLOWED", "The journey cannot start that command.")
    if not args.request_id.strip():
        raise _advance_refusal("ARGUMENTS_NOT_VALID", "Give a request ID for the advance.")
    child_requests = ()
    resuming_quality = autonomous and current.get("step") == "structural_eda" and view.get("structural_completed") == 1
    start = 1 if resuming_quality else 0
    preparation = view.get("training_preparation") if training else None
    if preparation is not None or resuming_quality:
        sequence, journal = write_journal.since(args.study, args.read_sequence, include_previous=True)
        if sequence != args.read_sequence:
            raise write_journal.study_changed(args.read_sequence, sequence, journal[args.read_sequence:])
        if resuming_quality and sequence != view["write_sequence"]:
            observed = view["write_sequence"]
            raise write_journal.study_changed(observed, sequence, journal[observed:])
    if preparation is not None:
        spec = layout.read_spec(args.study)
        verified = training_progress(
            args.study, spec, journal, preparation, development_sha256=os.environ.get(PIN_ENV),
        )
        child_requests = verified.requests
        start = len(verified.results)
        if start == len(planned):
            raise _advance_refusal("NOTHING_TO_ADVANCE", "No command can run before the next pause is answered.")
    verified_prefix = bool(child_requests) or resuming_quality
    text = work["text"]
    progress = text if isinstance(text, str) else "".join(segment["text"] for segment in text)
    # One line per planned command; a command whose progress is told by another line has an empty one.
    lines = progress.split("\n")
    if len(lines) == 1:
        lines *= len(planned)
    if len(lines) != len(planned):
        raise HypotrailError(
            "INFRASTRUCTURE_FAILURE", "The planned commands have no matching progress lines. Read the Study again.",
            stage="infrastructure",
        )
    sequence, previous, assessed = args.read_sequence, {}, []
    ran, details = [], []
    not_run = planned[start:]
    step_row = next((row for row in (view.get("steps") or {}).get("list", []) if row.get("step") == current.get("step")), {})
    error, exit_code = None, EXIT_OK
    refused = None
    for index, plan in enumerate(not_run, start):
        started = False
        try:
            final = current.get("step") == "final_test" and (pause or {}).get("id") in (None, "final_test")
            prefix, values = _advance_options(
                plan, exploration=exploration[index] if exploration is not None else None, final=final,
            )
            # The final test's own fits, which the run command checks against the recorded opening, are the only other work.
            if automatic_progress and values.get("--partition") not in (None, DEV) and not (through_final_test and final):
                raise _advance_refusal("PUBLIC_CHECK_REFUSED", "The automatic decision authority advances only Development work.")
            command = prefix[0]
            if command in ("run", "explore"):
                request = child_requests[index] if child_requests else f"{args.request_id}-{index + 1}"
                values.setdefault("--request-id", request)
            if command == "assess" and "attempt" in previous:
                observation = previous.get("observation_set_id")
                if not observation:
                    raise HypotrailError(
                        "INFRASTRUCTURE_FAILURE", "The preceding Attempt printed no Observation set. Read the Study again.",
                        stage="infrastructure",
                    )
                values["--observations"] = observation
            if command == "compare" and "assessment" in previous:
                missing = {"--control", "--candidate"} - values.keys()
                if len(missing) == 1:
                    values[missing.pop()] = previous["assessment"]["assessment_id"]
                elif len(missing) == 2 and len(assessed) >= 2:
                    # A planned comparison of the two Assessments this advance just made, the first as Control.
                    values["--control"], values["--candidate"] = assessed[-2], assessed[-1]
            arguments = [
                *prefix, f"--study={args.study}", *(f"{name}={value}" for name, value in values.items()),
                f"--read-sequence={sequence}", "--json",
            ]
            _advance_progress(
                index + 1, len(planned), current.get("step"), step_row, (view.get("steps") or {}).get("total"),
                [*prefix, *(f"{name}={value}" for name, value in values.items() if name != "--request-id")],
            )
            exit_code, reply = _advance_child(arguments)
            started = True
            not_run = planned[index + 1:]
            if exit_code:
                error = reply["error"]
                refused = {"command": command, "started": started}
                break
            sequence = _advance_sequence(
                args.study, sequence, prefix, values, reply,
                allow_replay=not verified_prefix,
            )
            previous = reply
            if command == "assess":
                assessed.append(reply["assessment"]["assessment_id"])
            ran.append({"command": command, "line": lines[index]})
            if command == "run":
                details.append(_run_details_line(values.get("--config"), values["--request-id"], reply.get("observation_set_id")))
        except HypotrailError as refusal:
            error, exit_code = refusal.to_dict(), refusal.exit_code
            refused = {"command": plan.get("command") if isinstance(plan, dict) else None, "started": started}
            break
        try:
            view = read_view(args.study)
        except (HypotrailError, OSError) as failure:
            refresh_error = coded_error(failure)
            error, exit_code = refresh_error.to_dict(), refresh_error.exit_code
            break
        next_pause = view.get("pause") or {}
        if next_pause and any(next_pause.get(key) != pause.get(key) for key in ("id", "kind", "question")):
            break
    if refused:
        try:
            view = read_view(args.study)
        except (HypotrailError, OSError):
            pass  # Keep the last verified view and the original refusal.
        if verified_prefix and error["code"] == "STUDY_CHANGED":
            sequence = max(view["write_sequence"], error["details"].get("write_sequence", sequence))
    pause = view.get("pause")
    if verified_prefix and error is None and (not_run or pause is None):
        failure = HypotrailError(
            "INFRASTRUCTURE_FAILURE", "The development exploration did not reach its next pause. Read the Study again.",
            stage="infrastructure",
        )
        error, exit_code = failure.to_dict(), failure.exit_code
    panel_line = (pause or {}).get("panel_line")
    if panel_line is None and ran and not not_run and error is None:
        finished = (view.get("steps") or {}).get("list", [])
        panel_line = next((
            row.get("panel_line") for row in finished if row["step"] == current.get("step") and row["state"] == "done"
        ), None)
    payload = {
        "ok": error is None, "ran": ran, "not_run": not_run, "pause": pause,
        "write_sequence": sequence, "panel_line": panel_line,
        "details_line": "\n".join(details) or None,
    }
    if error:
        payload["error"] = error
        payload["refused"] = refused
    lines = [item["line"] for item in ran]
    if error:
        lines.append(error["message"])
    return exit_code, payload, "\n".join(lines)


def _automatic_choice(study, spec, pause):
    from hypotrail.core import decisions, journey as guide
    from hypotrail.ml.tabular import comparison, journey

    step, kind = pause["id"], pause["kind"]
    if kind == "action":
        return {
            "question": pause["question"], "option": guide.answer_option(pause, step, "continue", None),
            "option_id": "continue", "cited_ids": pause["cited_ids"],
        }
    if kind == "decision":
        value = (pause.get("value") or {}).get("id")
        return _journey_choice(study, spec, pause, value) if value is not None else None
    if kind != "choice":
        return None
    choices = pause["choice_options"]
    if step == "model_choice":
        metric_decisions = decisions.history(study, question_id="journey:error_metric")
        metric = next((record["option_id"] for record in reversed(metric_decisions) if record["applies"]), "mae")
        comparisons = [identifier for identifier in pause["cited_ids"] if identifier != spec["revision"]]
        selected = comparison.selection(study, comparisons, metric=metric)
        recommended = (selected.get("one_se") or {}).get("pick", "linear")
        choice = next((item for item in choices if item["id"] == recommended), None)
    elif step == "conclusion":
        choice = next((item for item in choices if item["id"] == pause.get("automatic_value")), None)
    else:
        choice = next((item for item in choices if item.get("recommended")), None)
    if choice is None:
        return None
    option_id = journey.criterion_id(choice["value"]) if step == "success_criterion" else choice["id"]
    selected = _journey_choice(study, spec, pause, option_id)
    if selected is not None and selected.get("restatement_by") == "guide":
        selected["option"] = choice["label"]
    return selected


def _automatic_review_answer(args, read_pause, proxy, recorded=None, *, review_pause=None):
    from hypotrail.core import decisions, journey as guide, requests

    if proxy is None:
        raise _advance_refusal("PAUSE_NOT_WAITING", "Review the next recorded default before answering another pause.")
    if args.option in ("change", "explain"):
        raise _advance_refusal("OPTION_RECORDS_NOTHING", "Show the recorded choice and the offered alternatives.")
    if args.option != "adopt" or args.channel != decisions.CHAT_RELAYED or not any(text.strip() for text in args.words):
        raise _advance_refusal("OPTION_NOT_OFFERED", "Review the default in your own words.")
    adoption = args.value is None or args.value == proxy["option_id"]
    if recorded is not None:
        same = recorded["option_id"] == proxy["option_id"] if adoption else (
            recorded["option_id"] == args.value or args.pause == "success_criterion"
            and recorded["option_id"].split(":", 1)[-1] == args.value
        )
        if not same:
            raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["option_id"])
        selection = recorded
    elif adoption:
        selection = proxy
    else:
        if args.pause == "final_test":
            raise _advance_refusal("OPTION_NOT_OFFERED", "The final test was opened once, which cannot be undone: adopt it in your own words.")
        offered = {option["id"] for option in review_pause.get("choice_options", ())}
        composed = args.pause == "model_variant" and review_pause.get("choice_max") and _typed_proposal(args.pause, args.value)
        if args.value not in offered and not composed:
            raise _advance_refusal("OPTION_NOT_OFFERED", "Choose a different value that this step offers.")
        proposal = read_pause(step=args.pause, value=args.value, marked_preparation=args.pause == "preprocessing")["pause"]
        selected = ((proposal or {}).get("value") or {}).get("id")
        if not selected or selected == proxy["option_id"] or not proposal.get("automatic_review"):
            raise _advance_refusal("OPTION_NOT_OFFERED", "Choose a different value that this step offers.")
        selection = {
            # At the conclusion the Decision records the conclusion's text as its option, as at its own pause.
            "question": proposal["question"], "option": proposal.get("conclusion_text") or guide.adoption_label(), "option_id": selected,
            "cited_ids": proposal["cited_ids"], "restatement_by": proposal.get("restatement_by"),
        }
    question = selection["question"]
    if recorded is None and selection.get("restatement_by") == "guide":
        if args.restatement is None:
            raise _advance_refusal("RESTATEMENT_REQUIRED", "Give the guide's restatement as shown to the person.")
        question = f"{args.restatement}\n\n{question}"
        if args.pause == "conclusion":
            selection = {**selection, "option": args.restatement}
    elif recorded is None and args.restatement is not None:
        raise _advance_refusal("RESTATEMENT_NOT_ACCEPTED", "Give no restatement for a value the Journey restates.")
    if recorded is not None and args.restatement is not None and question.rsplit("\n\n", 1)[0] != args.restatement:
        raise requests.conflict_between_decisions(args.request_id, recorded["decision_id"], ["question"])
    return {
        "question": question, "option": selection["option"], "option_id": selection["option_id"],
        "question_id": proxy["question_id"], "author": "human",
        "source": guide.AUTOMATION_ADOPTION_SOURCE if adoption else guide.AUTOMATION_CHANGE_SOURCE,
        "cited_ids": sorted(set(selection["cited_ids"]) | {proxy["decision_id"]}),
        "words": {"texts": args.words, "channel": args.channel, "by": None, "authenticated": False},
    }


def _automatic_journey(study: Path) -> dict:
    """`init`'s automation: advance only Development work, then return the pause for human review."""
    from hypotrail.core import journey as guide

    steps = _automatic_steps(study, through_final_test=False)
    status = {"mode": guide.AUTOMATION_MODE, "stopped_at": steps["stopped"]["step"]}
    if "error" in steps["stopped"]:
        status["error"] = steps["stopped"]["error"]
    return {"automation": status}


def _running_attempt(study: Path) -> bool:
    from hypotrail.core import study as layout

    return any(layout.read_manifest(study, attempt)["technical_status"] == "running" for attempt in layout.attempt_ids(study))


def _automatic_steps(study: Path, *, through_final_test: bool) -> dict:
    """Take the journey's Decisions with the engine's defaults and run its planned work, in the order of the plan.

    Without `through_final_test` it stops before the final test. With it, it goes on to the end, the opening of the final test and the
    conclusion included, and stops earlier on a refusal, on an Attempt that did not finish, where the engine has no default, or at a final
    test that a change reopened after its opening; a take-over by
    the person is a refusal of the next Decision under the writer lock. Returns the Decisions recorded, the lines of the work run and
    `stopped`: `{reason, step}`, with `error` for a refusal.
    """
    from hypotrail.core import decisions, journey as guide, write_journal
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import final_test
    from hypotrail.ml.tabular.journey import automatic_decision_rationale

    spec = layout.read_spec(study)
    view = _advance_view(study, automatic_progress=True)
    bound = through_final_test and decisions.automation_bound(study, spec)
    taken, ran = [], []
    stopped = None
    for _ in range(view["steps"]["total"] * 3):
        current = view["steps"]["current"] or {}
        pause = view.get("pause") or {}
        step = current.get("step")
        if step is None:
            stopped = {"reason": "end", "step": None}
            break
        if not through_final_test and (step in ("final_test", "conclusion") or pause.get("id") in ("final_test", "conclusion")):
            stopped = {"reason": "final_test", "step": step}
            break
        if bound and pause.get("id") == "final_test":  # the bound holds the opening only: after the person's opening it concludes
            stopped = {"reason": "final_test_bound", "step": step}
            break
        if (through_final_test and pause.get("id") == "final_test" and pause.get("kind") == "decision"
                and final_test.recorded_opening(write_journal.entries(study)) is not None):
            # A change reopened the final test after its opening, which counts once: no second opening is recorded.
            stopped = {"reason": "final_test_opened", "step": step}
            break
        if through_final_test and _running_attempt(study):
            stopped = {"reason": "interrupted", "step": step}
            break
        if through_final_test and decisions.axes_in_force(study, spec)["decision_authority"] != decisions.AUTOMATIC:
            stopped = {"reason": "refused", "step": step, "error": decisions.automation_not_in_force().to_dict()}
            break
        sequence = view["write_sequence"]
        request_id = f"journey-default-{spec['study_id']}-{sequence}"
        work = (pause.get("then") if pause else current.get("work")) or {}
        if pause.get("kind") not in ("choice", "decision") and work.get("commands"):
            args = argparse.Namespace(study=study, read_sequence=sequence, request_id=request_id)
            exit_code, payload, _ = _advance_journey_steps(args, automatic_progress=True, through_final_test=through_final_test)
            ran.extend(item["line"].strip() for item in payload["ran"] if item["line"].strip())
            if exit_code:
                stopped = {"reason": "refused", "step": step, "error": payload["error"]}
                break
        else:
            selection = _automatic_choice(study, spec, pause) if pause else None
            if selection is None:
                stopped = {"reason": "no_value", "step": step}
                break
            question = selection["question"]
            if isinstance(question, list):
                question = "".join(segment["text"] for segment in question)
            answer = {
                "author": "proxy", "source": guide.AUTOMATION_SOURCE, "words": None,
                "question_id": f"journey:{pause['id']}", "option_id": selection["option_id"],
                "question": question, "option": selection["option"], "cited_ids": sorted(set(selection["cited_ids"])),
                "rationale": {"origin": decisions.ENGINE, "texts": [automatic_decision_rationale()]},
            }
            try:
                record, replayed = decisions.decide(study, author="proxy", request_id=request_id, read_sequence=sequence,
                                                    prepare_answer=lambda _: answer, agent=_declared_agent())
            except HypotrailError as refusal:
                if not through_final_test:
                    raise
                stopped = {"reason": "refused", "step": step, "error": refusal.to_dict()}
                break
            if not replayed:
                taken.append(record)
        view = _advance_view(study, automatic_progress=True)
        if view["write_sequence"] <= sequence:
            stopped = {"reason": "no_value", "step": step}
            break
    if stopped is None:
        stopped = {"reason": "limit", "step": (view["steps"]["current"] or {}).get("step")}
    return {"decisions": taken, "ran": ran, "stopped": stopped, "view": view}


FINAL_TEST_OPENED_LINE = (
    "I stopped at the final test: it was opened once, for an earlier choice, and is not opened again. "
    "Its results and the conclusion drawn from them no longer apply."
)
FINAL_TEST_BOUND_LINE = (
    "This Study was created to stop before the final test (init --automation until_final_test), so I stopped there. "
    "To let the automation open it, hand the decisions back in your own words."
)


def _journey_automatic(args) -> int:
    """Advance the journey with the engine's defaults while the decision authority in force is automatic, up to the next stop; say each
    Decision in one line with its reason, why it stopped, and how many defaults wait for the person's review."""
    from hypotrail.core import decisions, journey as guide, write_journal
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular.journey import automation_words, review_queue_line, step_name

    spec = layout.read_spec(args.study)
    evaluator.refuse_protected(spec, stage="journey")
    if layout.tabular_workload_ref(spec) is None:
        raise _advance_refusal("NO_JOURNEY", "This Study's Track does not serve a journey.")
    sequence, journal = write_journal.since(args.study, args.read_sequence, include_previous=True)
    if sequence != args.read_sequence:
        raise write_journal.study_changed(args.read_sequence, sequence, journal[args.read_sequence:])
    if decisions.axes_in_force(args.study, spec)["decision_authority"] != decisions.AUTOMATIC:
        raise decisions.automation_not_in_force()
    steps = _automatic_steps(args.study, through_final_test=True)
    words = automation_words()
    names = words["decision_names"]

    def name(step: str) -> str:
        return names.get(step) or step_name(step)

    def line(record: dict) -> dict:
        step = record["question_id"].removeprefix("journey:")
        value = record["option"] if record["option"] != guide.adoption_label() else record["question"].rsplit("\n\n", 1)[0]
        text = f"{name(step)}: {value} · Reason: {record['rationale']['texts'][0]}"
        return {"step": step, "decision_id": record["decision_id"], "line": " ".join(text.split())}

    stopped = steps["stopped"]
    reasons = words["stop_reasons"]
    # The ported stop texts, never reworded, one per reason `_automatic_steps` returns.
    said = {"end": reasons["reached_end"], "refused": reasons["refused"], "interrupted": reasons["not_promoted"],
            "no_value": reasons["no_automatic_value"], "limit": reasons["limit"],
            "final_test": reasons["needs_junior"], "final_test_bound": FINAL_TEST_BOUND_LINE,
            "final_test_opened": FINAL_TEST_OPENED_LINE}[stopped["reason"]]
    if "error" in stopped:
        said = f"{said} {stopped['error']['message']}"
    view = steps["view"]
    history = decisions.history(args.study)
    waiting = guide.automation_review_queue(history, guide.held_decisions(view["steps"]["list"], history))
    review = review_queue_line(waiting)
    decided = [line(record) for record in steps["decisions"]]
    payload = {
        "ok": True, "decisions": decided, "ran": steps["ran"],
        "stopped": {**stopped, "line": said}, "to_review": {"count": len(waiting), "line": review},
        "write_sequence": view["write_sequence"], "pause": view.get("pause"),
    }
    _emit(payload, args.json, "\n".join([*(item["line"] for item in decided), *steps["ran"], said, review]))
    return EXIT_OK


def _lesson_track(domain: str):
    """The module of the Track that serves the `lesson` read of a Study of `domain`, or None when that Track serves no cards."""
    if domain == "agentic":
        from hypotrail.agentic import lesson
    elif domain == "regression":
        from hypotrail.ml import lesson
    else:
        return None
    return lesson


def _lesson_check(args) -> int:
    from hypotrail.lessons import check

    if args.pack_dir is None or args.kept is None:
        args.lesson_parser.error("lesson check requires PACK_DIR and --kept DIR")
    if args.study is not None or args.track is not None or not args.kept.is_dir():
        args.lesson_parser.error("lesson check needs a kept-read directory and accepts neither --study nor --track")
    errors = check(args.pack_dir, args.kept)
    if errors:
        message = "the lesson pack failed validation"
        if not args.json:
            message += "\n" + "\n".join(f"{error['rule']} at {error['path']}" for error in errors)
        raise InvalidInputError(
            "LESSON_PACK_INVALID", message, stage="config", details={"errors": errors},
        )
    _emit({"ok": True}, args.json, "lesson pack valid")
    return EXIT_OK


def _lesson(args) -> int:
    if args.action == "check":
        return _lesson_check(args)
    if args.kept is not None:
        args.lesson_parser.error("--kept applies only to lesson check")
    from hypotrail.core import evaluator, state
    from hypotrail.core import study as layout
    from hypotrail.lessons import discover, pack_read, station_marks

    if args.study is None:
        if args.track is None:
            args.lesson_parser.error("one of --study or --track is required")
        payload = pack_read(discover(os.environ), args.track)
        _emit(
            {"ok": True, "track": args.track, "cards": [], **payload},
            args.json, "\n".join(_lesson_pack_lines(payload)) or "no lesson pack applies to this Track",
        )
        return EXIT_OK

    spec = layout.read_spec(args.study)
    evaluator.refuse_protected(spec, stage="lesson")
    domain = spec["domain"]
    track = None if layout.tabular_workload_ref(spec) is not None else _lesson_track(domain)
    if track is None:
        raise InvalidInputError(
            "UNSUPPORTED_CAPABILITY",
            f"`lesson` reads the cards of a Study's Track; the Track of this Study's {domain!r} domain serves none",
            stage="study",
            details={"command": "lesson", "study_domain": domain},
        )
    read = track.lesson(args.study)
    lines = [f"{card['title']}: {card['text']}" for card in read["cards"]]
    entries = discover(os.environ)
    if entries:
        payload = pack_read(entries, read["track"])
        if payload["stations"]:
            status = state.status(args.study)
            # A concurrent writer can change the sequence after the cards were read.
            # Mark only from a status read at the same sequence as those cards.
            if not status["writer_alive"] and status["write_sequence"] == read["write_sequence"]:
                marks = station_marks(status)
                for station in payload["stations"]:
                    station["has_records"] = marks.get(station["id"])
        read.update(payload)
        lines.extend(_lesson_pack_lines(payload))
    _emit({"ok": True, **read}, args.json, "\n".join(lines) or "no card applies to this Study yet")
    return EXIT_OK


def _lesson_pack_lines(payload):
    return [f"{station['title']}: {station['purpose']}" for station in payload["stations"]] + [
        f"{lesson['title']} ({lesson['source']}): {lesson['why_this_step']}" for lesson in payload["lessons"]
    ]


def _profile_lines(read: dict) -> list:
    """One short line per part of the profile."""
    def shown(value) -> str:
        return "no value" if value is None else f"{value:.6g}"

    target, columns, associations = read["target"], read["columns"], read["associations"]
    quartiles = target["figures"]["quartiles"] or {}
    flagged = [pair for pair in associations["pairs"] if pair["flagged"]]
    return [
        f"{read['items']} {read['partition']} Items, revision {read['revision_number']}, write sequence {read['write_sequence']}; "
        f"the Workload's Protocol {'is' if read['workload_protocol'] == 'same' else 'is no longer'} this Study's",
        "Partitions: " + ", ".join(f"{p['name']} {p['first']} to {p['last']}" for p in read["band"]),
        f"target {target['column']} ({target['unit']}) over {len(target['series'])} days: "
        + ", ".join(f"{name} {shown(quartiles.get(name))}" for name in ("min", "median", "max")),
        f"{len(columns)} columns, {sum(c['kind'] == 'categorical' for c in columns)} categorical, "
        f"{sum(not c['available'] for c in columns)} not available at prediction time",
        f"{len(associations['pairs'])} pairs, {len(flagged)} at |value| >= {associations['level']}: "
        + (", ".join(f"{p['a']} and {p['b']} {shown(p['value'])}" for p in flagged) or "none"),
        "against the target: " + ", ".join(f"{e['name']} {e['measure']} {shown(e['value'])}" for e in read["against_target"]),
    ]


def _journey_pause(study, spec):
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import journey

    workload = layout.tabular_workload_ref(spec)
    if workload is None:
        return None
    return journey.read(study, spec, workload, part="pause", since=None, language="en")["pause"]


def _criterion_reply(pause, selected, read_pause, *, persisted=False):
    from hypotrail.ml.tabular import journey

    if pause["id"] not in _PICKED_STEPS or pause["kind"] != "choice":
        return None
    criterion = pause["id"] == "success_criterion"
    selected_choice = next((
        choice for choice in pause["choice_options"]
        if selected == (journey.criterion_id(choice["value"]) if persisted and criterion else choice["id"])
    ), None)
    if selected_choice is None:
        return None
    proposal = read_pause(step=pause["id"], value=selected_choice["id"])["pause"]
    adopt = next((option for option in proposal["options"] if option["id"] == "adopt"), None)
    option_id = journey.criterion_id(selected_choice["value"]) if criterion else selected_choice["id"]
    if (
        proposal["id"] != pause["id"] or proposal["kind"] != "decision" or adopt is None
        or (proposal.get("value") or {}).get("id") != option_id
    ):
        return None
    return {
        "question": proposal["question"], "option": proposal.get("conclusion_text") or adopt["label"],
        "cited_ids": proposal["cited_ids"], "option_id": option_id, "restatement_by": proposal.get("restatement_by"),
        "label": adopt["label"],
    }


def _replayed_journey_option(args, recorded):
    option_id = recorded.get("option_id")
    if args.option == "adopt" and args.pause in _TYPED_PROPOSALS:
        if recorded.get("question_id") != f"journey:{args.pause}" or args.value not in (None, option_id):
            return None
        return option_id if _typed_proposal(args.pause, option_id) else None
    if args.value is None:
        return args.option
    if args.pause in ("model_choice", "conclusion") and args.option == "adopt":
        return option_id if option_id == args.value else None
    if args.pause != "success_criterion" or args.option != "adopt":
        return None
    criterion = re.fullmatch(r"(?:mae|rmse)_reduction:(0\.05|0\.1|0\.2)", option_id or "")
    return option_id if criterion and criterion[1] == args.value else None


def _verified_journey_proposal(pause, option_id, read_pause):
    step = pause["id"]
    if pause["kind"] != "decision" or not _typed_proposal(step, option_id):
        return None
    if step in ("prediction_time", "split", "final_test"):
        from hypotrail.ml.tabular import journey

        return journey.declared_choice(pause, option_id)
    active = (pause.get("value") or {}).get("id")
    alternate = step in ("error_metric", "feature_availability", "model_variant", "preprocessing")
    if not _typed_proposal(step, active) or (active != option_id and not alternate):
        return None
    selectable = step in ("error_metric", "preprocessing")
    proof = {"marked_preparation": True} if step == "preprocessing" else {}
    proposal = read_pause(step=step, value=active if selectable else None, **proof)["pause"]
    if (
        proposal["kind"] != "decision" or proposal["question"] != pause["question"]
        or (proposal.get("value") or {}).get("id") != active
        or set(proposal["cited_ids"]) != set(pause["cited_ids"])
    ):
        return None
    if active != option_id:
        proposal = read_pause(step=step, value=option_id, **proof)["pause"]
    adopt = next((option for option in proposal["options"] if option["id"] == "adopt"), None)
    if (
        proposal["id"] != step or proposal["kind"] != "decision" or adopt is None
        or (proposal.get("value") or {}).get("id") != option_id
        or set(proposal["cited_ids"]) != set(pause["cited_ids"])
    ):
        return None
    return {
        "question": proposal["question"], "option": adopt["label"], "cited_ids": proposal["cited_ids"],
        "option_id": option_id, "restatement_by": proposal.get("restatement_by"),
    }


def _journey_choice(study, spec, pause, option_id):
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular import journey

    if pause.get("automatic_review"):
        return None

    def read_pause(*, step, value, **proof):
        return journey.read(
            study, spec, layout.tabular_workload_ref(spec), part="pause", since=None, language="en",
            step=step, value=value, **proof,
        )

    if pause["id"] in _CHOICE_STEPS or pause["kind"] == "choice":
        return _criterion_reply(pause, option_id, read_pause, persisted=True)
    return _verified_journey_proposal(pause, option_id, read_pause)


# What a client declares of the agent that sends a Decision, read from its environment when the Decision is written: never checked
# against anything, and recorded with `authenticated` false. A client, version or model with a control character or a line separator, or
# longer than 200 characters, is recorded as not declared (`decisions.AGENT_TEXT_LIMIT`).
AGENT_ENVIRONMENT = {
    "client": "HYPOTRAIL_AGENT_CLIENT",
    "version": "HYPOTRAIL_AGENT_VERSION",
    "model": "HYPOTRAIL_AGENT_MODEL",
    "guide_sha256": "HYPOTRAIL_AGENT_GUIDE_SHA256",
}


def _declared_agent() -> dict:
    return {field: os.environ.get(name) or None for field, name in AGENT_ENVIRONMENT.items()}


def _decide(args) -> int:
    from hypotrail.core import decisions, journey as guide

    if args.source in (guide.AUTOMATION_SOURCE, *guide.AUTOMATION_ANSWER_SOURCES):
        raise _advance_refusal("OPTION_NOT_OFFERED", "Record automatic defaults and their review through the Journey.")

    record, replayed = decisions.decide(
        args.study,
        question=args.question,
        option=args.option,
        author=args.author,
        source=args.source,
        cited_ids=args.artifact,
        request_id=args.request_id,
        read_sequence=args.read_sequence,
        question_id=args.question_id,
        option_id=args.option_id,
        words=args.words,
        channel=args.channel,
        by=args.by,
        journey_pause=_journey_pause,
        journey_choice=_journey_choice,
        journey_before_citations=args.question_id == "journey:preprocessing",
        agent=_declared_agent(),
    )
    if evaluator.inside():
        receipt = {key: record[key] for key in ("kind", "schema_version", "decision_id", "author", "source", "option", "question", "cited_ids", "write_sequence")}
        _emit({"ok": True, "replayed": replayed, "decision": receipt}, args.json, "Protected ranking proxy Decision recorded.")
        return EXIT_OK
    words = record.get("words")  # a replayed `decision/1` record holds no `words`
    human = (
        f"Decision {record['decision_id']} by {record['author']}: {record['option']} "
        f"(cites {len(record['cited_ids'])} ids, write sequence {record['write_sequence']})"
        + ("" if words is None else f" (words: {len(words['texts'])} text{'' if len(words['texts']) == 1 else 's'}, channel {words['channel']})")
        + (" (recorded earlier: nothing was written)" if replayed else "")
        + f"\nProvenance: {decisions.provenance_text(record)}"
    )
    _emit({"ok": True, "replayed": replayed, "decision": record}, args.json, human)
    return EXIT_OK


def _deviation(args) -> int:
    from hypotrail.core import deviations

    deviations.check_arguments(text=args.text, author=args.author, cited_ids=args.artifact, request_id=args.request_id, read_sequence=args.read_sequence)
    record, replayed = deviations.record(
        args.study,
        text=args.text,
        author=args.author,
        source=args.source,
        cited_ids=args.artifact,
        request_id=args.request_id,
        read_sequence=args.read_sequence,
    )
    human = (
        f"Declared deviation {record['declared_deviation_id']} by {record['author']} "
        f"(cites {len(record['cited_ids'])} ids, write sequence {record['write_sequence']})"
        + (" (recorded earlier: nothing was written)" if replayed else "")
    )
    _emit({"ok": True, "replayed": replayed, "declared_deviation": record}, args.json, human)
    return EXIT_OK


def _recover(args) -> int:
    from hypotrail.core import canonical, state, study_write
    from hypotrail.ml.partitions import DEV

    guide_fit_bounds = {"fit_partition": DEV, "validation": "out_of_fold"} if _from_run_tool() else None
    words = None
    if args.words_stdin:
        try:
            words = canonical.loads(sys.stdin.buffer.read())
        except InvalidInputError:
            raise study_write.invalid_arguments("Give the person's words as a JSON list on standard input.", study_write.RECOVER) from None
        if not isinstance(words, list):
            raise study_write.invalid_arguments("Give the person's words as a JSON list on standard input.", study_write.RECOVER)
    manifest = state.recover(args.study, args.attempt, read_sequence=args.read_sequence, guide_fit_bounds=guide_fit_bounds, words=words)
    human = f"Attempt {manifest['attempt_id']} recorded as interrupted (partial artifacts kept; to make it again, record a new Attempt with a new --request-id and --retry-of)"
    _emit_run_tool_write(args, {"ok": True, "attempt": manifest}, human)
    return EXIT_OK


def _spike_live(args) -> int:
    import os

    from hypotrail.agentic import cases, partitions
    from hypotrail.agentic.declaration import load_workload
    from hypotrail.core import data, live

    model = live.require_model(args.model)
    examples = data.resolve_examples_dir(args.examples_dir)
    workload_dir = examples / "chinook"
    workload = load_workload(workload_dir)
    # An undeclared Configuration is refused here, before the key is read and before Inspect is
    # imported.
    workload.system_text(args.config)
    # Neither the declaration nor `hypotrail.agentic.cases` imports Inspect, so they are read
    # here, before the key.
    dev_ids = {case["case_id"] for case in cases.load_cases(workload.cases_path(partitions.DEV))}
    case_ids = args.case or ["D03", "D05"]
    live.check_bounds(case_ids, args.repeats, dev_ids)
    # The key is read last among the cheap checks and before Inspect is imported:
    # without it nothing else starts and nothing is sent.
    api_key = live.read_api_key(os.environ)
    data.verify_workloads(examples, ["chinook"])

    from hypotrail.agentic import live as agentic_live

    record = agentic_live.run_live(
        model_id=model,
        api_key=api_key,
        workload_dir=workload_dir,
        configuration=args.config,
        case_ids=case_ids,
        repeats=args.repeats,
        out_dir=args.out,
    )
    lines = [
        f"live execution recorded in {args.out} (configuration {args.config}, model {record['model']}, "
        f"tool loop observed: {record['tool_loop_observed']})"
    ] + [
        f"  {e['case_id']} repeat {e['repeat']}: {e['status']}" for e in record["episodes"]
    ]
    _emit({"ok": True, "run": record}, args.json, "\n".join(lines))
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    protected = "--evaluator" in arguments
    try:
        args = parser.parse_args(arguments)
    except InvalidInputError as error:
        # No namespace exists yet: `--json` is looked for in the arguments.
        return _report(_evaluator_failure(error) if protected else error, "--json" in arguments)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_OK
    try:
        if args.evaluator:
            if arguments[0] != "--evaluator" or handler not in (_init, _import_ml, _assess, _compare, _report_command, _decide):
                raise evaluator.refusal("config")
            with evaluator.entry_point():
                return handler(args)
        return handler(args)
    except Exception as error:
        failure = coded_error(error)
    return _report(_evaluator_failure(failure) if protected else failure, getattr(args, "json", False))


def _evaluator_failure(failure: HypotrailError) -> HypotrailError:
    # Command diagnostics can contain argument values or fields read from a private payload.
    if failure.code == "RANKING_HELD_OUT_REFUSED":
        return failure
    return HypotrailError(
        failure.code, "The protected evaluator command failed", stage=failure.stage, exit_code=failure.exit_code
    )


def _print_warnings(warnings) -> None:
    for warning in warnings:
        print(f"{warning['code']}: {warning['message']}", file=sys.stderr)


def _report(failure: HypotrailError, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": failure.to_dict()}, indent=2))
    print(f"{failure.code} [{failure.stage}]: {failure.message}", file=sys.stderr)
    return failure.exit_code
