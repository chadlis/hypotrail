"""Replay T18's final test in the offline worker of the protected job, and print only a fixed verdict.

No final-test export is stored anywhere (D-459, as the simple lane of the T18 decision on chadlis/hypotrail#75
reads it). This job holds the public UCI Auto MPG file, pinned by the SHA-256 of
`examples/auto_mpg/uci-data-sources.lock.json`, the private T11 assignment and the pinned T13 development export.
Inside this one process tree it:

1. proves that its line transform is the T13 producer's, by rebuilding the pinned development export byte for
   byte from the source file;
2. selects the final-test lines in memory with the same transform, and writes them only to the worker's private
   temporary directory, which the offline container keeps in memory and removes;
3. proves that the exact candidate keeps the final test sealed: before an opening, `run ml` on `public_check` is
   refused, and a proxy opening is refused;
4. runs the candidate's opened final test end to end on those rows, through its CLI writers (two fits, two
   Assessments, one Comparison, three Exposures), with the opening authority substituted in that one process since
   the replay may not record the person's `human` Decision (#430), and compares only the five aggregates the
   approved reference shows.

It prints one of two fixed words. No row, prediction, error or aggregate value leaves the process.
"""

from contextlib import contextmanager
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

# Python's isolated script mode leaves the script directory off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_hosted_journey import BOOTSTRAP
from run_hosted_tabular import bounded
from verify_tabular_development import verify_development

PASS = "T18_FINAL_PASS"
REFUSED = "T18_FINAL_REFUSED"
COLUMNS = ("mpg", "cylinders", "displacement", "horsepower", "weight", "acceleration", "model_year", "origin", "car_name")
FIELDS = re.compile(r'"((?:[^"]|"")*)"|(\S+)')
# The aggregates the approved reference shows for the final test, in this order (step 13 and 14 of the twin).
AGGREGATES = ("chosen_mae", "baseline_mae", "reduction", "reduction_low", "reduction_high")
TOLERANCE = 1e-9
LIMIT = 1024 * 1024

# Runs in the candidate's own interpreter, on the scratch Study. The replay records no `human` Decision: the opening
# authority is the person's alone (#430). It substitutes the candidate's `final_test.opening` for this one process, so
# that the exact writers of the opened final test run end to end: the two fits, the two Assessments and the one
# Comparison through the CLI, with their Exposures. It prints the aggregates to the trusted parent's pipe only.
FINAL_READER = """
import contextlib
import io
import json
import sys
from pathlib import Path

source = sys.argv.pop(1)
sys.argv.pop(1)
sys.path.insert(0, source)
from hypotrail import cli
from hypotrail.ml.tabular import final_test

study, chosen, sequence = sys.argv[1], sys.argv[2], int(sys.argv[3])
final_test.opening = lambda *_: final_test.Opening("hosted-replay-authority", chosen, sequence)


def command(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main([*map(str, args), "--json"])
    result = json.loads(out.getvalue())
    if code != 0 or result.get("ok") is not True:
        raise SystemExit(1)
    return result


def current():
    return command("status", "--study", study)["write_sequence"]


observations = {}
for name in (chosen, "mean_baseline"):
    run = command("run", "ml", "--study", study, "--config", name, "--partition", "public_check",
                  "--request-id", f"parity-final-{name}", "--read-sequence", current())
    observations[name] = run["observation_set_id"]
assessments = {}
for name, identifier in observations.items():
    assessments[name] = command("assess", "--study", study, "--observations", identifier, "--scorer", "regression_mae_v1",
                                "--references", "tabular_dev", "--read-sequence", current())["assessment"]
compared = command("compare", "--study", study, "--control", assessments["mean_baseline"]["assessment_id"],
                   "--candidate", assessments[chosen]["assessment_id"], "--read-sequence", current())["comparison"]
status = command("status", "--study", study)
reduction = compared["tabular"]["relative_reductions"]["mae"]
mae = {name: record["metrics"][0] for name, record in assessments.items()}
print(json.dumps({
    "rows": compared["coverage"]["paired"], "exposures": status["exposures"]["recorded_in_this_study"],
    "metric": [mae[name]["id"] for name in mae], "chosen_mae": mae[chosen]["value"],
    "baseline_mae": mae["mean_baseline"]["value"], "comparison_mae": compared["tabular"]["models"]["candidate"]["mae"],
    "reduction": reduction["point"], "reduction_low": reduction["low"], "reduction_high": reduction["high"],
}))
"""


def _require(condition):
    if not condition:
        raise ValueError("Final replay refused")


def _members(assignment):
    rows = list(csv.reader(io.StringIO(assignment.decode("utf-8"), newline=""), strict=True))
    _require(rows and rows[0] == ["row_id", "partition", "fold"])
    development, final = {}, []
    for row_id, partition, fold in rows[1:]:
        _require(re.fullmatch(r"L[1-9][0-9]*", row_id) is not None)
        if partition == "dev":
            development[row_id] = fold
        else:
            _require(partition == "public_check" and fold == "")
            final.append(row_id)
    _require(len(development) + len(final) == len(rows) - 1)
    return development, final


