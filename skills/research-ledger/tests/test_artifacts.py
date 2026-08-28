"""Stage 2: Artifacts, their three storage modes, and the one deletion."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger, LedgerError  # noqa: E402


class ArtifactCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.led = Ledger.create(self.root / "ledger.db")
        self.led.inline_limit = 32
        self.led.copy_limit = 128

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def file_of(self, size, name="data.csv"):
        path = self.root / name
        path.write_bytes(b"x" * size)
        return path


class Storage(ArtifactCase):
    def test_small_bytes_are_stored_inline(self):
        digest = self.led.add_bytes(b"residual,1e-9", agent="agent-1", session="s1")
        self.assertEqual(self.led.artifact_state(digest), "inline")
        self.assertEqual(self.led.read_artifact(digest), b"residual,1e-9")

    def test_the_digest_names_the_bytes(self):
        first = self.led.add_bytes(b"same", agent="agent-1", session="s1")
        second = self.led.add_bytes(b"same", agent="agent-2", session="s2")
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("artifacts"), 1)

    def test_one_changed_byte_is_a_different_artifact(self):
        first = self.led.add_bytes(b"same", agent="agent-1", session="s1")
        second = self.led.add_bytes(b"samf", agent="agent-1", session="s1")
        self.assertNotEqual(first, second)

    def test_a_file_over_the_inline_limit_is_copied(self):
        digest = self.led.add_file(self.file_of(64), agent="agent-1", session="s1")
        self.assertEqual(self.led.artifact_state(digest), "file")
        self.assertEqual(len(self.led.read_artifact(digest)), 64)

    def test_a_copied_file_lands_in_the_object_store(self):
        digest = self.led.add_file(self.file_of(64), agent="agent-1", session="s1")
        self.assertTrue(self.led.object_path(digest).exists())

    def test_a_file_over_the_copy_limit_keeps_only_a_locator(self):
        path = self.file_of(256)
        digest = self.led.add_file(path, agent="agent-1", session="s1")
        self.assertEqual(self.led.artifact_state(digest), "locator")
        with self.assertRaises(LedgerError):
            self.led.read_artifact(digest)

    def test_a_locator_artifact_records_where_it_lives(self):
        path = self.file_of(256)
        digest = self.led.add_file(path, agent="agent-1", session="s1")
        row = self.led.artifact(digest)
        self.assertEqual(row["locator"], str(path))
        self.assertEqual(row["size_bytes"], 256)


class Drift(ArtifactCase):
    def test_an_unchanged_locator_still_matches(self):
        digest = self.led.add_file(self.file_of(256), agent="agent-1", session="s1")
        self.assertTrue(self.led.rehash(digest))

    def test_a_changed_locator_stops_matching(self):
        path = self.file_of(256)
        digest = self.led.add_file(path, agent="agent-1", session="s1")
        path.write_bytes(b"y" * 256)
        self.assertFalse(self.led.rehash(digest))

    def test_inline_bytes_still_hash_to_their_name(self):
        digest = self.led.add_bytes(b"residual,1e-9", agent="agent-1", session="s1")
        self.assertTrue(self.led.rehash(digest))

    def test_a_copied_object_stops_matching_when_it_is_edited(self):
        digest = self.led.add_file(self.file_of(64), agent="agent-1", session="s1")
        self.led.object_path(digest).write_bytes(b"z" * 64)
        self.assertFalse(self.led.rehash(digest))

    def test_rehashing_an_unknown_artifact_is_refused(self):
        with self.assertRaises(LedgerError):
            self.led.rehash("sha256:" + "0" * 64)

    def test_a_missing_locator_stops_matching(self):
        path = self.file_of(256)
        digest = self.led.add_file(path, agent="agent-1", session="s1")
        path.unlink()
        self.assertFalse(self.led.rehash(digest))


class Provenance(ArtifactCase):
    def test_an_artifact_records_the_command_that_made_it(self):
        source = self.led.add_bytes(b"input", agent="agent-1", session="s1")
        digest = self.led.add_bytes(
            b"output",
            agent="agent-1",
            session="s1",
            made_by_command=["python", "benchmark.py"],
            made_from=[source],
            environment={"python": "3.12.2"},
        )
        row = self.led.artifact(digest)
        self.assertIn("benchmark.py", row["made_by_command"])
        self.assertIn(source, row["made_from"])
        self.assertIsNotNone(row["environment_digest"])

    def test_provenance_is_optional(self):
        digest = self.led.add_bytes(b"hand made", agent="agent-1", session="s1")
        self.assertIsNone(self.led.artifact(digest)["made_by_command"])


class Purge(ArtifactCase):
    def test_purging_drops_the_bytes_and_keeps_the_hash(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        self.assertEqual(self.led.artifact_state(digest), "purged")
        self.assertEqual(self.led.count("artifacts"), 1)
        self.assertEqual(self.led.count("artifact_bytes"), 0)

    def test_purging_leaves_a_tombstone(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        row = self.led.connection.execute("SELECT * FROM purges").fetchone()
        self.assertEqual(row["digest"], digest)
        self.assertEqual(row["reason"], "held an API key")
        self.assertEqual(row["purged_by"], "agent-1")

    def test_purging_removes_the_object_file(self):
        digest = self.led.add_file(self.file_of(64), agent="agent-1", session="s1")
        path = self.led.object_path(digest)
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        self.assertFalse(path.exists())

    def test_a_purged_artifact_cannot_be_read(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        with self.assertRaises(LedgerError):
            self.led.read_artifact(digest)

    def test_purging_twice_does_not_raise(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        self.led.purge(digest, reason="again", agent="agent-2")
        self.assertEqual(self.led.count("purges"), 2)

    def test_purged_bytes_cannot_be_stored_again(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        with self.assertRaises(LedgerError):
            self.led.add_bytes(b"sk-secret-key", agent="agent-2", session="s2")
        self.assertEqual(self.led.artifact_state(digest), "purged")

    def test_a_purged_artifact_no_longer_matches_its_hash(self):
        digest = self.led.add_bytes(b"sk-secret-key", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held an API key", agent="agent-1")
        self.assertFalse(self.led.rehash(digest))

    def test_purging_an_unknown_artifact_is_refused(self):
        with self.assertRaises(LedgerError):
            self.led.purge("sha256:" + "0" * 64, reason="nothing there", agent="agent-1")


if __name__ == "__main__":
    unittest.main()
