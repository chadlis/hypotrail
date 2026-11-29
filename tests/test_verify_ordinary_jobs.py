import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "verify_ordinary_jobs.py"
SPEC = importlib.util.spec_from_file_location("verify_ordinary_jobs", SCRIPT)
ordinary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ordinary)


def jobs():
    complete = {"status": "completed", "conclusion": "success"}
    return {
        "total_count": 2,
        "jobs": [
            dict(complete, name=name, steps=[dict(complete, name="Verify exact source commit")])
            for name in ("pytest", "client")
        ],
    }


class OrdinaryJobsTest(unittest.TestCase):
    def test_both_successful_jobs_and_identity_steps_are_required(self):
        self.assertTrue(ordinary.verified(jobs()))

    def test_wrong_or_failed_job_is_refused(self):
        for change in ({"name": "other"}, {"name": "client"}, {"conclusion": "failure"}, {"status": "in_progress"}):
            with self.subTest(change=change):
                data = jobs()
                data["jobs"][0].update(change)
                self.assertFalse(ordinary.verified(data))

    def test_missing_extra_or_unsuccessful_identity_step_is_refused(self):
        for steps in ([], [None], [{"name": "Verify exact source commit", "status": "completed", "conclusion": "skipped"}]):
            with self.subTest(steps=steps):
                data = jobs()
                data["jobs"][1]["steps"] = steps
                self.assertFalse(ordinary.verified(data))

    def test_missing_required_job_is_refused(self):
        data = jobs()
        data["jobs"].pop()
        self.assertFalse(ordinary.verified(data))
