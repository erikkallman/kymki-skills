#!/usr/bin/env python3
"""Manage and check per-skill wording rules."""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


VERSION = 1
ID_PATTERN = re.compile(r"^[a-z0-9-]+$")
INSTRUCTION_SUFFIXES = {".md", ".txt", ".yaml", ".yml"}


class VocabularyError(ValueError):
    """Report invalid input or an invalid vocabulary registry."""


@dataclass(frozen=True, order=True)
class Violation:
    skill: str
    path: str
    line: int
    column: int
    rule: str


def inferred_repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def normalize_literal(value: str) -> str:
    value = value.strip()
    if not value:
        raise VocabularyError("A literal must contain at least one character.")
    if "\n" in value or "\r" in value:
        raise VocabularyError("A literal must fit on one line.")
    return value.casefold()


def literal_regex(value: str) -> re.Pattern[str]:
    words = value.split()
    expression = r"\s+".join(re.escape(word) for word in words)
    if value[0].isalnum():
        expression = r"(?<!\w)" + expression
    if value[-1].isalnum():
        expression += r"(?!\w)"
    return re.compile(expression, re.IGNORECASE)


def validate_profile(data: object, expected_skill: str, path: Path) -> dict:
    if not isinstance(data, dict):
        raise VocabularyError(f"{path}: registry must be a JSON object")
    if data.get("version") != VERSION:
        raise VocabularyError(f"{path}: version must equal {VERSION}")
    if data.get("skill") != expected_skill:
        raise VocabularyError(
            f"{path}: skill must equal the directory name {expected_skill!r}"
        )

    literals = data.get("blocked_literals")
    if not isinstance(literals, list) or not all(
        isinstance(item, str) for item in literals
    ):
        raise VocabularyError(f"{path}: blocked_literals must be a string array")
    normalized_literals = [normalize_literal(item) for item in literals]
    if literals != sorted(normalized_literals):
        raise VocabularyError(
            f"{path}: blocked_literals must be normalized, unique, and sorted"
        )
    if len(set(normalized_literals)) != len(normalized_literals):
        raise VocabularyError(f"{path}: blocked_literals contains duplicates")

    patterns = data.get("blocked_patterns")
    if not isinstance(patterns, list):
        raise VocabularyError(f"{path}: blocked_patterns must be an array")

    pattern_ids: set[str] = set()
    normalized_patterns: list[dict] = []
    for pattern in patterns:
        if not isinstance(pattern, dict):
            raise VocabularyError(f"{path}: each blocked pattern must be an object")
        pattern_id = pattern.get("id")
        instruction = pattern.get("instruction")
        regexes = pattern.get("regexes")
        if not isinstance(pattern_id, str) or not ID_PATTERN.fullmatch(pattern_id):
            raise VocabularyError(f"{path}: invalid pattern id {pattern_id!r}")
        if pattern_id in pattern_ids:
            raise VocabularyError(f"{path}: duplicate pattern id {pattern_id!r}")
        pattern_ids.add(pattern_id)
        if not isinstance(instruction, str) or not instruction.strip():
            raise VocabularyError(
                f"{path}: pattern {pattern_id!r} needs an instruction"
            )
        if not isinstance(regexes, list) or not regexes or not all(
            isinstance(item, str) and item for item in regexes
        ):
            raise VocabularyError(
                f"{path}: pattern {pattern_id!r} needs one or more regexes"
            )
        if regexes != sorted(set(regexes)):
            raise VocabularyError(
                f"{path}: regexes for {pattern_id!r} must be unique and sorted"
            )
        for expression in regexes:
            try:
                re.compile(expression, re.IGNORECASE)
            except re.error as error:
                raise VocabularyError(
                    f"{path}: invalid regex in {pattern_id!r}: {error}"
                ) from error
        normalized_patterns.append(pattern)

    if [item["id"] for item in patterns] != sorted(pattern_ids):
        raise VocabularyError(f"{path}: blocked_patterns must be sorted by id")

    return {
        "version": VERSION,
        "skill": expected_skill,
        "blocked_literals": normalized_literals,
        "blocked_patterns": normalized_patterns,
    }


def discover_skills(repo_root: Path) -> dict[str, Path]:
    family = repo_root / "skills" / "write2"
    return {
        path.name: path
        for path in sorted(family.iterdir())
        if path.is_dir() and (path / "SKILL.md").exists()
    }


def select_skills(
    repo_root: Path, requested: list[str] | None, use_all: bool
) -> list[Path]:
    available = discover_skills(repo_root)
    if use_all:
        return list(available.values())

    selected: list[Path] = []
    missing: list[str] = []
    for name in requested or []:
        if name in available:
            selected.append(available[name])
        else:
            missing.append(name)
    if missing:
        details = []
        for name in missing:
            matches = difflib.get_close_matches(name, available, n=1, cutoff=0.5)
            hint = f"; closest match: {matches[0]}" if matches else ""
            details.append(f"{name!r}{hint}")
        raise VocabularyError("Unknown skill: " + ", ".join(details))
    return list(dict.fromkeys(selected))


