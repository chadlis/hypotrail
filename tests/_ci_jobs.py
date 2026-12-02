"""Which CI job of `.github/workflows/tests.yml` runs a test file: the one place that splits the suite between two jobs.

The branch walk of the guided chat (`test_parity_branch_*.py`) walks every branch of the journey on the real CLI and takes
longer than the rest of the suite put together on one worker, so it runs in its own job, `branch-walk`, beside `pytest`.
`conftest.py` marks its tests `branch_walk`; `pytest` deselects that mark and `branch-walk` selects it.
"""

from fnmatch import fnmatch
from pathlib import PurePath

BRANCH_WALK = "branch_walk"
BRANCH_WALK_FILES = "test_parity_branch_*.py"


def in_branch_walk(path) -> bool:
    return fnmatch(PurePath(path).name, BRANCH_WALK_FILES)
