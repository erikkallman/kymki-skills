#!/usr/bin/env python3
"""Validate the repository's published skill index and core metadata."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = ROOT / "skills"
NAME_PATTERN = re.compile(r"^[a-z0-9-]+$")


def frontmatter(content: str, path: Path, errors: list[str]) -> str:
    if not content.startswith("---\n"):
        errors.append(f"{path}: missing opening YAML delimiter")
        return ""

    end = content.find("\n---\n", 4)
    if end == -1:
        errors.append(f"{path}: missing closing YAML delimiter")
        return ""

    return content[4:end]


def scalar(metadata: str, key: str) -> str | None:
    match = re.search(rf"(?m)^{re.escape(key)}:\s*(.+?)\s*$", metadata)
    if not match:
        return None
    return match.group(1).strip().strip("\"'")


def discover_skills() -> list[Path]:
    """A skill sits directly under skills/, or one level deeper when grouped."""
    return sorted(
        set(SKILLS_ROOT.glob("*/SKILL.md")) | set(SKILLS_ROOT.glob("*/*/SKILL.md"))
    )


def validate() -> list[str]:
    errors: list[str] = []
    skill_files = discover_skills()
    if not skill_files:
        return ["No skills found under skills/[<group>/]<skill-name>/SKILL.md"]

    expected_manifest_paths: list[str] = []
    seen_names: set[str] = set()
    root_readme = (ROOT / "README.md").read_text()

    for skill_file in skill_files:
        skill_dir = skill_file.parent
        family_dir = skill_dir.parent
        content = skill_file.read_text()
        metadata = frontmatter(content, skill_file, errors)
        name = scalar(metadata, "name")
        description = scalar(metadata, "description")

        if not name:
            errors.append(f"{skill_file}: missing non-empty name")
            continue
        if not NAME_PATTERN.fullmatch(name):
            errors.append(f"{skill_file}: invalid skill name {name!r}")
        if name != skill_dir.name:
            errors.append(
                f"{skill_file}: name {name!r} does not match directory "
                f"{skill_dir.name!r}"
            )
        if name in seen_names:
            errors.append(f"{skill_file}: duplicate skill name {name!r}")
        seen_names.add(name)

        if not description or description in {">", "|", ">-", "|-"}:
            errors.append(f"{skill_file}: use a non-empty single-line description")
        if "[TODO" in content:
            errors.append(f"{skill_file}: unresolved TODO placeholder")

        relative_dir = skill_dir.relative_to(ROOT).as_posix()
        relative_skill = skill_file.relative_to(ROOT).as_posix()
        expected_manifest_paths.append(f"./{relative_dir}")

        root_link = f"(./{relative_skill})"
        if root_link not in root_readme:
            errors.append(f"README.md: missing link {root_link}")

        # Only a grouped skill has a group index to be listed in.
        if family_dir != SKILLS_ROOT:
            family_readme_path = family_dir / "README.md"
            if not family_readme_path.exists():
                errors.append(f"{family_readme_path}: missing group index")
            else:
                family_link = f"(./{name}/SKILL.md)"
                if family_link not in family_readme_path.read_text():
                    errors.append(f"{family_readme_path}: missing link {family_link}")

        openai_yaml = skill_dir / "agents" / "openai.yaml"
        if not openai_yaml.exists():
            errors.append(f"{openai_yaml}: missing client metadata")
        else:
            openai_metadata = openai_yaml.read_text()
            if f"${name}" not in openai_metadata:
                errors.append(
                    f"{openai_yaml}: default_prompt must explicitly mention ${name}"
                )

    manifest_path = ROOT / ".claude-plugin" / "plugin.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (FileNotFoundError, json.JSONDecodeError) as error:
        errors.append(f"{manifest_path}: cannot read valid JSON: {error}")
    else:
        actual_paths = manifest.get("skills")
        if actual_paths != sorted(expected_manifest_paths):
            errors.append(
                f"{manifest_path}: skills must exactly match the sorted published "
                "skill directories"
            )

    for suite in sorted(SKILLS_ROOT.glob("*/tests")) + sorted(
        SKILLS_ROOT.glob("*/*/tests")
    ):
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", str(suite)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode:
            details = result.stdout + result.stderr
            errors.append(f"{suite}: tests failed\n{details.rstrip()}")

    vocabulary_tool = (
        ROOT
        / "skills"
        / "write2"
        / "alter-write2"
        / "scripts"
        / "vocabulary.py"
    )
    try:
        vocabulary_check = subprocess.run(
            [
                sys.executable,
                "-S",
                str(vocabulary_tool),
                "check",
                "--repo-root",
                str(ROOT),
                "--all",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        errors.append(f"{vocabulary_tool}: could not run wording checks: {error}")
    else:
        if vocabulary_check.returncode:
            details = vocabulary_check.stdout + vocabulary_check.stderr
            errors.append(
                f"{vocabulary_tool}: wording checks failed\n{details.rstrip()}"
            )

    return errors


if __name__ == "__main__":
    validation_errors = validate()
    if validation_errors:
        for validation_error in validation_errors:
            print(f"ERROR: {validation_error}")
        sys.exit(1)

    print(f"Validated {len(discover_skills())} published skills.")
