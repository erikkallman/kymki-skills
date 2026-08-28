"""What a Run happened inside.

A Run without this is a rumour with a timestamp: "passed in August, fails in
March" has no diagnosis unless the store knows what moved. The record holds a
small fixed set of facts and never the whole environment block, which is noisy,
changes for irrelevant reasons, and carries secrets. See docs/adr/0007 and Q19.
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

TOOL_TIMEOUT = 15


def _commit(cwd) -> str:
    try:
        finished = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=TOOL_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if finished.returncode != 0:
        return ""
    return finished.stdout.decode("utf-8", "replace").strip()


def _tool_version(command) -> str:
    if isinstance(command, str):
        command = [command, "--version"]
    try:
        finished = subprocess.run(
            [str(part) for part in command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TOOL_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "missing"
    text = finished.stdout.decode("utf-8", "replace").strip()
    return text.splitlines()[0] if text else "missing"


def fingerprint(inputs=(), tools=(), cwd=None):
    """Return the record and its hash.

    Inputs are sorted, so two Runs over the same Artifacts fingerprint alike
    whatever order the Proof listed them in.
    """
    record = {
        "python": sys.version.split()[0],
        "platform": "%s %s" % (platform.system(), platform.release()),
        "machine": platform.machine(),
    }
    if inputs:
        record["inputs"] = sorted(inputs)
    if tools:
        record["tools"] = {
            (tool if isinstance(tool, str) else " ".join(str(part) for part in tool)):
                _tool_version(tool)
            for tool in tools
        }
    if cwd is not None:
        commit = _commit(Path(cwd))
        if commit:
            record["commit"] = commit

    text = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return record, "sha256:%s" % hashlib.sha256(text.encode("utf-8")).hexdigest()
