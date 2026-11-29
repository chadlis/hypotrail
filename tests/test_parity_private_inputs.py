from contextlib import redirect_stderr
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "parity" / "fetch_private_inputs.py"
SPEC = importlib.util.spec_from_file_location("fetch_private_inputs", SCRIPT)
loader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(loader)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class LoaderTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.destination = Path(directory.name) / "inputs"
        self.commit = "1" * 40
        self.entries = {
            role: {"path": role + ".txt", "commit": self.commit, "sha256": digest(role.encode())}
            for role in loader.ROLES
        }
        self.calls = []

    def run_loader(self, token="synthetic", raw=None, pin=None, replacement=None, index_ref="test-index", **options):
        index = json.dumps(self.entries).encode() if raw is None else raw

        def fetch(path, commit, credential, limit):
            self.calls.append((path, commit))
            if path == "index.json":
                return index
            return replacement if replacement is not None else path[:-4].encode()

        loader.stage(token, "index.json", index_ref, pin or digest(index), self.destination, fetch, **options)

    def test_success(self):
        self.run_loader()
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o700)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.calls[0], ("index.json", "test-index"))
        self.assertTrue(all(ref == self.commit for _, ref in self.calls[1:]))
        for role in loader.ROLES:
            path = self.destination / role
            self.assertEqual(path.read_bytes(), role.encode())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_missing_token(self):
        with self.assertRaises(loader.Invalid):
            self.run_loader(token="")
        self.assertEqual(self.calls, [])

    def test_reference_profile_fetches_and_stages_only_the_references(self):
        self.run_loader(profile="references")
        self.assertEqual(self.calls, [
            ("index.json", "test-index"),
            ("french_reference.txt", self.commit),
            ("english_twin.txt", self.commit),
        ])
        self.assertEqual(
            {path.name: path.read_bytes() for path in self.destination.iterdir()},
            {"french_reference": b"french_reference", "english_twin": b"english_twin"},
        )

    def test_development_fetches_only_assignment_and_separately_pinned_export(self):
        entry = {"path": "t13_development.csv", "commit": "2" * 40, "sha256": digest(b"t13_development")}
        self.run_loader(profile="development", development=entry)
        self.assertEqual(self.calls, [
            ("index.json", "test-index"),
            ("t11_assignment.txt", self.commit),
            ("t13_development.csv", "2" * 40),
        ])
        self.assertEqual({p.name for p in self.destination.iterdir()}, {"t11_assignment", "t13_development"})
        self.assertEqual((self.destination / "t13_development").read_bytes(), b"t13_development")

    def test_development_pin_required_before_fetch(self):
        for entry in (None, {}, {"path": "data.csv", "commit": "main", "sha256": "0" * 64}):
            with self.subTest(entry=entry), self.assertRaises(loader.Invalid):
                self.run_loader(profile="development", development=entry)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.destination.exists())

    def test_development_wrong_payload_pin_leaves_no_staging(self):
        entry = {"path": "t13_development.csv", "commit": "2" * 40, "sha256": "0" * 64}
        with self.assertRaises(loader.Invalid):
            self.run_loader(profile="development", development=entry)
        self.assertFalse(self.destination.exists())

    def test_reference_profile_checks_the_unselected_manifest_entry(self):
        self.entries["t11_assignment"]["commit"] = "main"
        with self.assertRaises(loader.Invalid):
            self.run_loader(profile="references")
        self.assertEqual(self.calls, [("index.json", "test-index")])
        self.assertFalse(self.destination.exists())

    def test_invalid_profile_never_requests(self):
        for profile in ("", "reference", "t11_assignment"):
            with self.subTest(profile=profile), self.assertRaises(loader.Invalid):
                self.run_loader(profile=profile)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.destination.exists())

    def test_cli_selects_the_trusted_profile(self):
        environ = {
            "PARITY_INPUT_PROFILE": "references",
            "PARITY_LEARNING_READ_TOKEN": "synthetic",
            "PARITY_INDEX_PATH": "index.json",
            "PARITY_INDEX_REF": "test-index",
            "PARITY_INDEX_SHA256": "0" * 64,
            "RUNNER_TEMP": str(self.destination.parent),
        }
        with patch.dict(os.environ, environ, clear=True), patch.object(loader, "stage") as stage:
            self.assertEqual(loader.main(), 0)
        self.assertEqual(stage.call_args.kwargs["profile"], "references")

    def test_cli_accepts_only_a_separately_provided_development_pin(self):
        entry = {"path": "development.csv", "commit": "2" * 40, "sha256": "3" * 64}
        environ = {
            "PARITY_INPUT_PROFILE": "development",
            "PARITY_DEVELOPMENT_PIN": json.dumps(entry),
            "PARITY_LEARNING_READ_TOKEN": "synthetic",
            "PARITY_INDEX_PATH": "index.json",
            "PARITY_INDEX_REF": "test-index",
            "PARITY_INDEX_SHA256": "0" * 64,
            "RUNNER_TEMP": str(self.destination.parent),
        }
        with patch.dict(os.environ, environ, clear=True), patch.object(loader, "stage") as stage:
            self.assertEqual(loader.main(), 0)
        self.assertEqual(stage.call_args.kwargs, {"profile": "development", "development": entry})

    def test_cli_omits_private_diagnostics_on_missing_token(self):
        environ = {
            "PARITY_INDEX_PATH": "synthetic-private-location.json",
            "PARITY_INDEX_REF": "test-index",
            "PARITY_INDEX_SHA256": "0" * 64,
            "RUNNER_TEMP": str(self.destination.parent),
        }
        diagnostic = io.StringIO()
        with (
            patch.dict(os.environ, environ, clear=True),
            patch.object(loader.http.client, "HTTPSConnection") as connection,
            redirect_stderr(diagnostic),
        ):
            self.assertEqual(loader.main(), 1)
        connection.assert_not_called()
        self.assertEqual(diagnostic.getvalue(), "Private input verification failed\n")

    def test_invalid_discovery_ref_never_requests(self):
        for ref in ("", "HEAD", "../index", "test?ref=x", "refs/heads/test", "-test"):
            with self.subTest(ref=ref), self.assertRaises(loader.Invalid):
                self.run_loader(index_ref=ref)
        self.assertEqual(self.calls, [])

    def test_pin_mismatch(self):
        with self.assertRaises(loader.Invalid):
            self.run_loader(pin="0" * 64)
        self.assertEqual(len(self.calls), 1)

    def test_invalid_indices(self):
        for raw in (b'{"x":1,"x":1}', b'{}', b'\xff', b' ' * (loader.INDEX_LIMIT + 1)):
            with self.subTest(size=len(raw)), self.assertRaises(loader.Invalid):
                self.run_loader(raw=raw)
        self.assertFalse(self.destination.exists())

    def test_corrupt_file(self):
        with self.assertRaises(loader.Invalid):
            self.run_loader(replacement=b"wrong")
        self.assertFalse(self.destination.exists())

    def test_bad_entry_rejected_before_payload_request(self):
        last = self.entries[loader.ROLES[-1]]
        for key, value in (("path", "../file"), ("path", "a%2fb"), ("commit", "main"),
                           ("sha256", "0"), ("extra", "field"),
                           ("path", self.entries[loader.ROLES[0]]["path"])):
            with self.subTest(key=key, value=value):
                saved = last.copy()
                last[key] = value
                self.calls.clear()
                with self.assertRaises(loader.Invalid):
                    self.run_loader()
                self.assertEqual(len(self.calls), 1)
                last.clear()
                last.update(saved)

    @patch.object(loader.http.client, "HTTPSConnection")
    def test_redirect_rejected_without_following(self, connection):
        client = connection.return_value
        response = client.getresponse.return_value
        response.status = 302
        with self.assertRaises(loader.Invalid):
            loader.contents("sample", self.commit, "synthetic", 8)
        self.assertEqual(client.request.call_count, 1)
        response.read.assert_not_called()
        client.close.assert_called_once()

    @patch.object(loader.http.client, "HTTPSConnection")
    def test_transport_bounds_reads(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"synthetic"
        loader.contents("sample", self.commit, "synthetic", 8)
        response.read.assert_called_once_with(9)

    def test_oversize_file_even_with_correct_hash(self):
        oversize = b"x" * 5
        self.entries[loader.ROLES[0]]["sha256"] = digest(oversize)
        with patch.object(loader, "FILE_LIMIT", 4), self.assertRaises(loader.Invalid):
            self.run_loader(replacement=oversize)
        self.assertFalse(self.destination.exists())
