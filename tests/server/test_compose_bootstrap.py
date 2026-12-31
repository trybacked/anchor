"""Exercise the Linux bootstrap against temporary directories, never live volumes."""

import importlib.util
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

# The script is mounted into a container and run by path, so it is loaded by path here too.
_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "compose" / "bootstrap.py"
_spec = importlib.util.spec_from_file_location("compose_bootstrap", _SCRIPT)
assert _spec and _spec.loader
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
bootstrap = _module.bootstrap


@unittest.skipUnless(os.name == "posix", "requires POSIX file operations")
class BootstrapTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ("api", "postgres", "demo"):
            (self.root / name).mkdir()
        self.key = self.root / "api/api_key"
        if os.geteuid() != 0:
            self.enterContext(patch("os.chown"))
            self.enterContext(patch("os.fchown"))

    def snapshot(self):
        return {p: sha256(p.read_bytes()).digest() for p in self.root.glob("*/*")}

    def test_rotate_only_key_and_persist(self):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            bootstrap(self.root)
            before = self.snapshot()
            original = self.key.stat()
            self.assertTrue(self.key.read_bytes().startswith(b"anchor_local_"))
            bootstrap(self.root, rotate=True)
            after = self.snapshot()
            self.assertEqual(before.keys(), after.keys())
            self.assertEqual([p for p in before if before[p] != after[p]], [self.key])
            current = self.key.stat()
            self.assertNotEqual(original.st_ino, current.st_ino)
            self.assertEqual(current.st_size, 56)
            self.assertEqual(current.st_mode & 0o777, 0o400)
            if os.geteuid() == 0:
                self.assertEqual((current.st_uid, current.st_gid), (10001, 10001))
            bootstrap(self.root)
            self.assertEqual(after, self.snapshot())
        self.assertFalse(output.getvalue())

    def test_legacy_prefix_collisions(self):
        bootstrap(self.root)
        for prefix in ("", "local_", "live_", "test_"):
            self.key.unlink()
            self.key.write_text("anchor_" + prefix.ljust(43, "A"))
            before = self.snapshot()
            bootstrap(self.root)
            self.assertEqual(before, self.snapshot())
            bootstrap(self.root, rotate=True)
            self.assertEqual(self.key.stat().st_size, 56)

    def test_failed_replacement_keeps_old_key_and_leaves_no_staging_file(self):
        bootstrap(self.root)
        before = self.snapshot()
        with patch("os.replace", side_effect=OSError), self.assertRaises(OSError):
            bootstrap(self.root, rotate=True)
        self.assertEqual(before, self.snapshot())

    def test_rotation_requires_complete_matching_volumes(self):
        with self.assertRaises(SystemExit):
            bootstrap(self.root, rotate=True)
        self.assertFalse(self.snapshot())
        bootstrap(self.root)
        password = self.root / "postgres/db_password"
        password.unlink()
        password.write_bytes(b"z" * 64)
        before = self.snapshot()
        with self.assertRaises(SystemExit):
            bootstrap(self.root, rotate=True)
        self.assertEqual(before, self.snapshot())

    def test_reject_missing_malformed_or_linked_key(self):
        bootstrap(self.root)
        self.key.unlink()
        for value in (None, b"anchor_" + b"!" * 43, b"anchor_local_" + b"A" * 42):
            if value:
                self.key.write_bytes(value)
            with self.assertRaises(SystemExit):
                bootstrap(self.root)
        self.key.unlink()
        self.key.symlink_to(self.root / "api/encryption_key")
        with self.assertRaises(SystemExit):
            bootstrap(self.root, rotate=True)
