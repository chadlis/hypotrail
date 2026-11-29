"""Compare native and duration-prioritized xdist loadfile scheduling."""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from collections import OrderedDict
from pathlib import Path


SUITE_KEYS = ("passed", "skipped", "failed", "error", "xfailed", "xpassed")


def run(args):
    import pytest
    import xdist
    from _pytest.subtests import SubtestReport
    from xdist.scheduler.loadfile import LoadFileScheduling

    if xdist.__version__ != "3.8.0":
        raise SystemExit("D-460 requires the inspected xdist version 3.8.0.")

    seed = Path(__file__).with_name("durations.json")
    durations = json.loads(seed.read_text())
    assignment = []

    class DurationQueue(OrderedDict):
        def popitem(self, last=True):
            if last:
                return super().popitem(last=True)
            # Ties retain native queue order, including files absent from the seed.
            scope = max(self, key=lambda candidate: durations.get(candidate, 0))
            return scope, self.pop(scope)

    def remember_first_assignment(scope):
        if scope not in assignment:
            assignment.append(scope)

    class FileOrder(LoadFileScheduling):
        def _assign_work_unit(self, node):
            old_assignment = set(self.assigned_work[node])
            super()._assign_work_unit(node)
            scope, = self.assigned_work[node].keys() - old_assignment
            remember_first_assignment(scope)

    class Metrics:
        def __init__(self):
            self.collections = {}
            self.counts = {}
            self.subtests_passed = 0

        @pytest.hookimpl(tryfirst=True)
        def pytest_xdist_make_scheduler(self, config, log):
            scheduler = FileOrder(config, log)
            if args.mode == "duration":
                scheduler.workqueue = DurationQueue()
            return scheduler

        def pytest_xdist_node_collection_finished(self, node, ids):
            collection = hashlib.sha256()
            for nodeid in ids:
                collection.update(nodeid.encode())
                collection.update(b"\0")
            self.collections[node.gateway.id] = (len(ids), collection.hexdigest())

        def pytest_runtest_logreport(self, report):
            if isinstance(report, SubtestReport) and report.passed:
                self.subtests_passed += 1

        @pytest.hookimpl(trylast=True)
        def pytest_sessionfinish(self, session, exitstatus):
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            self.counts = {key: len(reporter.stats.get(key, [])) for key in SUITE_KEYS}
            self.counts["subtests passed"] = self.subtests_passed

    metrics = Metrics()
    started = time.monotonic()
    exit_code = pytest.main(
        ["-n", args.workers, "--dist", "loadfile", "--basetemp", str(args.basetemp)],
        plugins=[metrics],
    )
    elapsed_seconds = time.monotonic() - started
    fingerprint = hashlib.sha256("\0".join(assignment).encode()).hexdigest()
    controls = set(metrics.collections.values())
    if len(controls) != 1 or not assignment:
        raise SystemExit("D-460 had inconsistent worker collections or no file assignments.")
    collected, collection_sha256 = controls.pop()
    result = {
        "mode": args.mode,
        "source": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "image": os.environ.get("ImageVersion", sys.platform),
        "seed_sha256": hashlib.sha256(seed.read_bytes()).hexdigest(),
        "workers": len(metrics.collections),
        "collected": collected,
        "collection_sha256": collection_sha256,
        "assignment_sha256": fingerprint,
        "files": len(assignment),
        "counts": metrics.counts,
        "exit": int(exit_code),
        "seconds": round(elapsed_seconds, 3),
    }
    args.output.write_text(json.dumps(result, sort_keys=True) + "\n")
    return int(exit_code)


def compare(args):
    schedules = [("native", "duration"), ("duration", "native")] * 2
    schedules += [("native", "duration")]
    all_results = []
    native = []
    duration = []
    print("| Pair | Order | Native | Duration | Native minus duration |")
    print("| --- | --- | ---: | ---: | ---: |")
    for pair, order in enumerate(schedules, 1):
        results = [
            json.loads((args.root / f"pair-{pair}" / f"{slot}.json").read_text())
            for slot in ("first", "second")
        ]
        if tuple(run["mode"] for run in results) != order or any(run["exit"] for run in results):
            raise SystemExit("D-460 did not complete all ten green runs in their assigned order.")
        by_mode = {run["mode"]: run for run in results}
        baseline, variant = by_mode["native"], by_mode["duration"]
        native.append(baseline["seconds"])
        duration.append(variant["seconds"])
        all_results.extend(results)
        print(f"| {pair} | {' / '.join(order)} | {native[-1]:.3f}s | {duration[-1]:.3f}s | {native[-1] - duration[-1]:.3f}s |")

    keys = ("source", "image", "seed_sha256", "workers", "collected", "collection_sha256", "files", "counts")
    controls = {key: all_results[0][key] for key in keys}
    if any(any(run[key] != value for key, value in controls.items()) for run in all_results):
        raise SystemExit("D-460 source, runner image, seed, workers, collection, files or results differed.")
    if controls["source"] != args.source or controls["workers"] < 2 or not controls["counts"]["passed"]:
        raise SystemExit("D-460 source, number of workers or passed suite was unexpected.")
    observed_orders = {
        mode: {run["assignment_sha256"] for run in all_results if run["mode"] == mode}
        for mode in ("native", "duration")
    }
    if any(len(orders) != 1 for orders in observed_orders.values()):
        raise SystemExit("D-460 observed inconsistent file queue orders within an experiment arm.")
    if observed_orders["native"] == observed_orders["duration"]:
        raise SystemExit("D-460 did not observe a change in the file queue order.")

    baseline_median = statistics.median(native)
    ordered_median = statistics.median(duration)
    paired_gain = statistics.median(before - after for before, after in zip(native, duration))
    print()
    print(f"Native median {baseline_median:.3f}s. Duration median {ordered_median:.3f}s.")
    print(f"Median paired saving {paired_gain:.3f}s.")
    print(f"Equal controls: `{json.dumps(controls, sort_keys=True)}`")
    return 0


def main():
    cli = argparse.ArgumentParser()
    commands = cli.add_subparsers(required=True, dest="command")
    run_cli = commands.add_parser("run")
    run_cli.add_argument("mode", choices=("native", "duration"))
    run_cli.add_argument("output", type=Path)
    run_cli.add_argument("basetemp", type=Path)
    run_cli.add_argument("--workers", default="auto")
    compare_cli = commands.add_parser("compare")
    compare_cli.add_argument("source")
    compare_cli.add_argument("root", type=Path)
    args = cli.parse_args()
    return run(args) if args.command == "run" else compare(args)


if __name__ == "__main__":
    raise SystemExit(main())
