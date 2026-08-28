"""Tests for the repo map verifier.

The verifier is the part of this skill that can be wrong in silence: if it
reports PASS on a claim the repo no longer supports, the map it guards becomes
worse than no map. So the cases below all press on that failure direction.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import verify_map  # noqa: E402


MAP = """# Repo map

Derived from `abc1234` on 2026-08-14.

<!-- evidence:start -->
```json
[
  {"claim": "true holds", "command": "true", "expect": {"exit": 0}}
]
```
<!-- evidence:end -->
"""


class ExtractEvidence(unittest.TestCase):
    def test_reads_a_fenced_block(self):
        entries = verify_map.evidence(MAP, Path("REPO_MAP.md"))
        self.assertEqual(entries[0]["claim"], "true holds")

    def test_reads_an_unfenced_block(self):
        text = '<!-- evidence:start -->[{"command": "true"}]<!-- evidence:end -->'
        entries = verify_map.evidence(text, Path("REPO_MAP.md"))
        self.assertEqual(len(entries), 1)

    def test_a_map_without_evidence_is_rejected(self):
        with self.assertRaises(SystemExit):
            verify_map.evidence("# Repo map\n\nNo evidence here.", Path("m.md"))

    def test_broken_json_is_rejected_rather_than_skipped(self):
        text = "<!-- evidence:start -->\n```json\n[{,}]\n```\n<!-- evidence:end -->"
        with self.assertRaises(SystemExit):
            verify_map.evidence(text, Path("m.md"))

    def test_a_non_list_payload_is_rejected(self):
        text = '<!-- evidence:start -->{"command": "true"}<!-- evidence:end -->'
        with self.assertRaises(SystemExit):
            verify_map.evidence(text, Path("m.md"))


class CheckClaim(unittest.TestCase):
    def check(self, entry, timeout=30):
        return verify_map.check(entry, timeout)

    def test_a_passing_command_holds(self):
        passed, _ = self.check({"command": "true"})
        self.assertTrue(passed)

    def test_a_failing_command_drifts(self):
        passed, detail = self.check({"command": "false"})
        self.assertFalse(passed)
        self.assertIn("exit 1", detail)

    def test_exit_zero_is_the_default_expectation(self):
        passed, _ = self.check({"command": "false"})
        self.assertFalse(passed)

    def test_stdout_contains_holds_when_present(self):
        passed, _ = self.check(
            {"command": "echo hello", "expect": {"stdout_contains": "hello"}}
        )
        self.assertTrue(passed)

    def test_stdout_contains_drifts_when_absent(self):
        passed, detail = self.check(
            {"command": "echo hello", "expect": {"stdout_contains": "goodbye"}}
        )
        self.assertFalse(passed)
        self.assertIn("goodbye", detail)

    def test_a_zero_exit_does_not_excuse_missing_output(self):
        """The case that matters: the command ran, the claim is still wrong."""
        passed, _ = self.check(
            {"command": "true", "expect": {"exit": 0, "stdout_contains": "x"}}
        )
        self.assertFalse(passed)

    def test_an_entry_without_a_command_drifts(self):
        passed, detail = self.check({"claim": "no command"})
        self.assertFalse(passed)
        self.assertIn("no command", detail)

    def test_a_hanging_command_drifts_rather_than_blocking(self):
        passed, detail = self.check({"command": "sleep 5"}, timeout=1)
        self.assertFalse(passed)
        self.assertIn("timed out", detail)

    def test_a_nonzero_expectation_is_honoured(self):
        passed, _ = self.check({"command": "false", "expect": {"exit": 1}})
        self.assertTrue(passed)


if __name__ == "__main__":
    unittest.main()
