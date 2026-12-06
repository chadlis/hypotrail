"""Make the inputs of a local Auto MPG demo from the public UCI file: an assignment, a Workload copy that pins it,
and the pinned development and final-test exports.

The real assignment of the Workload is private (its SHA-256 is in `examples/auto_mpg/workload.json`). This script
draws its own instead, so a demo Study shows the journey with figures that differ from the approved reference's.
The exports follow the T13 producer's line transform (`scripts/parity/run_hosted_tabular_final.py`): physical line
order, `?` read as empty, `row_id` = `L{line number}`.

Usage: python scripts/demo/make_inputs.py SOURCE OUT_DIR
"""

import csv
import hashlib
import io
import json
import random
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "auto_mpg"
COLUMNS = ("mpg", "cylinders", "displacement", "horsepower", "weight", "acceleration", "model_year", "origin", "car_name")
FIELDS = re.compile(r'"((?:[^"]|"")*)"|(\S+)')
FINAL_TEST = 80
FOLDS = 5
SEED = "hypotrail-demo-1"


def parse(source: bytes) -> dict[int, list[str]]:
    rows = {}
    for number, line in enumerate(source.decode("utf-8").split("\n"), 1):
        if not line.strip():
            continue
        fields = [bare or quoted.replace('""', '"') for quoted, bare in FIELDS.findall(line.rstrip("\r"))]
        if len(fields) != len(COLUMNS):
            raise SystemExit(f"Line {number} has {len(fields)} fields, expected {len(COLUMNS)}.")
        rows[number] = ["" if field == "?" else field for field in fields]
    return rows


def assignment(rows: dict[int, list[str]]) -> dict[int, str]:
    """80 lines drawn at random for the final test; the rest in five folds of consecutive model years."""
    numbers = sorted(rows)
    final = set(random.Random(SEED).sample(numbers, FINAL_TEST))
    development = sorted((n for n in numbers if n not in final), key=lambda n: (int(rows[n][6]), n))
    folds = {n: "" for n in final}
    years = sorted({int(rows[n][6]) for n in development})
    # Whole model years per fold, cut where the cumulative count crosses each fifth.
    count = {year: sum(1 for n in development if int(rows[n][6]) == year) for year in years}
    fold, seen, of_year = 1, 0, {}
    for year in years:
        of_year[year] = fold
        seen += count[year]
        if seen >= fold * len(development) / FOLDS and fold < FOLDS:
            fold += 1
    for n in development:
        folds[n] = str(of_year[int(rows[n][6])])
    return folds


def export(rows: dict[int, list[str]], folds: dict[int, str], final: bool) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("row_id", "fold", *COLUMNS))
    for n in sorted(rows):
        if (folds[n] == "") == final:
            writer.writerow((f"L{n}", folds[n], *rows[n]))
    return out.getvalue().encode()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    source_path, out = Path(argv[0]), Path(argv[1]).resolve()
    source = source_path.read_bytes()
    lock = json.loads((EXAMPLE / "uci-data-sources.lock.json").read_bytes())["sources"][0]
    if hashlib.sha256(source).hexdigest() != lock["sha256"]:
        raise SystemExit(f"{source_path} is not the pinned UCI Auto MPG file ({lock['download_url']}).")
    rows = parse(source)
    folds = assignment(rows)
    memberships = ("row_id,partition,fold\n" + "".join(
        f"L{n},{'public_check' if folds[n] == '' else 'dev'},{folds[n]}\n" for n in sorted(rows)
    )).encode()
    examples = out / "examples" / "auto_mpg"
    examples.mkdir(parents=True, exist_ok=True)
    declaration = json.loads((EXAMPLE / "workload.json").read_bytes())
    declaration["memberships"] = {
        "sha256": hashlib.sha256(memberships).hexdigest(), "dev": len(rows) - FINAL_TEST,
        "public_check": FINAL_TEST, "folds": FOLDS,
    }
    (examples / "workload.json").write_text(json.dumps(declaration, indent=1) + "\n", encoding="utf-8")
    for name in ("uci-data-sources.lock.json",):
        shutil.copyfile(EXAMPLE / name, examples / name)
    shutil.copytree(EXAMPLE / "licenses", examples / "licenses", dirs_exist_ok=True)
    (out / "assignment.csv").write_bytes(memberships)
    pins = {}
    for name, final in (("development.csv", False), ("final-test.csv", True)):
        data = export(rows, folds, final)
        (out / name).write_bytes(data)
        pins[name] = hashlib.sha256(data).hexdigest()
    env = (
        f"export HYPOTRAIL_TABULAR_DEV_FILE='{out / 'development.csv'}'\n"
        f"export HYPOTRAIL_TABULAR_DEV_SHA256={pins['development.csv']}\n"
        f"export HYPOTRAIL_TABULAR_FINAL_FILE='{out / 'final-test.csv'}'\n"
        f"export HYPOTRAIL_TABULAR_FINAL_SHA256={pins['final-test.csv']}\n"
    )
    (out / "env.sh").write_text(env, encoding="utf-8")
    sizes = {fold: sum(1 for value in folds.values() if value == fold) for fold in map(str, range(1, FOLDS + 1))}
    print(f"Inputs in {out}: {len(rows) - FINAL_TEST} development rows in folds {sizes}, {FINAL_TEST} final-test rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
