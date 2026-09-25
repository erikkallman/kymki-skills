"""Stage 3: the fingerprint that makes a Run diagnosable."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.environment import (  # noqa: E402
    DIGEST_KEYS, WATCH_LIMIT, WatchTooLarge, code_in, digest_of, fingerprint, watch_paths,
)


class WhatTheDigestCovers(unittest.TestCase):
    """A Run goes Stale for a reason about that Run.

    On a real store, 176 of 210 Runs read stale saying the environment moved.
    The commit differed on every one, the reading interpreter on every one, and
    the interpreter's architecture on a quarter. Two of those three describe the
    process reading the store, not the Run.
    """

    def test_the_digest_covers_these_and_nothing_else(self):
        """Adding a key here means saying why it invalidates a verdict."""
        self.assertEqual(
            set(DIGEST_KEYS), {"platform", "tools", "inputs", "code", "watch"}
        )

    def test_a_different_reading_interpreter_leaves_the_digest_alone(self):
        one = digest_of({"python": "3.10.2", "platform": "Darwin 22.6.0"})
        two = digest_of({"python": "3.12.12", "platform": "Darwin 22.6.0"})
        self.assertEqual(one, two)

    def test_a_different_interpreter_architecture_leaves_it_alone(self):
        one = digest_of({"machine": "arm64", "platform": "Darwin 22.6.0"})
        two = digest_of({"machine": "x86_64", "platform": "Darwin 22.6.0"})
        self.assertEqual(one, two)

    def test_a_moved_commit_leaves_it_alone(self):
        one = digest_of({"commit": "a" * 40, "platform": "Darwin 22.6.0"})
        two = digest_of({"commit": "b" * 40, "platform": "Darwin 22.6.0"})
        self.assertEqual(one, two)

    def test_the_record_still_holds_all_three_for_diagnosis(self):
        record, _ = fingerprint(cwd=ROOT)
        for key in ("python", "machine", "commit"):
            self.assertIn(key, record)

    def test_changed_code_moves_the_digest(self):
        one = digest_of({"code": {"a.py": "sha256:1"}})
        two = digest_of({"code": {"a.py": "sha256:2"}})
        self.assertNotEqual(one, two)

    def test_a_changed_input_moves_the_digest(self):
        self.assertNotEqual(
            digest_of({"inputs": ["sha256:" + "a" * 64]}),
            digest_of({"inputs": ["sha256:" + "b" * 64]}),
        )

    def test_a_changed_platform_moves_the_digest(self):
        self.assertNotEqual(
            digest_of({"platform": "Darwin 22.6.0"}),
            digest_of({"platform": "Linux 6.1.0"}),
        )


class HashingWhatTheCommandNames(unittest.TestCase):
    """`./checks/foo.sh` is the whole command, and it went unpinned.

    ADR 0014 skipped the first element as the interpreter. Four Proofs in the
    real store are a script and nothing else, so their script was pinned by
    nothing at all.
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def script(self, name="probe.sh", text="#!/bin/sh\necho ok\n"):
        path = self.root / name
        path.write_text(text)
        return path

    def test_a_script_given_as_the_whole_command_is_hashed(self):
        path = self.script()
        self.assertIn(str(path), code_in([str(path)]))

    def test_a_relative_script_is_hashed_against_the_working_directory(self):
        self.script()
        self.assertEqual(len(code_in(["./probe.sh"], cwd=self.root)), 1)

    def test_a_bare_interpreter_name_is_not_hashed(self):
        self.script("run.py", "print('ok')")
        found = code_in(["python3", "run.py"], cwd=self.root)
        self.assertEqual(list(found), [str(self.root / "run.py")])

    def test_a_flag_is_not_mistaken_for_a_file(self):
        self.assertEqual(code_in(["true", "--quiet"], cwd=self.root), {})


class Watching(unittest.TestCase):
    """Ten real Proofs run `cargo run --manifest-path X`, which compiles source
    the command never names. Only the commit caught a change to it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "main.rs").write_text("fn main() {}\n")
        (self.root / "src" / "lib.rs").write_text("pub fn f() {}\n")

    def tearDown(self):
        self.dir.cleanup()

    def test_a_watched_file_is_hashed(self):
        found = watch_paths(["src/main.rs"], cwd=self.root)
        self.assertTrue(found["src/main.rs"].startswith("sha256:"))

    def test_a_watched_directory_hashes_what_is_under_it(self):
        found = watch_paths(["src"], cwd=self.root)
        self.assertTrue(found["src"].startswith("sha256:"))

    def test_changing_a_file_under_a_watched_directory_changes_the_hash(self):
        before = watch_paths(["src"], cwd=self.root)["src"]
        (self.root / "src" / "lib.rs").write_text("pub fn g() {}\n")
        self.assertNotEqual(before, watch_paths(["src"], cwd=self.root)["src"])

    def test_a_new_file_under_a_watched_directory_changes_the_hash(self):
        before = watch_paths(["src"], cwd=self.root)["src"]
        (self.root / "src" / "extra.rs").write_text("pub fn h() {}\n")
        self.assertNotEqual(before, watch_paths(["src"], cwd=self.root)["src"])

    def test_a_rename_under_a_watched_directory_changes_the_hash(self):
        before = watch_paths(["src"], cwd=self.root)["src"]
        (self.root / "src" / "lib.rs").rename(self.root / "src" / "other.rs")
        self.assertNotEqual(before, watch_paths(["src"], cwd=self.root)["src"])

    def test_dot_entries_are_skipped(self):
        before = watch_paths(["src"], cwd=self.root)["src"]
        (self.root / "src" / ".hidden").write_text("noise\n")
        self.assertEqual(before, watch_paths(["src"], cwd=self.root)["src"])

    def test_a_path_that_is_not_there_is_recorded_as_missing(self):
        self.assertEqual(watch_paths(["nowhere"], cwd=self.root), {"nowhere": "missing"})

    def test_a_path_holding_too_many_files_is_refused(self):
        crowd = self.root / "crowd"
        crowd.mkdir()
        for index in range(WATCH_LIMIT + 1):
            (crowd / ("file%d.txt" % index)).write_text("x")
        with self.assertRaisesRegex(WatchTooLarge, "crowd"):
            watch_paths(["crowd"], cwd=self.root)

    def test_watching_reaches_the_fingerprint(self):
        record, _ = fingerprint(watch=["src"], cwd=self.root)
        self.assertIn("src", record["watch"])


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
