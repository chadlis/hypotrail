"""Run an admitted historical development proof in the offline worker."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_hosted_tabular import bounded, verified_study
from verify_tabular_choices import replay_previews
from verify_tabular_comparison import SELECTION_READER, replay_comparisons
from verify_tabular_diagnostics import replay_flags
from verify_tabular_ebm import replay_ebm


VERDICTS = {
    "tabular-ebm": "T15B_EBM_PASS",
    "tabular-diagnostics": "T15C_FLAGS_PASS",
    "tabular-comparison": "T16_COMPARISONS_PASS",
    "tabular-previews": "T17_PREVIEWS_PASS",
}
ORACLE_PROFILES = {"tabular-comparison", "tabular-previews"}


def replay(profile, source, workload, assignment, export, pin, *, oracle=None):
    expected = VERDICTS.get(profile)
    if expected is None or (profile in ORACLE_PROFILES) != (oracle is not None):
        raise ValueError("Unknown development proof")
    with verified_study(source, workload, assignment, export, pin) as (command, reader, study, counts, unit):
        rows, folds = counts["development_rows"], counts["folds"]
        if profile == "tabular-ebm":
            actual = replay_ebm(command, study, rows=rows, folds=folds, unit=unit)
        elif profile == "tabular-diagnostics":
            actual = replay_flags(command, reader, study, rows=rows, folds=folds, unit=unit)
        elif profile == "tabular-previews":
            actual = replay_previews(command, study, rows=rows, unit=unit, expected=oracle)
        else:
            def read_selection(root, identifiers):
                return reader(SELECTION_READER, root, *identifiers)

            actual = replay_comparisons(command, read_selection, study, rows=rows, folds=folds, unit=unit, oracle=oracle)
        if actual != expected:
            raise ValueError("Unexpected development proof verdict")
    return expected


def main(argv):
    try:
        profile, source, workload, assignment, export, pin, *inputs = argv
        oracle = None
        if profile in ORACLE_PROFILES:
            oracle_path, = inputs
            oracle = json.loads(bounded(Path(oracle_path)))
        elif inputs:
            raise ValueError("Unexpected development proof inputs")
        verdict = replay(profile, Path(source).resolve(), Path(workload), Path(assignment), Path(export), pin, oracle=oracle)
    except Exception:
        print("TABULAR_DEVELOPMENT_REFUSED", file=sys.stderr)
        return 1
    print(verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
