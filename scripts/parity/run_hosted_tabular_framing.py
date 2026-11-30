"""Stage and replay the ten approved Development framing states offline."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

# Python's isolated script mode leaves the script directory off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_hosted_tabular import bounded, verified_study


CAPTURES = (
    ("01-discover_data.json", "0868f6e8c93c46b6ca866e258543ee902ba53c010dfe46889bfbe8720c1f9162"),
    ("02-prediction_time-pause.json", "4580d2d6d5b4365e9683aa56a1c1bb1b0fd78ecacf65b35a068a399306c64e7a"),
    ("03-feature_availability-pause.json", "86efcfa0551f21424c80c5bcd6ae6a6c04c38d8cb127b2848e27991c16a8f2b4"),
    ("04-split-pause.json", "7bcaf6752ee32f881a6eb69195fd87e3b3cf5fb276695e9824bbc97ad5ae7075"),
    ("05-error_metric-pause.json", "a1808a8f7f1acb0c0b2f133a2a247649f686ed533e398fe3ed8369cfb7434b20"),
    ("06-success_criterion-pause.json", "223145c63890d6574a9de1dea40ec718cbe384b93ad2d6017d5a28420f8218f9"),
    ("07-structural_eda-run.json", "4cb3a5db21f84b91a20927e9c009a2a988c98e9c9bff2e3777e1309ca5fd76c9"),
    ("08-preprocessing-pause.json", "56f628ef9b22c3b38bb435ce01dc926fb22b22b6101be66c8578bd57da0c88de"),
    ("09-train_eda-run.json", "043f0305778867172a73087ccfee4039fd8169136bca99e0741356dd26b68343"),
    ("10-train_eda-read.json", "00bdd819f7ed5508f7d84519a46447b3287df30299192fc4a15b403ba0bbab98"),
)
CHAT_CAPTURES = {
    2: ("02-prediction_time.chat.json", "b8d78fbb80fca876dcd61fe82d2e01cd1609dd36975929dd6c32ee96e9367815"),
    3: ("03-feature_availability.chat.json", "f5720835761604c39b3f9e5d4cd622bd962f257c55978950bd845882de27102f"),
    5: ("05-error_metric.chat.json", "4dff003d7df260583c6fd52ef6b03b7f88bd9613e1638ff66c5a4c3f8c4ffba3"),
    8: ("08-preprocessing.chat.json", "32b6e2ff266816c18f582428da65e7a6b37955f762844bb44be743a5391964d7"),
}
ORACLE_SHA256 = "70e26cb274597552ece0bed898cfd83f6542cbac0d84b19c2c61bfd38d03a32c"
VALUES = ("continue", "declared", "keep:[]", "declared", "mae", "mae_reduction:0.1")


class FramingMismatch(ValueError):
    """A served framing state differs from the approved public projection."""


# One replay command runs Step 9's twelve explorations as child processes; give it room.
COMMAND_TIMEOUT = 90
# The only diagnostic a failed replay prints: where it stopped and the class of failure, never a value.
STAGE = ["inputs"]
CAUSES = (
    (FramingMismatch, "mismatch"), (subprocess.TimeoutExpired, "timeout"), (subprocess.CalledProcessError, "exit"),
    (json.JSONDecodeError, "output"), (ValueError, "output"), ((KeyError, TypeError, IndexError), "shape"),
)


def at(stage):
    STAGE[0] = stage


# The exact stages the replay passes through; protected-parity.yml accepts only these.
STAGES = frozenset({
    "inputs", *(f"state-{n:02d}" for n in range(1, 11)), *(f"decide-{n:02d}" for n in (1, 2, 3, 4, 5, 6, 8)),
    "advance-split", "advance-structural_eda", "advance-train_eda",
})
CAUSE_NAMES = ("mismatch", "timeout", "exit", "output", "shape", "other")


def diagnosis(error):
    cause = next((name for kinds, name in CAUSES if isinstance(error, kinds)), "other")
    if STAGE[0] not in STAGES or cause not in CAUSE_NAMES:
        return None
    return f"T19_FRAMING_FAILED stage={STAGE[0]} cause={cause}"


def require(condition):
    if not condition:
        raise FramingMismatch


def _pinned_capture(reference, name, digest):
    raw = bounded(reference / name)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("The public framing capture did not verify")
    return json.loads(raw)


def _explanation(chat):
    return "\n\n".join(block["text"] for block in chat[2]["explain"] if block["k"] == "eng")


def project(reference):
    chats = {number: _pinned_capture(reference, *capture) for number, capture in CHAT_CAPTURES.items()}
    copy = {
        2: {"explain": _explanation(chats[2])},
        3: {"digest": chats[3][0]["parts"][1]["text"], "explain": _explanation(chats[3])},
        5: {"digest": chats[5][0]["parts"][1]["text"]},
        8: {"comparison_option": chats[8][0]["parts"][3]["text"]},
    }
    expected = []
    for number, (name, digest) in enumerate(CAPTURES, 1):
        action = _pinned_capture(reference, name, digest)["summary"]["next_action"]
        pause = action["pause"]
        position = {**pause["position"], "n": number}
        expected.append({
            "recap": action["plan_recap"],
            "pause": {
                "id": position["step_id"], "position": position, "kind": pause["kind"], "question": pause["question"],
                "options": [
                    {"id": option, "label": pause["option_labels"][option], "recommended": option == pause["recommended_option"]}
                    for option in pause["options"]
                ],
            },
        })
        if number in copy:
            expected[-1]["copy"] = copy[number]
    return json.dumps(expected, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def check_pause(response, expected, sequence):
    actual = response["pause"]
    wanted = expected["pause"]
    options = [{key: option[key] for key in ("id", "label", "recommended")} for option in actual["options"]]
    require(
        response["ok"] is True and type(response["write_sequence"]) is int and response["write_sequence"] == sequence
        and response["steps"]["recap"] == expected["recap"]
        and actual["id"] == wanted["id"] and actual["kind"] == wanted["kind"] and actual["question"] == wanted["question"]
        and actual["position"] == wanted["position"]
        and all(type(actual["position"][key]) is int for key in ("n", "total", "completed"))
        and options == wanted["options"] and all(type(option["recommended"]) is bool for option in options)
    )
    for name, text in expected.get("copy", {}).items():
        segments = actual.get(name)
        require(isinstance(segments, list)
                and all(isinstance(segment, dict) and isinstance(segment.get("text"), str) for segment in segments)
                and "".join(segment["text"] for segment in segments) == text)
    return actual


def replay_framing(command, study, expected):
    """Drive the accepted pause path, using only synthetic proxy confirmations in scratch."""
    sequence = 2

    def read(*selectors):
        return command("journey", "--study", study, "--part", "pause", *selectors)

    def adopt(index, value, *selectors):
        nonlocal sequence
        at(f"state-{index + 1:02d}")
        pause = check_pause(read(*selectors), expected[index], sequence)
        value_field = pause.get("value")
        require(value == (value_field["id"] if value_field is not None else "continue"))
        recommendation, = (option for option in pause["options"] if option["recommended"] is True)
        citations = pause["cited_ids"]
        require(
            len(citations) == (3 if index == 7 else 1) and len(set(citations)) == len(citations)
            and sum(bool(re.fullmatch("[0-9a-f]{64}", item)) for item in citations) == 1
            and all(re.fullmatch("(?:exploration-)?[0-9a-f]{64}", item) for item in citations)
        )
        at(f"decide-{index + 1:02d}")
        recorded = command(
            "decide", "--study", study, "--author", "proxy", "--source", "Hosted parity verification",
            "--question-id", f'journey:{pause["id"]}', "--option-id", value,
            "--question", pause["question"], "--option", recommendation["label"],
            "--request-id", f"parity-framing-adopt-{index + 1}", "--read-sequence", str(sequence),
            *(arg for item in citations for arg in ("--artifact", item)),
        )
        decision = recorded["decision"]
        require(recorded["ok"] is True and recorded["replayed"] is False and decision["author"] == "proxy"
                and decision["option_id"] == value and decision["write_sequence"] == sequence + 1)
        sequence += 2

    def advance(step, count, looks):
        nonlocal sequence
        at(f"advance-{step}")
        waiting = read()
        require(waiting["ok"] is True and waiting["pause"] is None and waiting["write_sequence"] == sequence
                and waiting["steps"]["current"]["step"] == step and waiting["ledger"]["target_looks"] == 0)
        completed = command(
            "journey", "advance", "--study", study, "--request-id", f"parity-framing-run-{step}",
            "--read-sequence", str(sequence),
        )
        sequence += 2 * count
        require(completed["ok"] is True and completed["write_sequence"] == sequence
                and [item["command"] for item in completed["ran"]] == ["explore"] * count
                and completed["not_run"] == [] and completed["details_line"] is None)
        require(read()["ledger"]["target_looks"] == looks)

    for index, value in enumerate(VALUES):
        adopt(index, value, *(("--value", "0.1") if index == 5 else ()))
        if index == 3:
            advance("split", 1, 0)

    at("state-07")
    check_pause(read("--step", "structural_eda"), expected[6], sequence)
    advance("structural_eda", 2, 0)
    adopt(7, "draft")
    at("state-09")
    check_pause(read("--step", "train_eda"), expected[8], sequence)
    advance("train_eda", 12, 7)

    # The kept read has Models current (position 10, nine completed) while the picker
    # answers the Exploration step: the current and explicit reads serve that same pause.
    at("state-10")
    read_ready = {"recap": expected[9]["recap"], "pause": {**expected[9]["pause"], "id": "train_eda"}}
    check_pause(read("--step", "train_eda"), read_ready, sequence)
    current = read()
    check_pause(current, read_ready, sequence)
    require(current["steps"]["current"] == {"step": "models", "n": 10} and current["ledger"]["target_looks"] == 7)


def main(argv):
    at("inputs")
    try:
        operation, *args = argv
        if operation == "stage":
            reference, destination = map(Path, args)
            payload = project(reference)
            if hashlib.sha256(payload).hexdigest() != ORACLE_SHA256:
                raise ValueError("The public framing projection did not verify")
            with destination.open("xb") as stream:
                stream.write(payload)
            return 0
        if operation not in ("replay", "probe"):
            raise ValueError("Unknown framing proof mode")
        source, workload, assignment, export, pin, oracle = args
        raw = bounded(Path(oracle))
        if hashlib.sha256(raw).hexdigest() != ORACLE_SHA256:
            raise ValueError("The staged framing projection did not verify")
        expected = json.loads(raw)
        if operation == "probe":
            expected[0]["pause"]["question"] += "!"
        source = Path(source).resolve(strict=True)
        package = source / "hypotrail"
        entry_points = [package / name for name in ("__init__.py", "__main__.py", "cli.py")]
        if package.is_symlink() or any(path.is_symlink() or not path.is_file() for path in entry_points):
            raise ValueError("The candidate entry points were not supplied")
        with verified_study(source, Path(workload), Path(assignment), Path(export), pin,
                            nested_cli=True, timeout=COMMAND_TIMEOUT) as (command, _, study, _, _):
            replay_framing(command, study, expected)
        if operation == "probe":
            raise ValueError("The deliberate mismatch was not detected")
    except Exception as error:
        line = diagnosis(error) if argv[:1] == ["replay"] else None
        if line is not None:
            print(line)
        print("T19_FRAMING_MISMATCH" if isinstance(error, FramingMismatch) else "T19_FRAMING_REFUSED", file=sys.stderr)
        return 1
    print("T19_FRAMING_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
