"""Replay T13 in an offline worker with previously staged and pinned inputs."""

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile

# Python's isolated script mode leaves the script directory off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_hosted_journey import BOOTSTRAP
from verify_tabular_development import match_reference, replay_development, verify_development


LIMIT = 1024 * 1024


def bounded(path):
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if not 0 < len(data) <= LIMIT:
        raise ValueError("Unexpected hosted input size")
    return data


@contextmanager
def verified_study(source, workload, assignment, export, export_pin, *, nested_cli=False, timeout=30):
    """Initialize an offline Study after verifying the development-only inputs."""
    declaration = json.loads(bounded(workload))
    membership = declaration["memberships"]
    assignment_bytes, export_bytes = bounded(assignment), bounded(export)
    counts = verify_development(
        assignment_bytes, export_bytes, assignment_sha256=membership["sha256"],
        export_sha256=export_pin, columns=declaration["columns"],
    )
    if counts != {"development_rows": membership["dev"], "folds": membership["folds"]}:
        raise ValueError("Unexpected development cardinality")

    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        scratch = Path(directory)
        examples = scratch / "examples"
        workload = examples / "auto_mpg/workload.json"
        workload.parent.mkdir(parents=True)
        workload.write_text(json.dumps(declaration), encoding="utf-8")
        assignment = scratch / "assignment.csv"
        assignment.write_bytes(assignment_bytes)
        export = scratch / "development.csv"
        export.write_bytes(export_bytes)
        study = scratch / "study"
        environment = {
            "HOME": directory, "LANG": "C.UTF-8",
            "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
            "HYPOTRAIL_TABULAR_DEV_FILE": str(export),
            "HYPOTRAIL_TABULAR_DEV_SHA256": export_pin,
        }
        if nested_cli:
            # The isolated bootstrap imports directly. Advance's children use python -m.
            environment.update(PYTHONPATH=str(source), PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")

        def invoke(program, *args):
            with tempfile.TemporaryFile(dir=scratch) as output:
                subprocess.run(
                    [sys.executable, "-I", "-B", "-c", program, source, str(LIMIT + 1), *args],
                    cwd=scratch, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                    env=environment, timeout=timeout, check=True,
                )
                output.seek(0)
                raw = output.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError("Unexpected hosted candidate output size")
            return json.loads(raw)

        def command(*args):
            return invoke(BOOTSTRAP, *args, "--json")

        initialized = command("init", "--workload", "auto_mpg", "--examples-dir", examples,
                              "--study", study, "--memberships-file", assignment)
        if initialized["ok"] is not True:
            raise ValueError("Candidate Study was not initialized")
        yield command, invoke, study, counts, declaration["target_unit"]


def replay(source, workload, assignment, export, export_pin, expected):
    with verified_study(source, workload, assignment, export, export_pin) as (command, _, study, counts, unit):
        summary = replay_development(command, study, rows=counts["development_rows"], unit=unit)
        return match_reference(summary, expected)


def main(argv):
    try:
        source, workload, assignment, export, pin, baseline, linear = argv
        result = replay(Path(source).resolve(), Path(workload), Path(assignment), Path(export),
                        pin, {"mean_baseline": baseline, "linear": linear})
    except Exception:
        print("TABULAR_DEVELOPMENT_REFUSED", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
