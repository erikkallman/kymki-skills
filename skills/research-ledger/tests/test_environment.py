"""Stage 3: the fingerprint that makes a Run diagnosable."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.environment import fingerprint  # noqa: E402


class Fingerprint(unittest.TestCase):
    def test_it_names_the_interpreter_and_the_platform(self):
        record, _ = fingerprint()
        self.assertIn("python", record)
        self.assertIn("platform", record)
        self.assertIn("machine", record)

    def test_it_does_not_move_with_the_wall_clock(self):
        _, first = fingerprint()
        _, second = fingerprint()
        self.assertEqual(first, second)

    def test_it_holds_no_timestamp(self):
        record, _ = fingerprint()
        self.assertNotIn("time", " ".join(record.keys()))

    def test_it_moves_when_an_input_artifact_changes(self):
        _, first = fingerprint(inputs=["sha256:" + "a" * 64])
        _, second = fingerprint(inputs=["sha256:" + "b" * 64])
        self.assertNotEqual(first, second)

    def test_input_order_does_not_matter(self):
        _, first = fingerprint(inputs=["sha256:" + "a" * 64, "sha256:" + "b" * 64])
        _, second = fingerprint(inputs=["sha256:" + "b" * 64, "sha256:" + "a" * 64])
        self.assertEqual(first, second)

    def test_it_records_the_repository_commit_when_there_is_one(self):
        record, _ = fingerprint(cwd=ROOT)
        self.assertIn("commit", record)
        self.assertRegex(record["commit"], r"^[0-9a-f]{40}$")

    def test_it_says_nothing_about_a_commit_outside_a_checkout(self):
        record, _ = fingerprint(cwd=Path("/"))
        self.assertNotIn("commit", record)

    def test_it_records_the_version_of_each_tool_the_proof_names(self):
        record, _ = fingerprint(tools=[[sys.executable, "-V"]])
        self.assertIn("tools", record)
        self.assertIn("Python", " ".join(record["tools"].values()))

    def test_a_tool_that_is_missing_is_recorded_as_missing(self):
        record, _ = fingerprint(tools=[["no-such-command-anywhere", "--version"]])
        self.assertIn("missing", " ".join(record["tools"].values()))

    def test_the_environment_block_is_not_swept_up(self):
        record, _ = fingerprint()
        flattened = repr(record)
        self.assertNotIn("PATH", flattened)


if __name__ == "__main__":
    unittest.main()
