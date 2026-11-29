import importlib.util
from contextlib import redirect_stdout
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "verify_hosted_component.py"
SPEC = importlib.util.spec_from_file_location("verify_hosted_component", SCRIPT)
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


class ReplayTest(unittest.TestCase):
    def test_journey_uses_trusted_discover_projector_and_checks_candidate_pause(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = subprocess.CompletedProcess([], 0, b"JOURNEY_MATCH\nJOURNEY_MISMATCH_DETECTED\n")
            with patch.object(worker, "projector") as projector, patch.object(worker, "run", return_value=result) as run:
                worker.cli_discover("a" * 40, root)
                projector.assert_called_once_with("a" * 40, root, driver_root=worker.TRUSTED, screens={1: worker.SCREENS[1]})
                arguments, = run.call_args.args
                self.assertIn(worker.TRUSTED / "scripts/parity/verify_hosted_journey.py", arguments)
                self.assertIn(worker.INPUTS / "candidate_pause", arguments)
                self.assertIn("--probe-mismatch", arguments)

    def test_journey_reports_a_real_mismatch_without_input_content(self):
        with patch.object(worker, "projector"), patch.object(worker, "run", return_value=(
            subprocess.CompletedProcess([], 1, b"JOURNEY_MISMATCH\n")
        )), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(worker.main(["cli-discover", "a" * 40]), 1)
            self.assertEqual(out.getvalue(), "JOURNEY_MISMATCH\n")

    def test_journey_suppresses_unrecognized_worker_output(self):
        with patch.object(worker, "projector"), patch.object(worker, "run", return_value=(
            subprocess.CompletedProcess([], 1, b"synthetic private diagnostic\n")
        )), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(worker.main(["cli-discover", "a" * 40]), 1)
            self.assertEqual(out.getvalue(), "COMPONENT_REFUSED\n")

    def test_distinct_reference_and_control(self):
        calls = []
        vector = [dict(text='synthetic')]

        def project(language, screen):
            calls.append((language, screen))
            return [dict(text='synthetic' if language == 'english' else 'autre')]

        def compare(expected, candidate, negative):
            self.assertEqual(expected != candidate, negative)

        worker.replay(project, lambda screen: vector, compare)
        self.assertEqual(len(set(calls)), 4)

    def test_english_must_match_independent_vector(self):
        def compare(expected, actual, negative):
            worker.check((expected != actual) == negative)

        with self.assertRaises(ValueError):
            worker.replay(lambda *_: [{"text": "wrong"}], lambda _: [{"text": "expected"}], compare)

    def test_assignment_passes_bytes_and_pin_to_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            module = root / "src/hypotrail/ml/tabular/memberships.py"
            workload = root / "examples/auto_mpg/workload.json"
            module.parent.mkdir(parents=True)
            workload.parent.mkdir(parents=True)
            package = root / "src/hypotrail"
            (package / "__init__.py").touch()
            (package / "synthetic.py").write_text("payload = b'synthetic'\n")
            module.write_text("from hypotrail.synthetic import payload\n"
                              "def validate_memberships(raw, pin):\n"
                              "    print('synthetic private output')\n"
                              "    if raw != payload or pin != {'folds': 3}: raise ValueError\n")
            workload.write_text('{"memberships":{"folds":3}}')
            data = root / "t11_assignment"
            data.write_bytes(b"synthetic")
            with patch.object(worker, "CANDIDATE", root), patch.object(worker, "INPUTS", root):
                worker.assignment()
                data.write_bytes(b"wrong")
                with self.assertRaises(ValueError):
                    worker.assignment()
