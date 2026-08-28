#!/usr/bin/env python3
"""Check Metaline sidecars without changing source or sidecar files."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


METALINES_DIRECTORY = ".metalines"
METALINES_SUFFIX = ".metalines"

_HASH_HEADER = re.compile(
    r"^##[ \t]+(?:(?:lines?)[ \t]+)?(?P<spec>.*?)[ \t]*$",
    re.IGNORECASE,
)
_HASH_CANDIDATE = re.compile(
    r"^##[ \t]+(?:lines?\b|[0-9])",
    re.IGNORECASE,
)
_COLON_HEADER = re.compile(
    r"^lines?[ \t]+(?P<spec>.*):[ \t]*$",
    re.IGNORECASE,
)
_COLON_CANDIDATE = re.compile(
    r"^lines?\b.*:[ \t]*$",
    re.IGNORECASE,
)
_LEGACY_HEADER = re.compile(
    r"^;;;[ \t]+metaline[ \t]+(?P<spec>.*?)[ \t]*$",
    re.IGNORECASE,
)
_LEGACY_CANDIDATE = re.compile(
    r"^;;;[ \t]+metaline\b",
    re.IGNORECASE,
)
_LEGACY_PREAMBLE = re.compile(
    r"^;;;[ \t]+metaline[ \t]+entries[ \t]+v2[ \t]*$",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"^[0-9]+$")
_RANGE = re.compile(r"^(?P<start>[0-9]+)[ \t]*-[ \t]*(?P<end>[0-9]+)$")


@dataclass(frozen=True)
class Issue:
    """One actionable validation failure."""

    path: Path
    message: str
    line: int | None = None

    def render(self) -> str:
        location = str(self.path)
        if self.line is not None:
            location = f"{location}:{self.line}"
        return f"ERROR {location}: {self.message}"


@dataclass(frozen=True)
class Entry:
    """One parsed sidecar entry."""

    header_line: int
    anchors: tuple[int, ...]
    body: str


@dataclass(frozen=True)
class ParsedSidecar:
    """Parsed entries and syntax/body failures from one sidecar."""

    entries: tuple[Entry, ...]
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class CheckResult:
    """Validation result for one source-sidecar pair."""

    source: Path
    sidecar: Path | None
    source_lines: int
    entries: int
    anchors: int
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class _Header:
    """Classification of a header-looking sidecar line."""

    anchors: tuple[int, ...] | None
    error: str | None = None


def _git_root(source: Path) -> Path | None:
    """Return SOURCE's Git worktree root without taking repository locks."""

    environment = os.environ.copy()
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = subprocess.run(
            ["git", "-C", str(source.parent), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=environment,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if result.returncode:
        return None
    output = result.stdout.strip()
    if not output:
        return None

    root = Path(output).expanduser().resolve()
    try:
        source.relative_to(root)
    except ValueError:
        return None
    return root


def _nearest_metalines_root(source: Path) -> Path | None:
    """Return the nearest ancestor that already owns a .metalines directory."""

    for ancestor in (source.parent, *source.parent.parents):
        if (ancestor / METALINES_DIRECTORY).is_dir():
            return ancestor
    return None


def resolve_sidecar(source_path: Path, root: Path | None = None) -> Path:
    """Return the canonical sidecar path for SOURCE_PATH.

    An explicit ROOT wins. Otherwise, prefer the nearest ancestor with an
    existing ``.metalines`` directory, then the Git root, then the source's
    parent directory.
    """

    source = source_path.expanduser().resolve()
    if root is not None:
        storage_root = root.expanduser().resolve()
        if not storage_root.is_dir():
            raise ValueError(f"--root is not an existing directory: {storage_root}")
    else:
        storage_root = (
            _nearest_metalines_root(source) or _git_root(source) or source.parent
        )

    try:
        relative_source = source.relative_to(storage_root)
    except ValueError as error:
        raise ValueError(
            f"source is outside the selected storage root {storage_root}"
        ) from error

    relative_sidecar = Path(f"{relative_source}{METALINES_SUFFIX}")
    return storage_root / METALINES_DIRECTORY / relative_sidecar


def parse_line_spec(spec: str) -> tuple[int, ...]:
    """Parse Metaline's comma-separated line and inclusive-range syntax."""

    if not spec.strip():
        raise ValueError("line specification is empty")

    anchors: list[int] = []
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            raise ValueError("line specification contains an empty comma segment")

        if _NUMBER.fullmatch(part):
            values = (int(part),)
        else:
            match = _RANGE.fullmatch(part)
            if match is None:
                raise ValueError(
                    f"invalid segment {part!r}; expected a line number or N-M range"
                )
            start = int(match.group("start"))
            end = int(match.group("end"))
            lower, upper = sorted((start, end))
            values = range(lower, upper + 1)

        for value in values:
            if value < 1:
                raise ValueError("line numbers must be positive and 1-based")
            anchors.append(value)

    return tuple(anchors)


def _classify_header(line: str) -> _Header | None:
    """Parse LINE when it is an accepted or malformed-looking entry header."""

    if _LEGACY_PREAMBLE.fullmatch(line):
        return None

    if _HASH_CANDIDATE.match(line):
        match = _HASH_HEADER.fullmatch(line)
        spec = match.group("spec") if match is not None else ""
        try:
            return _Header(parse_line_spec(spec))
        except ValueError as error:
            return _Header(None, str(error))

    if _COLON_CANDIDATE.match(line):
        match = _COLON_HEADER.fullmatch(line)
        spec = match.group("spec") if match is not None else ""
        try:
            return _Header(parse_line_spec(spec))
        except ValueError as error:
            return _Header(None, str(error))

    if _LEGACY_CANDIDATE.match(line):
        match = _LEGACY_HEADER.fullmatch(line)
        spec = match.group("spec") if match is not None else ""
        if not _NUMBER.fullmatch(spec.strip()):
            return _Header(None, "legacy headers require one positive line number")
        anchor = int(spec)
        if anchor < 1:
            return _Header(None, "line numbers must be positive and 1-based")
        return _Header((anchor,))

    return None


def parse_sidecar(text: str, path: Path) -> ParsedSidecar:
    """Parse TEXT and report malformed headers and empty entry bodies."""

    entries: list[Entry] = []
    issues: list[Issue] = []
    current_line: int | None = None
    current_anchors: tuple[int, ...] = ()
    body_lines: list[str] = []

    def finish_entry() -> None:
        nonlocal current_line, current_anchors, body_lines
        if current_line is None:
            return
        body = "\n".join(body_lines)
        entries.append(Entry(current_line, current_anchors, body))
        if not body.strip():
            issues.append(Issue(path, "entry has an empty note body", current_line))
        current_line = None
        current_anchors = ()
        body_lines = []

    for line_number, line in enumerate(text.splitlines(), start=1):
        header = _classify_header(line)
        if header is None:
            if current_line is not None:
                body_lines.append(line)
            continue

        finish_entry()
        if header.error is not None:
            issues.append(
                Issue(
                    path,
                    f"malformed Metaline header ({header.error}): {line!r}",
                    line_number,
                )
            )
            continue

        current_line = line_number
        current_anchors = header.anchors or ()
        body_lines = []

    finish_entry()
    return ParsedSidecar(tuple(entries), tuple(issues))


def _logical_line_count(source: Path) -> int:
    """Return Emacs-compatible 1-based logical line count for SOURCE."""

    return source.read_bytes().count(b"\n") + 1


def check_source(source_path: Path, root: Path | None = None) -> CheckResult:
    """Check SOURCE_PATH and its canonical Metaline sidecar."""

    source = source_path.expanduser().resolve()
    if not source.exists():
        issue = Issue(source, "source file does not exist")
        return CheckResult(source, None, 0, 0, 0, (issue,))
    if not source.is_file():
        issue = Issue(source, "source path is not a regular file")
        return CheckResult(source, None, 0, 0, 0, (issue,))

    try:
        sidecar = resolve_sidecar(source, root)
    except ValueError as error:
        issue = Issue(source, str(error))
        return CheckResult(source, None, 0, 0, 0, (issue,))

    if not sidecar.exists():
        issue = Issue(sidecar, f"sidecar does not exist for source {source}")
        return CheckResult(source, sidecar, 0, 0, 0, (issue,))
    if not sidecar.is_file():
        issue = Issue(sidecar, "sidecar path is not a regular file")
        return CheckResult(source, sidecar, 0, 0, 0, (issue,))

    try:
        source_lines = _logical_line_count(source)
    except OSError as error:
        issue = Issue(source, f"could not read source file: {error}")
        return CheckResult(source, sidecar, 0, 0, 0, (issue,))

    try:
        sidecar_text = sidecar.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        issue = Issue(sidecar, f"could not read sidecar as UTF-8: {error}")
        return CheckResult(source, sidecar, source_lines, 0, 0, (issue,))

    parsed = parse_sidecar(sidecar_text, sidecar)
    issues = list(parsed.issues)
    claimed_at: dict[int, int] = {}

    for entry in parsed.entries:
        for anchor in entry.anchors:
            previous = claimed_at.get(anchor)
            if previous is not None:
                issues.append(
                    Issue(
                        sidecar,
                        (
                            f"duplicate or overlapping anchor {anchor}; "
                            f"first claimed by header on line {previous}"
                        ),
                        entry.header_line,
                    )
                )
            else:
                claimed_at[anchor] = entry.header_line

            if anchor > source_lines:
                issues.append(
                    Issue(
                        sidecar,
                        (
                            f"anchor {anchor} exceeds source line count "
                            f"{source_lines} for {source}"
                        ),
                        entry.header_line,
                    )
                )

    return CheckResult(
        source,
        sidecar,
        source_lines,
        len(parsed.entries),
        len(claimed_at),
        tuple(issues),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check canonical Metaline sidecars without modifying them."
    )
    parser.add_argument(
        "sources",
        nargs="+",
        type=Path,
        help="source files whose .metalines sidecars should be checked",
    )
    parser.add_argument(
        "--root",
        type=Path,
        help="explicit storage root; overrides .metalines and Git root discovery",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress successful per-file and summary output",
    )
    return parser


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or f"{singular}s")


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    results = [check_source(source, arguments.root) for source in arguments.sources]

    error_count = 0
    for result in results:
        if result.issues:
            for issue in result.issues:
                print(issue.render(), file=sys.stderr)
            error_count += len(result.issues)
        elif not arguments.quiet:
            print(
                f"OK {result.source} -> {result.sidecar} "
                f"({result.entries} {_plural(result.entries, 'entry', 'entries')}, "
                f"{result.anchors} {_plural(result.anchors, 'anchor')}, "
                f"{result.source_lines} source "
                f"{_plural(result.source_lines, 'line')})"
            )

    source_count = len(results)
    if error_count:
        print(
            f"FAIL checked {source_count} {_plural(source_count, 'source')}: "
            f"{error_count} {_plural(error_count, 'error')}",
            file=sys.stderr,
        )
        return 1

    if not arguments.quiet:
        print(
            f"Checked {source_count} {_plural(source_count, 'source')}: "
            "all Metaline sidecars are valid."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
