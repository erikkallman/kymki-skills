"""Focused tests for the read-only Metaline sidecar checker."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_metalines.py"
SPEC = importlib.util.spec_from_file_location("check_metalines", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
check_metalines = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check_metalines
SPEC.loader.exec_module(check_metalines)


class TemporaryProject(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def source(self, relative: str = "src/example.py", lines: int = 8) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(f"source line {number}" for number in range(1, lines + 1)),
            encoding="utf-8",
        )
        return path

    def sidecar(self, source: Path, text: str, root: Path | None = None) -> Path:
        storage_root = root or self.root
        relative = source.resolve().relative_to(storage_root.resolve())
        path = storage_root / ".metalines" / Path(f"{relative}.metalines")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class SidecarPathMapping(TemporaryProject):
    def test_nearest_existing_metalines_directory_wins(self) -> None:
        source = self.source("nested/src/example.py")
        (self.root / ".metalines").mkdir()
        nested_root = self.root / "nested"
        (nested_root / ".metalines").mkdir()

        with mock.patch.object(check_metalines, "_git_root") as git_root:
            actual = check_metalines.resolve_sidecar(source)

        canonical_nested_root = nested_root.resolve()
        self.assertEqual(
            actual,
            canonical_nested_root
            / ".metalines"
            / "src"
            / "example.py.metalines",
        )
        git_root.assert_not_called()

    def test_git_root_is_used_when_no_metalines_directory_exists(self) -> None:
        source = self.source()

        with mock.patch.object(
            check_metalines, "_git_root", return_value=self.root.resolve()
        ):
            actual = check_metalines.resolve_sidecar(source)

        self.assertEqual(
            actual,
            self.root.resolve()
            / ".metalines"
            / "src"
            / "example.py.metalines",
        )

    def test_source_parent_is_the_final_fallback(self) -> None:
        source = self.source("loose.py")

        with mock.patch.object(check_metalines, "_git_root", return_value=None):
            actual = check_metalines.resolve_sidecar(source)

        self.assertEqual(
            actual,
            self.root.resolve() / ".metalines" / "loose.py.metalines",
        )

    def test_explicit_root_overrides_nearer_discovery(self) -> None:
        source = self.source("nested/src/example.py")
        (self.root / "nested" / ".metalines").mkdir()

        actual = check_metalines.resolve_sidecar(source, self.root)

        self.assertEqual(
            actual,
            self.root.resolve()
            / ".metalines"
            / "nested"
            / "src"
            / "example.py.metalines",
        )


class SidecarValidation(TemporaryProject):
    def messages(self, result: object) -> list[str]:
        return [issue.message for issue in result.issues]

    def test_accepts_all_headers_multiline_bodies_and_ranges(self) -> None:
        source = self.source(lines=8)
        self.sidecar(
            source,
            """# Metaline notes

## Line 1
First body line.
Second body line.

## 2
Numeric hash header.

Line 3:
Colon header.

## Lines 4-5,7
Range and comma anchors.

;;; metaline 8
Legacy header.
""",
        )

        result = check_metalines.check_source(source, self.root)

        self.assertEqual(result.issues, ())
        self.assertEqual(result.entries, 5)
        self.assertEqual(result.anchors, 7)
        self.assertEqual(result.source_lines, 8)

    def test_reports_duplicate_and_overlapping_anchors(self) -> None:
        source = self.source(lines=5)
        self.sidecar(
            source,
            """## Lines 1-3
First entry.

## Lines 3,4
Second entry.
""",
        )

        result = check_metalines.check_source(source, self.root)

        self.assertTrue(
            any("duplicate or overlapping anchor 3" in item for item in self.messages(result))
        )

    def test_reports_anchor_beyond_current_source(self) -> None:
        source = self.source(lines=3)
        self.sidecar(source, "## Line 4\nToo far.\n")

        result = check_metalines.check_source(source, self.root)

        self.assertTrue(
            any("anchor 4 exceeds source line count 3" in item for item in self.messages(result))
        )

    def test_reports_empty_note_body(self) -> None:
        source = self.source(lines=3)
        self.sidecar(
            source,
            """## Line 1


## Line 2
This entry has text.
""",
        )

        result = check_metalines.check_source(source, self.root)

        self.assertTrue(
            any("empty note body" in item for item in self.messages(result))
        )

    def test_reports_malformed_range_in_header_looking_entry(self) -> None:
        source = self.source(lines=3)
        self.sidecar(source, "## Lines 1-\nMalformed range body.\n")

        result = check_metalines.check_source(source, self.root)

        self.assertTrue(
            any("malformed Metaline header" in item for item in self.messages(result))
        )
        self.assertTrue(any("1-" in item for item in self.messages(result)))

    def test_legacy_storage_preamble_is_not_a_malformed_entry(self) -> None:
        source = self.source(lines=2)
        self.sidecar(
            source,
            """;;; metaline entries v2

;;; metaline 1
Legacy note.
""",
        )

        result = check_metalines.check_source(source, self.root)

        self.assertEqual(result.issues, ())
        self.assertEqual(result.entries, 1)

    def test_reports_missing_source(self) -> None:
        result = check_metalines.check_source(self.root / "missing.py", self.root)

        self.assertTrue(any("source file does not exist" in item for item in self.messages(result)))

    def test_reports_missing_sidecar(self) -> None:
        source = self.source()

        result = check_metalines.check_source(source, self.root)

        self.assertTrue(any("sidecar does not exist" in item for item in self.messages(result)))


class CommandLineOutput(TemporaryProject):
    def test_quiet_suppresses_success_output(self) -> None:
        source = self.source(lines=1)
        self.sidecar(source, "## Line 1\nValid note.\n")
        stdout = io.StringIO()
        stderr = io.StringIO()

        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = check_metalines.main(
                ["--root", str(self.root), "--quiet", str(source)]
            )

        self.assertEqual(status, 0)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")

    def test_success_output_names_pair_and_counts(self) -> None:
        source = self.source(lines=2)
        sidecar = self.sidecar(
            source,
            "## Line 1\nFirst valid note.\n\n## Line 2\nSecond valid note.\n",
        )
        stdout = io.StringIO()

        with contextlib.redirect_stdout(stdout):
            status = check_metalines.main(["--root", str(self.root), str(source)])

        output = stdout.getvalue()
        self.assertEqual(status, 0)
        self.assertIn(str(source), output)
        self.assertIn(str(sidecar), output)
        self.assertIn("2 entries, 2 anchors, 2 source lines", output)


if __name__ == "__main__":
    unittest.main()
