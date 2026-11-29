"""Run an admitted historical development proof in the offline worker."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_hosted_tabular import verified_study
from verify_tabular_diagnostics import replay_flags
from verify_tabular_ebm import replay_ebm


VERDICTS = {"tabular-ebm": "T15B_EBM_PASS", "tabular-diagnostics": "T15C_FLAGS_PASS"}


def replay(profile, source, workload, assignment, export, pin):
    expected = VERDICTS.get(profile)
    if expected is None:
        raise ValueError("Unknown development proof")
    with verified_study(source, workload, assignment, export, pin) as (command, reader, study, counts, unit):
        rows, folds = counts["development_rows"], counts["folds"]
        if profile == "tabular-ebm":
            actual = replay_ebm(command, study, rows=rows, folds=folds, unit=unit)
        else:
            actual = replay_flags(command, reader, study, rows=rows, folds=folds, unit=unit)
        if actual != expected:
            raise ValueError("Unexpected development proof verdict")
    return expected


def main(argv):
    try:
        profile, source, workload, assignment, export, pin = argv
        verdict = replay(profile, Path(source).resolve(), Path(workload), Path(assignment), Path(export), pin)
    except Exception:
        print("TABULAR_DEVELOPMENT_REFUSED", file=sys.stderr)
        return 1
    print(verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