def profile_path(skill_dir: Path) -> Path:
    return skill_dir / "references" / "vocabulary.json"


def load_profile(skill_dir: Path) -> dict:
    path = profile_path(skill_dir)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise VocabularyError(f"{path}: registry is missing") from error
    except json.JSONDecodeError as error:
        raise VocabularyError(f"{path}: invalid JSON: {error}") from error
    return validate_profile(raw, skill_dir.name, path)


def write_profiles(plans: list[tuple[Path, dict]]) -> None:
    staged: list[tuple[Path, Path]] = []
    try:
        for destination, data in plans:
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".vocabulary-", suffix=".json", dir=destination.parent
            )
            temporary = Path(temporary_name)
            with os.fdopen(descriptor, "w") as stream:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            staged.append((temporary, destination))
        for temporary, destination in staged:
            os.replace(temporary, destination)
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)


def instruction_files(skill_dir: Path) -> list[Path]:
    files = [skill_dir / "SKILL.md"]
    for folder_name in ("agents", "references"):
        folder = skill_dir / folder_name
        if folder.exists():
            files.extend(
                path
                for path in folder.rglob("*")
                if path.is_file()
                and path.suffix in INSTRUCTION_SUFFIXES
                and path.name != "vocabulary.json"
            )
    return sorted(set(files))


