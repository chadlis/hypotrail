"""A synthetic Auto MPG Study for the shared parity walk past the exploration (T19b), and its writers."""

import csv
import hashlib
import json
import random
import re
from pathlib import Path

from _study_helpers import EXAMPLES, run_cli
from test_tabular_init import initialize
from test_tabular_run import authorize_export

from hypotrail.ml.tabular import explore

FOLDS = 5
SEALED = 40
SAMPLE_SEED = "6f4a89106655ef82"


def _rows(seed=3):
    """400 invented rows whose linear fit misses a curve in horsepower and in weight, under per-year offsets.

    The offsets make the folds' errors spread, so the linear model stays within one standard error of the EBM while
    the diagnostics flag both curves, as on the reference's Auto MPG rows; the linear model meets a 10 % criterion.
    """
    cp, cm, noise, shift, grid = 0.5, 0.5, 1.0, 8.0, 20
    shifts = (-1, 0.7, -0.3, 1, -0.4)
    draw = random.Random(seed)
    rows = []
    for i in range(grid):
        for j in range(grid):
            power, mass = 9 * i / (grid - 1), 9 * j / (grid - 1)
            fold = (i + j) % FOLDS + 1  # one model year per fold
            rows.append({
                "row_id": f"synthetic-{i}-{j}", "fold": fold,
                "mpg": round(10 + 3 * power + 2 * mass + cp * (power - 4.5) ** 2 + cm * (mass - 4.5) ** 2 + draw.gauss(0, noise) + shift * shifts[fold - 1], 3),
                "cylinders": 4 + 2 * (i % 3), "displacement": 100 + 10 * ((3 * i + j) % 10),
                "horsepower": round(40 + power ** 3, 3), "weight": round(1500 + 10 * mass + power, 3),
                "acceleration": 15, "model_year": 70 + fold, "origin": str(1 + i % 3), "car_name": "synthetic",
            })
    return rows


def late_walk_study(tmp_path, monkeypatch):
    """A fresh Study with 400 development rows in five folds and four sealed rows, and its authorized export."""
    examples = tmp_path / "inputs" / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    rows = _rows()
    memberships = ("row_id,partition,fold\n" + "".join(f"{row['row_id']},dev,{row['fold']}\n" for row in rows) + "".join(
        f"synthetic-sealed-{index},public_check,\n" for index in range(SEALED)
    )).encode()
    assignment = tmp_path / "inputs" / "assignment.csv"
    assignment.write_bytes(memberships)
    declaration["memberships"] = {
        "sha256": hashlib.sha256(memberships).hexdigest(), "dev": len(rows), "public_check": SEALED, "folds": FOLDS,
    }
    workload = directory / "workload.json"
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    study = tmp_path / "study"
    initialize((examples, workload, assignment), study)
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(reversed(rows))
    authorize_export(monkeypatch, export)
    # The sealed rows follow the same invented law; only the opened final test's fits read them.
    final = tmp_path / "final.csv"
    sealed = [
        {**row, "row_id": f"synthetic-sealed-{index}", "fold": ""}
        for index, row in enumerate(_rows(seed=11)[index * 10 + 3] for index in range(SEALED))
    ]
    with final.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(sealed)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_FINAL_FILE", str(final))
    monkeypatch.setenv("HYPOTRAIL_TABULAR_FINAL_SHA256", hashlib.sha256(final.read_bytes()).hexdigest())
    # A Study derives its step 1 sample seed from its own stamp, new at each walk: the walk pins one, so the kept
    # reads and the parity records hold the same eight rows from one walk to the next.
    monkeypatch.setattr(explore, "sample_seed", lambda *_: SAMPLE_SEED)
    return study


def late_walk_development_study(tmp_path, monkeypatch):
    """Prepare the Layer 2 walk from Development with the same declared partition sizes."""
    examples = tmp_path / "inputs" / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    rows = _rows()
    memberships = ("row_id,partition,fold\n" + "".join(f"{row['row_id']},dev,{row['fold']}\n" for row in rows) + "".join(
        f"synthetic-sealed-{index},public_check,\n" for index in range(SEALED)
    )).encode()
    assignment = tmp_path / "inputs" / "assignment.csv"
    assignment.write_bytes(memberships)
    declaration["memberships"] = {
        "sha256": hashlib.sha256(memberships).hexdigest(), "dev": len(rows), "public_check": SEALED, "folds": FOLDS,
    }
    workload = directory / "workload.json"
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    study = tmp_path / "study"
    initialize((examples, workload, assignment), study)
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(reversed(rows))
    authorize_export(monkeypatch, export)
    return study


