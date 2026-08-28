#!/usr/bin/env python3
"""Re-run the evidence commands recorded in a repo map and report drift.

The map embeds a JSON array between <!-- evidence:start --> and
<!-- evidence:end -->. Each entry names a claim, the command that proves it, and
what the command must produce. This script runs them and fails on the first
claim the repo no longer supports.

Usage:
    python3 verify_map.py REPO_MAP.md [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

EVIDENCE = re.compile(
    r"<!--\s*evidence:start\s*-->(.*?)<!--\s*evidence:end\s*-->",
    re.DOTALL,
)
FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
SHA = re.compile(r"Derived from `([0-9a-f]{7,40})`")


def evidence(text: str, path: Path) -> list[dict]:
    block = EVIDENCE.search(text)
    if not block:
        raise SystemExit(f"{path}: no evidence block. The map cannot be verified.")

    body = block.group(1)
    fenced = FENCE.search(body)
    payload = fenced.group(1) if fenced else body

    try:
        entries = json.loads(payload)
    except json.JSONDecodeError as err:
        raise SystemExit(f"{path}: evidence block is not valid JSON: {err}") from err

    if not isinstance(entries, list):
        raise SystemExit(f"{path}: evidence block must hold a list.")
    return entries


def check(entry: dict, timeout: int) -> tuple[bool, str]:
    command = entry.get("command")
    if not command:
        return False, "entry has no command"

    try:
        run = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    except OSError as err:
        return False, f"could not run: {err}"

    expect = entry.get("expect") or {"exit": 0}

    if "exit" in expect and run.returncode != expect["exit"]:
        tail = (run.stderr or run.stdout).strip().splitlines()[-1:] or [""]
        return False, f"exit {run.returncode}, wanted {expect['exit']}: {tail[0]}"

    needle = expect.get("stdout_contains")
    if needle and needle not in run.stdout:
        return False, f"stdout lacks {needle!r}"

    return True, "ok"


def report_sha(text: str) -> None:
    match = SHA.search(text)
    if not match:
        print("note: the map records no commit SHA, so drift cannot be dated.")
        return

    recorded = match.group(1)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    if head.returncode != 0:
        return

    current = head.stdout.strip()
    if not current.startswith(recorded):
        count = subprocess.run(
            ["git", "rev-list", "--count", f"{recorded}..HEAD"],
            capture_output=True,
            text=True,
        )
        behind = count.stdout.strip() if count.returncode == 0 else "?"
        print(f"note: map derived at {recorded}, HEAD is {current[:len(recorded)]} "
              f"({behind} commits later).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    text = args.map.read_text()
    entries = evidence(text, args.map)
    report_sha(text)

    failed = 0
    for index, entry in enumerate(entries):
        claim = entry.get("claim", f"entry {index}")
        passed, detail = check(entry, args.timeout)
        status = "PASS" if passed else "DRIFT"
        print(f"{status}  {claim}")
        if not passed:
            failed += 1
            print(f"       {detail}")
            print(f"       {entry.get('command', '')}")

    total = len(entries)
    print(f"\n{total - failed}/{total} claims still hold.")
    if failed:
        print("Re-derive the drifted claims. Keep the rest as written.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