def location(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_break = text.rfind("\n", 0, offset)
    column = offset - last_break
    return line, column


def scan_text(skill: str, path_label: str, text: str, profile: dict) -> list[Violation]:
    violations: list[Violation] = []
    for literal in profile["blocked_literals"]:
        for match in literal_regex(literal).finditer(text):
            line, column = location(text, match.start())
            violations.append(
                Violation(skill, path_label, line, column, f"literal:{literal}")
            )
    for pattern in profile["blocked_patterns"]:
        for expression in pattern["regexes"]:
            matcher = re.compile(expression, re.IGNORECASE)
            for match in matcher.finditer(text):
                line, column = location(text, match.start())
                violations.append(
                    Violation(
                        skill,
                        path_label,
                        line,
                        column,
                        f"pattern:{pattern['id']}",
                    )
                )
    return violations


def scan_skill(skill_dir: Path, profile: dict) -> list[Violation]:
    violations: list[Violation] = []
    for path in instruction_files(skill_dir):
        violations.extend(
            scan_text(
                skill_dir.name,
                path.relative_to(skill_dir).as_posix(),
                path.read_text(),
                profile,
            )
        )
    return violations


def target_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--skill", action="append", dest="skills")
    group.add_argument("--all", action="store_true")


def shared_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--repo-root", type=Path, default=inferred_repo_root(), help=argparse.SUPPRESS
    )
    target_options(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    block_literal = commands.add_parser("block-literal")
    shared_options(block_literal)
    block_literal.add_argument("--literal", action="append", required=True)

    allow_literal = commands.add_parser("allow-literal")
    shared_options(allow_literal)
    allow_literal.add_argument("--literal", action="append", required=True)

    block_pattern = commands.add_parser("block-pattern")
    shared_options(block_pattern)
    block_pattern.add_argument("--id", required=True)
    block_pattern.add_argument("--instruction", required=True)
    block_pattern.add_argument("--regex", action="append", required=True)

    allow_pattern = commands.add_parser("allow-pattern")
    shared_options(allow_pattern)
    allow_pattern.add_argument("--id", required=True)

    list_rules = commands.add_parser("list")
    shared_options(list_rules)
    list_rules.add_argument("--json", action="store_true")

    check = commands.add_parser("check")
    shared_options(check)
    check_input = check.add_mutually_exclusive_group()
    check_input.add_argument("--file", action="append", type=Path)
    check_input.add_argument("--stdin", action="store_true")

    return parser


def mutate_literals(
    skill_dirs: list[Path], raw_literals: list[str], allow: bool
) -> tuple[list[tuple[Path, dict]], list[str]]:
    literals = sorted({normalize_literal(value) for value in raw_literals})
    plans: list[tuple[Path, dict]] = []
    messages: list[str] = []

    for skill_dir in skill_dirs:
        profiles = load_profile(skill_dir)
        updated = copy.deepcopy(profiles)
        if not allow:
            for literal in literals:
                if literal in skill_dir.name.casefold():
                    raise VocabularyError(
                        f"{literal!r} conflicts with required skill name "
                        f"{skill_dir.name!r}"
                    )
            values = sorted(set(updated["blocked_literals"]) | set(literals))
        else:
            values = [
                value
                for value in updated["blocked_literals"]
                if value not in set(literals)
            ]
        changed = values != updated["blocked_literals"]
        updated["blocked_literals"] = values
        validate_profile(updated, skill_dir.name, profile_path(skill_dir))
        if changed:
            plans.append((profile_path(skill_dir), updated))
        messages.append(f"{skill_dir.name}: {'updated' if changed else 'unchanged'}")
    return plans, messages


def mutate_pattern(
    skill_dirs: list[Path],
    pattern_id: str,
    instruction: str | None,
    regexes: list[str] | None,
    allow: bool,
) -> tuple[list[tuple[Path, dict]], list[str]]:
    pattern_id = pattern_id.strip().casefold()
    if not ID_PATTERN.fullmatch(pattern_id):
        raise VocabularyError(f"Invalid pattern id {pattern_id!r}")

    candidate = None
    if not allow:
        candidate = {
            "id": pattern_id,
            "instruction": (instruction or "").strip(),
            "regexes": sorted(set(regexes or [])),
        }
        validate_profile(
            {
                "version": VERSION,
                "skill": "_check",
                "blocked_literals": [],
                "blocked_patterns": [candidate],
            },
            "_check",
            Path("<arguments>"),
        )

    plans: list[tuple[Path, dict]] = []
    messages: list[str] = []
    for skill_dir in skill_dirs:
        profile = load_profile(skill_dir)
        updated = copy.deepcopy(profile)
        existing = {
            item["id"]: item for item in updated["blocked_patterns"]
        }.get(pattern_id)
        if allow:
            updated["blocked_patterns"] = [
                item
                for item in updated["blocked_patterns"]
                if item["id"] != pattern_id
            ]
        elif existing is None:
            updated["blocked_patterns"].append(candidate)
            updated["blocked_patterns"].sort(key=lambda item: item["id"])
        elif existing != candidate:
            raise VocabularyError(
                f"{skill_dir.name}: pattern {pattern_id!r} already has "
                "different contents"
            )

        changed = updated != profile
        validate_profile(updated, skill_dir.name, profile_path(skill_dir))
        if changed:
            plans.append((profile_path(skill_dir), updated))
        messages.append(f"{skill_dir.name}: {'updated' if changed else 'unchanged'}")
    return plans, messages


def print_rules(skill_dirs: list[Path], as_json: bool) -> None:
    profiles = {skill_dir.name: load_profile(skill_dir) for skill_dir in skill_dirs}
    if as_json:
        print(json.dumps(profiles, indent=2, ensure_ascii=False))
        return
    for skill, profile in profiles.items():
        print(skill)
        print("  blocked literals:")
        for value in profile["blocked_literals"]:
            print(f"    - {value}")
        print("  blocked patterns:")
        for pattern in profile["blocked_patterns"]:
            print(f"    - {pattern['id']}: {pattern['instruction']}")


def check_rules(
    skill_dirs: list[Path],
    files: list[Path] | None,
    use_stdin: bool,
) -> int:
    violations: list[Violation] = []
    stdin_text = sys.stdin.read() if use_stdin else None
    for skill_dir in skill_dirs:
        profile = load_profile(skill_dir)
        if files:
            for path in files:
                violations.extend(
                    scan_text(skill_dir.name, str(path), path.read_text(), profile)
                )
        elif use_stdin:
            violations.extend(
                scan_text(skill_dir.name, "<stdin>", stdin_text or "", profile)
            )
        else:
            violations.extend(scan_skill(skill_dir, profile))

    for violation in sorted(violations):
        print(
            f"{violation.skill}:{violation.path}:{violation.line}:"
            f"{violation.column}: {violation.rule}"
        )
    if violations:
        print(f"Found {len(violations)} wording-rule violation(s).")
        return 1
    print(f"Checked {len(skill_dirs)} skill(s); no wording-rule violations.")
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        repo_root = args.repo_root.resolve()
        skill_dirs = select_skills(repo_root, args.skills, args.all)

        if args.command == "block-literal":
            plans, messages = mutate_literals(
                skill_dirs, args.literal, allow=False
            )
            write_profiles(plans)
            print("\n".join(messages))
            return check_rules(skill_dirs, None, False)
        if args.command == "allow-literal":
            plans, messages = mutate_literals(skill_dirs, args.literal, allow=True)
            write_profiles(plans)
            print("\n".join(messages))
            return 0
        if args.command == "block-pattern":
            plans, messages = mutate_pattern(
                skill_dirs,
                args.id,
                args.instruction,
                args.regex,
                allow=False,
            )
            write_profiles(plans)
            print("\n".join(messages))
            return check_rules(skill_dirs, None, False)
        if args.command == "allow-pattern":
            plans, messages = mutate_pattern(
                skill_dirs, args.id, None, None, allow=True
            )
            write_profiles(plans)
            print("\n".join(messages))
            return 0
        if args.command == "list":
            print_rules(skill_dirs, args.json)
            return 0
        if args.command == "check":
            return check_rules(skill_dirs, args.file, args.stdin)
        raise VocabularyError(f"Unknown command {args.command!r}")
    except (OSError, VocabularyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