def export_lines(source, members):
    """Rebuild export bytes as the T13 producer does: physical line order, `?` read as empty, no source header."""
    wanted = {int(key[1:]): fold for key, fold in members.items()}
    lines = source.split(b"\n")
    _require(max(wanted) <= len(lines))
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("row_id", "fold", *COLUMNS))
    for number in sorted(wanted):
        line = lines[number - 1].decode("utf-8").rstrip("\r")
        fields = [bare or quoted.replace('""', '"') for quoted, bare in FIELDS.findall(line)]
        _require(len(fields) == len(COLUMNS))
        writer.writerow((f"L{number}", wanted[number], *("" if field == "?" else field for field in fields)))
    return output.getvalue().encode()


@contextmanager
def _scratch(source_root, declaration, assignment, development, final):
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        scratch = Path(directory)
        (scratch / "examples/auto_mpg").mkdir(parents=True)
        (scratch / "examples/auto_mpg/workload.json").write_text(json.dumps(declaration), encoding="utf-8")
        files = {}
        for name, data in (("assignment.csv", assignment), ("development.csv", development), ("final.csv", final)):
            (scratch / name).write_bytes(data)
            files[name] = scratch / name
        environment = {
            "HOME": directory, "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
            "HYPOTRAIL_TABULAR_DEV_FILE": str(files["development.csv"]),
            "HYPOTRAIL_TABULAR_DEV_SHA256": hashlib.sha256(development).hexdigest(),
            "HYPOTRAIL_TABULAR_FINAL_FILE": str(files["final.csv"]),
            "HYPOTRAIL_TABULAR_FINAL_SHA256": hashlib.sha256(final).hexdigest(),
        }

        def invoke(program, *args, ok=True):
            with tempfile.TemporaryFile(dir=scratch) as output:
                done = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", program, source_root, str(LIMIT + 1), *map(str, args)],
                    cwd=scratch, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                    env=environment, timeout=120, check=False,
                )
                output.seek(0)
                raw = output.read(LIMIT + 1)
            _require(len(raw) <= LIMIT and (done.returncode == 0) == ok)
            return json.loads(raw)

        yield scratch, invoke


def replay(source_root, workload, assignment, development, source, *, development_pin, source_pin, expected):
    declaration = json.loads(workload)
    membership = declaration["memberships"]
    counts = verify_development(
        assignment, development, assignment_sha256=membership["sha256"], export_sha256=development_pin,
        columns=declaration["columns"],
    )
    _require(counts == {"development_rows": membership["dev"], "folds": membership["folds"]})
    _require(hashlib.sha256(source).hexdigest() == source_pin)
    dev_members, final_members = _members(assignment)
    _require(len(final_members) == membership["public_check"] > 0)
    _require(export_lines(source, dev_members) == development)
    final = export_lines(source, dict.fromkeys(final_members, ""))

    with _scratch(source_root, declaration, assignment, development, final) as (scratch, invoke):
        def command(*args, ok=True):
            return invoke(BOOTSTRAP, *args, "--json", ok=ok)

        study = scratch / "study"
        _require(command("init", "--workload", "auto_mpg", "--examples-dir", scratch / "examples", "--study", study,
                         "--memberships-file", scratch / "assignment.csv")["ok"] is True)
        attempts = {}
        for index, configuration in enumerate(("mean_baseline", "linear")):
            result = command("run", "ml", "--study", study, "--config", configuration, "--partition", "dev",
                             "--request-id", f"parity-{configuration}", "--read-sequence", 2 + 2 * index)
            attempts[configuration] = result["attempt"]["attempt_id"]
        sealed = command("run", "ml", "--study", study, "--config", "linear", "--partition", "public_check",
                         "--request-id", "parity-final-sealed", "--read-sequence", 6, ok=False)
        _require(sealed["error"]["code"] == "PUBLIC_CHECK_REFUSED")
        proxy = command("decide", "--study", study, "--author", "proxy", "--source", "Hosted parity verification",
                        "--question-id", "journey:final_test", "--option-id", "continue",
                        "--question", "Do you open the holdout (final test) now, once?", "--option", "Open the final test",
                        "--artifact", attempts["linear"], "--request-id", "parity-final-proxy", "--read-sequence", 6, ok=False)
        _require(proxy["error"]["code"] == "INVALID_ARGUMENTS")
        _require(command("status", "--study", study)["exposures"]["recorded_in_this_study"] == 0)

        measured = invoke(FINAL_READER, study, "linear", 7)
    _require(measured.pop("rows") == membership["public_check"] and measured.pop("exposures") == 3)
    _require(measured.pop("metric") == ["mae", "mae"] and measured.pop("comparison_mae") == measured["chosen_mae"])
    _require(set(measured) == set(AGGREGATES))
    _require(all(isinstance(measured[name], float) and math.isfinite(measured[name]) for name in AGGREGATES))
    _require(all(abs(measured[name] - value) <= TOLERANCE for name, value in zip(AGGREGATES, expected, strict=True)))
    return PASS


def main(argv):
    try:
        source_root, workload, assignment, development, development_pin, source, source_pin, *expected = argv
        _require(len(expected) == len(AGGREGATES))
        verdict = replay(
            str(Path(source_root).resolve()), bounded(Path(workload)), bounded(Path(assignment)),
            bounded(Path(development)), bounded(Path(source)), development_pin=development_pin, source_pin=source_pin,
            expected=[float(value) for value in expected],
        )
    except Exception:
        print(REFUSED, file=sys.stderr)
        return 1
    print(verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
