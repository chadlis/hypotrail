"""A synthetic Auto MPG Study for the shared parity walk past the exploration (T19b), and its writers."""

import csv
import hashlib
import json
import random

from _study_helpers import EXAMPLES, run_cli
from test_tabular_init import initialize
from test_tabular_run import authorize_export

FOLDS = 5
SEALED = 4


def _rows():
    """400 invented rows whose linear fit misses a curve in horsepower and in weight, under per-year offsets.

    The offsets make the folds' errors spread, so the linear model stays within one standard error of the EBM while
    the diagnostics flag both curves, as on the reference's Auto MPG rows; the linear model meets a 10 % criterion.
    """
    cp, cm, noise, shift, grid = 0.5, 0.5, 1.0, 8.0, 20
    shifts = (-1, 0.7, -0.3, 1, -0.4)
    draw = random.Random(3)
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
