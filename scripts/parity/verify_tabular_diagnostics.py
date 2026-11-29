"""Check the two pinned T15c diagnostic names without emitting their values."""

from verify_tabular_development import replay_development


READER = """
import json
from pathlib import Path
import resource
import sys

source, limit, study, linear, baseline, unit = sys.argv[1:]
limit = int(limit)
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
sys.path.insert(0, source)
from hypotrail.core.write_journal import write_sequence
from hypotrail.ml.tabular.diagnostics import read_development

study = Path(study)
sequence = write_sequence(study)
result = read_development(study, linear_assessment_id=linear, baseline_assessment_id=baseline, partition="dev")
flags = [(flag["check"], flag["feature"]) for flag in result["linear_checks"]["flags"] if flag["feature"] is not None]
if (
    result["unit"] != unit or write_sequence(study) != sequence
    or flags != [("nonlinearity", "horsepower"), ("nonlinearity", "weight")]
):
    raise ValueError("Reference diagnostic flags did not match")
print(json.dumps({"matched": True}))
"""


def replay_flags(command, reader, study, *, rows, folds, unit):
    """Replay the T13 development writers and check T15c through a bounded reader."""
    if type(rows) is not int or type(folds) is not int or not 2 <= folds <= rows:
        raise ValueError("Unexpected development cardinality")
    configurations, assessments = {}, {}

    def record(*args):
        result = command(*args)
        if args[0] == "run":
            configurations[result["observation_set_id"]] = args[args.index("--config") + 1]
        elif args[0] == "assess":
            observation = args[args.index("--observations") + 1]
            identifier = result["assessment"]["assessment_id"]
            if not isinstance(identifier, str) or not identifier or identifier in assessments.values():
                raise ValueError("Invalid development Assessment identity")
            assessments[configurations[observation]] = identifier
        return result

    replay_development(record, study, rows=rows, unit=unit)
    result = reader(READER, study, assessments["linear"], assessments["mean_baseline"], unit)
    if not isinstance(result, dict) or result.keys() != {"matched"} or result["matched"] is not True:
        raise ValueError("Reference diagnostic flags did not match")
    return "T15C_FLAGS_PASS"