def read_pause(study, *selectors):
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", *selectors, "--json")
    assert code == 0 and err == "", raw
    return json.loads(raw)


def answer(study, read, *, option, value=None, words=(), request_id):
    """Record the person's reply to the pause of `read` through `journey answer`."""
    channel = "chat_relayed" if words else "chat_choice"
    arguments = [
        "journey", "answer", "--study", study, "--pause", read["pause"]["id"], "--option", option,
        "--channel", channel, "--read-sequence", read["write_sequence"], "--request-id", request_id, "--json",
    ]
    if value is not None:
        arguments += ["--value", value]
    for text in words:
        arguments += ["--words", text]
    code, raw, err = run_cli(*arguments)
    assert err == "", err
    return code, json.loads(raw)


def advance(study, sequence, request_id):
    code, raw, err = run_cli(
        "journey", "advance", "--study", study, "--read-sequence", sequence, "--request-id", request_id, "--json",
    )
    assert err == "", err
    return code, json.loads(raw)


# The kept states of the approved twin this walk reaches, in order, with the reply that leaves each one: an answer
# (`continue`, `adopt`, or a choice value then `adopt`) or `advance` for work that waits for no answer.
STATES = (
    ("01-discover_data", "continue"), ("02-prediction_time-pause", "adopt"),
    ("03-feature_availability-pause", "adopt"), ("04-split-pause", "adopt+advance"),
    ("05-error_metric-pause", "adopt"), ("06-success_criterion-pause", "0.1"),
    ("07-structural_eda-run", "advance"), ("08-preprocessing-pause", "adopt"), ("09-train_eda-run", "advance"),
    ("10-train_eda-read", "continue"), ("11-models-run", "advance"), ("12-model_variant-pause", "adopt"),
    ("12b-model_variant-run", "advance"), ("13-model_choice-run", "advance"), ("14-model_choice-pause", "linear"),
    ("15-final_test-run", None), ("16-final_test-pause", "adopt+advance"), ("17-conclusion-pause", "adopt_model"),
    ("18-done", None),
)
KEPT_STATES = tuple(state for state, _ in STATES if state != "12b-model_variant-run")
# The kept states the twin also captured with its What if view open (tests/fixtures/parity/reference-en/*@whatif.json)
# once the Comparisons are registered.
WHATIF_STATES = ("14-model_choice-pause", "18-done")
# The value the chat picks at a sealed choice of the approved twin, whose kept view shows the proposal of that pick.
SELECTED = {"06-success_criterion-pause": "0.1", "14-model_choice-pause": "linear"}
# The words the person types in the approved twin (spec v2 §1.4, steps 12 to 14).
MODEL_CHOICE_WORDS = "Yes, I adopt the linear model, because it is the simplest within one standard error of the best."
WORDS = {
    "14-model_choice-pause": MODEL_CHOICE_WORDS,
    "16-final_test-pause": "Yes, I open the final test now, because my choices are fixed.",
    "17-conclusion-pause": "Yes, I adopt the linear model, because the criterion fixed in advance is met on the final test, with its limits.",
}


def record_panel_sample(study, sequence):
    """Step 1's sample as the panel records it when step 1 reads a Data view without one (`writeSample` in
    clients/vscode/src/journey/handlers/writes.ts): the twin's panel had drawn it before the step 1 capture."""
    code, raw, err = run_cli(
        "explore", "--study", study, "--analysis", "data_card", f"--request-id=panel-data-card-{sequence}",
        f"--read-sequence={sequence}", "--json",
    )
    assert code == 0 and err == "", raw


def walk(study, observe=lambda state, read: None, *, panel=False):
    """Yield `(state, read, reply)` at each kept state, then `("after", read, None)`; every write goes through the CLI.

    `observe(state, read)` runs at each state before its reply, while the Study is still in that state. With `panel`,
    the panel's own write of step 1 runs first, as the kept reads show the Study the panel draws.
    """
    for number, (state, action) in enumerate(STATES, 1):
        read = read_pause(study)
        if panel and state == "01-discover_data":
            record_panel_sample(study, read["write_sequence"])
            read = read_pause(study)
        observe(state, read)
        if action is None:  # a state read twice, or the end: nothing waits for a reply
            yield state, read, None
            continue
        if action == "advance":
            code, reply = advance(study, read["write_sequence"], f"synthetic-parity-walk-{number}")
        else:
            value = None if action in ("continue", "adopt", "adopt+advance") else action
            option = "continue" if action == "continue" else "adopt"
            words = (WORDS[state],) if state in WORDS else ()
            code, reply = answer(
                study, read, option=option, value=value, words=words, request_id=f"synthetic-parity-walk-{number}",
            )
            if code == 0 and action == "adopt+advance":
                code, reply = advance(study, reply["write_sequence"], f"synthetic-parity-walk-{number}-work")
        assert code == 0, (state, reply)
        yield state, read, reply
    read = read_pause(study)
    observe("after", read)
    yield "after", read, None


