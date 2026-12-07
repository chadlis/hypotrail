"""Test-suite guard: no test may reach the network.

Every test runs with outbound network access blocked. An attempt is recorded
and raises, and the test fails at teardown unless it asserted the attempt
itself. This is what keeps a model key in the environment from ever leading
to a live call from the default test command (AGENTS.md: live LLM calls are
opt-in and never run in CI). Proxy variables are removed for the same reason:
a proxy on loopback is a way out the loopback allowance would not see.
"""

import shutil
import socket
from fnmatch import fnmatch
from pathlib import Path

import pytest


LOOPBACK = {"127.0.0.1", "::1", "localhost"}

# A proxy on loopback would carry a request out of the machine while the guard,
# which allows loopback, sees only the hop to the proxy. No test gets one.
PROXY_VARIABLES = [
    "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy",
]


class NetworkBlocked(RuntimeError):
    pass


class NetworkGuard:
    def __init__(self):
        self.attempts: list[str] = []
        self.acknowledged = False

    def record(self, what: str):
        self.attempts.append(what)
        raise NetworkBlocked(f"network access attempted in a test: {what}")

    def acknowledge(self):
        """A test that asserts the attempts itself calls this."""
        self.acknowledged = True


def block_network(monkeypatch, guard):
    """Block, through `monkeypatch`, every connection that would leave the machine; `guard` records each attempt."""
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    # "*" bypasses any proxy a client might still find, so a call goes direct
    # and meets the guard like any other.
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")

    def blocked_connect(self, address, *args, **kwargs):
        # Unix sockets and loopback stay possible: they never leave the machine.
        if self.family == socket.AF_UNIX or address[0] in LOOPBACK:
            return real_connect(self, address, *args, **kwargs)
        guard.record(f"connect {address!r}")

    def blocked_getaddrinfo(host, *args, **kwargs):
        if host in LOOPBACK:
            return real_getaddrinfo(host, *args, **kwargs)
        guard.record(f"getaddrinfo {host!r}")

    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(socket.socket, "connect", blocked_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked_connect)
    monkeypatch.setattr(socket, "getaddrinfo", blocked_getaddrinfo)


@pytest.fixture(autouse=True)
def network_guard(monkeypatch):
    guard = NetworkGuard()
    block_network(monkeypatch, guard)
    yield guard
    if guard.attempts and not guard.acknowledged:
        pytest.fail(f"network access attempted: {guard.attempts}")


@pytest.fixture(scope="session")
def demonstration_recording(tmp_path_factory):
    """The demonstration's whole step list, carried out in process under the same network guard, with a live key planted in the
    environment that each process the script starts must not receive. It is carried out once per session; its tests read what it recorded."""
    from _demonstration_helpers import LIVE_KEY, run_in_process

    guard = NetworkGuard()
    with pytest.MonkeyPatch.context() as patch:
        block_network(patch, guard)
        patch.setenv(LIVE_KEY, "sk-ant-planted-not-a-key")
        run = run_in_process(tmp_path_factory.mktemp("demonstration") / "work")
    if guard.attempts:
        pytest.fail(f"network access attempted by the demonstration: {guard.attempts}")
    return run


@pytest.fixture(scope="session")
def journey_reads(tmp_path_factory):
    """The reads of each state of the journey the panel mockups show (`tests/_journey_states.py`), made once per session under the same
    network guard, as `journey_outputs` keeps them."""
    from _journey_states import journey_outputs

    guard = NetworkGuard()
    with pytest.MonkeyPatch.context() as patch:
        block_network(patch, guard)
        made = journey_outputs(tmp_path_factory.mktemp("journey"))
    if guard.attempts:
        pytest.fail(f"network access attempted by the journey: {guard.attempts}")
    return made


@pytest.fixture
def kept_all_token_log(tmp_path):
    """The Inspect log of the kept `live-l12-plain` Attempt, copied (the kept trace is not touched)."""
    kept = Path(__file__).resolve().parent.parent / "docs" / "handbook" / "traces" / "live-l12-plain" / "inspect"
    shutil.copytree(kept, tmp_path / "inspect")
    return str(next((tmp_path / "inspect").glob("*.eval")))


class LiveDatabaseUsed(BaseException):  # not an Exception: no `except Exception` or `except OSError` can swallow it
    pass


@pytest.fixture
def guard(monkeypatch):
    """Arm with `guard(examples)`: from then on any use of that Workload's database file raises."""
    import builtins
    import io
    import os
    import sqlite3

    from _chinook_helpers import database_of

    def arm(examples):
        target = database_of(examples).resolve()

        def is_target(file) -> bool:
            if isinstance(file, int):
                return False
            try:
                return Path(os.fsdecode(file).removeprefix("file:").split("?")[0]).resolve() == target
            except (TypeError, ValueError):
                return False

        def guarded(real):
            def wrapper(file, *args, **kwargs):
                if is_target(file):
                    raise LiveDatabaseUsed(str(target))
                return real(file, *args, **kwargs)

            return wrapper

        monkeypatch.setattr(io, "open", guarded(io.open))
        monkeypatch.setattr(builtins, "open", guarded(builtins.open))
        monkeypatch.setattr(os, "open", guarded(os.open))
        monkeypatch.setattr(sqlite3, "connect", guarded(sqlite3.connect))

    return arm


# Which CI job of `.github/workflows/tests.yml` runs a test file, in this one place. The branch walk of the guided chat walks every
# branch of the journey on the real CLI and takes longer than the rest of the suite on one worker, so it runs in its own job,
# `branch-walk`, beside `pytest`: its tests are marked `branch_walk`, which `pytest` deselects and `branch-walk` selects.
BRANCH_WALK = "branch_walk"
BRANCH_WALK_FILES = "test_parity_branch_*.py"


def in_branch_walk(path) -> bool:
    return fnmatch(Path(path).name, BRANCH_WALK_FILES)


# The matrix of modes walks five journeys of the tabular Study to the end, which would add about 20 minutes to the job `pytest` on its
# two workers, so it runs in its own job, `mode-matrix`, the same way: its tests are marked `mode_matrix`, which `pytest` deselects.
MODE_MATRIX = "mode_matrix"
MODE_MATRIX_FILES = "test_mode_matrix_*.py"


def in_mode_matrix(path) -> bool:
    return fnmatch(Path(path).name, MODE_MATRIX_FILES)


def pytest_configure(config):
    config.addinivalue_line("markers", f"{BRANCH_WALK}: a test of the branch walk, run by its own CI job")
    config.addinivalue_line("markers", f"{MODE_MATRIX}: a test of the matrix of modes, run by its own CI job")


def pytest_collection_modifyitems(items):
    for item in items:
        if in_branch_walk(item.path):
            item.add_marker(BRANCH_WALK)
        if in_mode_matrix(item.path):
            item.add_marker(MODE_MATRIX)
