import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "verify_hosted_checkout.py"
SPEC = importlib.util.spec_from_file_location("verify_hosted_checkout", SCRIPT)
checkout = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checkout)
BASE = "a" * 40
HEAD = "b" * 40


class ClosureTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.candidate = Path(directory.name)
        self.name, self.files = checkout.PROFILES["383"]
        self.override = {}
        for name in self.files:
            file = self.candidate / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()

    def git(self, candidate, *args):
        self.assertEqual(candidate, self.candidate)
        verb = args[0]
        if verb in self.override:
            return self.override[verb]
        if verb == "rev-parse":
            return f"{HEAD}\n".encode()
        if verb == "merge-base":
            self.assertEqual(args, ("merge-base", "--is-ancestor", BASE, HEAD))
            return b""
        if verb == "diff":
            return b"".join(path.encode() + b"\0" for path in self.files)
        if verb == "ls-tree":
            name = args[-1]
            return f"100644 blob {self.files[name]}\t{name}\0".encode()
        if verb == "hash-object":
            return f"{self.files[args[-1]]}\n".encode()
        raise AssertionError(verb)

    def verify(self, head=HEAD, pull="383"):
        with patch.object(checkout, "git", side_effect=self.git):
            return checkout.verified_profile(self.candidate, BASE, head, pull)

    def test_exact_reviewed_closure_is_admitted(self):
        self.assertEqual(self.verify(), self.name)

    def test_tabular_development_is_an_exact_candidate_profile(self):
        self.name, self.files = checkout.PROFILES["405"]
        self.assertIn("src/hypotrail/ml/tabular/configuration.py", self.files)
        self.assertIn("examples/auto_mpg/workload.json", self.files)
        for name in self.files:
            file = self.candidate / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.assertEqual(self.verify(pull="405"), "tabular-development")
        self.override["hash-object"] = b"changed"
        with self.assertRaises(ValueError):
            self.verify(pull="405")

    def test_downstream_profiles_pin_the_ebm_runtime_only(self):
        for number, profile in (("420", "tabular-ebm"), ("418", "tabular-diagnostics"), ("421", "tabular-comparison")):
            with self.subTest(profile=profile):
                self.name, self.files = checkout.PROFILES[number]
                self.assertEqual({"pyproject.toml", "uv.lock"}.issubset(self.files), number == "420")
                for name in self.files:
                    file = self.candidate / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.touch()
                self.assertEqual(self.verify(pull=number), profile)
                self.override["diff"] = b"extra.py\0"
                with self.assertRaises(ValueError):
                    self.verify(pull=number)
                self.override.clear()

    def test_tabular_preview_admits_only_the_reviewed_candidate(self):
        ((number, self.files),) = (
            (number, files) for number, (name, files) in checkout.PROFILES.items() if name == "tabular-previews"
        )
        # D-618: Claude's recut #461 replaces Codex's superseded draft #435 with the same reviewed blobs.
        self.assertEqual(number, "461")
        self.assertIn("src/hypotrail/core/decisions.py", self.files)
        self.assertEqual(len(self.files), 24)
        self.assertFalse({"pyproject.toml", "uv.lock", "examples/auto_mpg/workload.json"} & self.files.keys())
        for name in self.files:
            file = self.candidate / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.assertEqual(self.verify(pull=number), "tabular-previews")
        for refused in ("77", "435"):
            with self.assertRaises(ValueError):
                self.verify(pull=refused)
        self.override["hash-object"] = b"changed"
        with self.assertRaises(ValueError):
            self.verify(pull=number)

    def test_tabular_framing_admits_only_the_t19_candidate(self):
        ((number, self.files),) = (
            (number, files) for number, (name, files) in checkout.PROFILES.items() if name == "tabular-framing"
        )
        # The T19 framing replay (states 01 to 10 on the protected Development export) admits #468 only.
        self.assertEqual(number, "468")
        self.assertTrue({
            "src/hypotrail/ml/tabular/journey.py", "src/hypotrail/ml/tabular/journey/step_order.json",
            "tests/test_parity_walk.py",
        } <= self.files.keys())
        self.assertFalse({"pyproject.toml", "uv.lock", ".github/workflows/protected-parity.yml"} & self.files.keys())
        # The candidate never changes the trusted replay code (only the content porter is in its scope).
        self.assertEqual({name for name in self.files if name.startswith("scripts/")}, {"scripts/parity/port_content.py"})
        for name in self.files:
            file = self.candidate / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.assertEqual(self.verify(pull=number), "tabular-framing")
        for refused in ("426", "427"):
            with self.assertRaises(ValueError):
                self.verify(pull=refused)
        self.override["hash-object"] = b"changed"
        with self.assertRaises(ValueError):
            self.verify(pull=number)

    def test_unreviewed_pull_or_invalid_sha_is_refused_before_git(self):
        with patch.object(checkout, "git") as git:
            for head, pull in ((HEAD, "77"), ("wrong", "383")):
                with self.subTest(pull=pull), self.assertRaises(ValueError):
                    checkout.verified_profile(self.candidate, BASE, head, pull)
            git.assert_not_called()

    def test_exact_head_scope_tree_and_worktree_are_required(self):
        for verb, output in (
            ("rev-parse", b"wrong"),
            ("diff", b"extra.sh\0"),
            ("ls-tree", b"120000 blob link\tunsafe\0"),
            ("hash-object", b"changed"),
        ):
            with self.subTest(verb=verb), self.assertRaises(ValueError):
                self.override = {verb: output}
                self.verify()

    def test_missing_or_symlink_working_file_is_refused(self):
        path = self.candidate / next(iter(self.files))
        path.unlink()
        with self.assertRaises(ValueError):
            self.verify()
        destination = self.candidate / "destination"
        destination.touch()
        path.symlink_to(destination)
        with self.assertRaises(ValueError):
            self.verify()

    def test_stale_base_is_refused(self):
        def stale(candidate, *args):
            if args[0] == "merge-base":
                raise subprocess.CalledProcessError(1, ["git", "merge-base"])
            return self.git(candidate, *args)
        with patch.object(checkout, "git", side_effect=stale), self.assertRaises(subprocess.CalledProcessError):
            checkout.verified_profile(self.candidate, BASE, HEAD, "383")

    def test_workflow_routes_every_admitted_profile_and_no_other(self):
        workflow = (SCRIPT.parents[2] / ".github" / "workflows" / "protected-parity.yml").read_text(encoding="utf-8")
        replay = workflow[workflow.index("\n  replay:\n"):workflow.index("\n  verdict:\n")]
        verdict = workflow[workflow.index("\n  verdict:\n"):]
        condition = r"needs\.admit\.outputs\.pull_request == '([0-9]+)'"
        for name, routed in (
            ("replay condition", re.findall(condition, replay[:replay.index("runs-on:")])),
            ("verdict condition", re.findall(condition, verdict[:verdict.index("runs-on:")])),
            ("verdict context", re.findall(r"^ {12}([0-9]+)\) context=", verdict, re.M)),
        ):
            self.assertEqual(sorted(routed), sorted(set(routed)), name)
            self.assertEqual(set(routed), set(checkout.PROFILES), name)
        self.assertIn("            461) context='parity / hosted previews' ;;", workflow)
        self.assertIn("            463) context='parity / hosted final test' ;;", workflow)
        self.assertIn("            468) context='parity / hosted framing' ;;", workflow)
