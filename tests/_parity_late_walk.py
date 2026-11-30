"""A synthetic Auto MPG Study for the shared parity walk past the exploration (T19b), and its writers."""

import csv
import hashlib
import json

from _study_helpers import EXAMPLES, run_cli
from test_tabular_init import initialize
from test_tabular_run import authorize_export

FOLDS = 5
SEALED = 4


def _rows():
    rows = []
    for power in range(10):
        for mass in range(10):
            fold = mass // 2 + 1  # contiguous blocks of model year
            rows.append({
                "row_id": f"synthetic-{power}-{mass}", "fold": fold,
                "mpg": round(10 + power + 2 * mass + (power - 4.5) ** 2 + (mass - 4.5) ** 2, 3),
                "cylinders": 4 + 2 * (power % 3), "displacement": 100 + 10 * power,
                "horsepower": 40 + power ** 3, "weight": 1500 + 10 * mass + power,
                "acceleration": 15, "model_year": 70 + fold, "origin": str(1 + power % 3), "car_name": "synthetic",
            })
    return rows


def late_walk_study(tmp_path, monkeypatch):
    """A fresh Study with 100 development rows in five folds and four sealed rows, and its authorized export."""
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