KEPT = Path(__file__).resolve().parent.parent / "clients" / "vscode" / "test" / "cli" / "parity-mpg"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_DIGEST = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
_GIT_COMMIT = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")  # the checkout that wrote a record
_PLACEHOLDER = re.compile(r"(?:[a-z_]+-)?(?:SHA256|UUID|SHORT)")
_SHORT = re.compile(r"\b([a-z_]+)-[0-9a-f]{16}\b")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)")
# The draft's rationale names its Comparison by the first eight characters of its ID.
_RESULT = re.compile(r"\(result [0-9a-f]{8}\)")


_CODE_STATE = {"commit": "COMMIT", "dirty": "DIRTY", "local_code_fingerprint": "FINGERPRINT", "size_bytes": "SIZE"}  # the writing checkout and platform, not the Study


def _rounded(value):
    if isinstance(value, float):
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {key: _CODE_STATE[key] if key in _CODE_STATE else _rounded(item) for key, item in value.items()}
    if isinstance(value, list):
        items = [_rounded(item) for item in value]
        # A list of record IDs alone is ordered by the IDs, which the replacement hides: keep it in a stable order.
        if items and all(isinstance(item, str) and _PLACEHOLDER.fullmatch(item) for item in items):
            items.sort()
        # `status` lists the Attempts by their random IDs: keep them in the order of their requests.
        if items and all(isinstance(item, dict) and "attempt_id" in item and "request_id" in item for item in items):
            items.sort(key=lambda item: item["request_id"])
        return items
    return value


def kept_text(raw: str, study) -> str:
    """A read as kept: record IDs, digests, times and the scratch folder replaced, floats at six significant digits."""
    text = _UUID.sub("UUID", raw.replace(str(study), "SCRATCH"))
    text = _SHORT.sub(r"\1-SHORT", _TIME.sub("TIME", _GIT_COMMIT.sub("COMMIT", _DIGEST.sub("SHA256", text))))
    text = _RESULT.sub("(result SHORT)", text)
    return json.dumps(_rounded(json.loads(text)), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def kept_reads(study, state) -> dict:
    """The reads kept at a state: `status`, the whole `journey` read, as the panel reads it once the chat picked the
    state's selected value, the Data view the panel reads beside it, and at the twin's What if captures the `whatif`
    part the open drawer reads."""
    picked = ("--step", "current", "--value", SELECTED[state]) if state in SELECTED else ()
    reads = {}
    whatif = (("whatif", ("journey", "--study", study, "--part", "whatif", "--json")),) if state in WHATIF_STATES else ()
    for name, arguments in (("status", ("status", "--study", study, "--json")),
                            ("journey", ("journey", "--study", study, "--part", "all", *picked, "--json")),
                            ("data", ("journey", "--study", study, "--part", "data", "--json")), *whatif):
        code, raw, err = run_cli(*arguments)
        assert code == 0 and err == "", (state, name, raw)
        reads[f"{state}.{name}.out"] = kept_text(raw, study)
    return reads


def kept_states(tmp_path, monkeypatch) -> dict:
    """Walk a fresh synthetic Study and return each kept state's reads, by file name."""
    study = late_walk_study(tmp_path, monkeypatch)
    reads = {}
    for _ in walk(study, lambda state, read: reads.update(kept_reads(study, state)) if state in KEPT_STATES else None, panel=True):
        pass
    return reads


if __name__ == "__main__":  # regenerate the kept reads: python tests/_parity_late_walk.py
    import sys
    import tempfile

    import pytest

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as patch:
        made = kept_states(Path(scratch), patch)
    KEPT.mkdir(parents=True, exist_ok=True)
    for old in KEPT.glob("*.out"):
        old.unlink()
    for name, text in made.items():
        (KEPT / name).write_text(text, encoding="utf-8")
