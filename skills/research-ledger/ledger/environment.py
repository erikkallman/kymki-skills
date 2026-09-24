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
import shlex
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


def hash_file(path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:%s" % digest.hexdigest()


def code_in(command, cwd=None) -> dict:
    """Hash every file a command names, after the first.

    `inputs` pins the data a Proof reads. Nothing pinned the code it runs, so an
    Agent could register a script, edit it, and watch every Proof over it keep
    passing. Registering the script as an Artifact does not close that: the
    Artifact is a copy the store holds and the command runs the original.

    The first element is skipped. It is the interpreter or the program, `tools`
    already records its version, and hashing the binary would go stale on every
    upgrade.

    Known limit: this pins the files named on the command line, not what those
    files import. A script whose imports moved still reads fresh.
    """
    if isinstance(command, str):
        command = shlex.split(command)
    found = {}
    for part in list(command)[1:]:
        path = Path(str(part))
        if not path.is_absolute() and cwd is not None:
            path = Path(cwd) / path
        if path.is_file():
            found[str(path)] = hash_file(path)
    return found


def _remember(cache, key, work):
    """Look it up once. A missing cache means look it up every time."""
    if cache is None:
        return work()
    if key not in cache:
        cache[key] = work()
    return cache[key]


def fingerprint(inputs=(), tools=(), cwd=None, code=None, cache=None):
    """Return the record and its hash.

    Inputs are sorted, so two Runs over the same Artifacts fingerprint alike
    whatever order the Proof listed them in.

    `cache` is a dict this borrows for the repository commit and the tool
    versions, which are the two lookups that start a subprocess. Reading a
    Dossier asks for a fingerprint once per Run, and without the cache that was
    a `git rev-parse` per Run. Code hashes are never cached: a Run goes Stale
    when a script changes, and a cached hash would hide exactly that.
    """
    record = {
        "python": sys.version.split()[0],
        "platform": "%s %s" % (platform.system(), platform.release()),
        "machine": platform.machine(),
    }
    if inputs:
        record["inputs"] = sorted(inputs)
    if code:
        record["code"] = dict(sorted(code.items()))
    if tools:
        record["tools"] = {
            name: _remember(cache, ("tool", name), lambda t=tool: _tool_version(t))
            for name, tool in (
                (tool if isinstance(tool, str) else " ".join(str(part) for part in tool), tool)
                for tool in tools
            )
        }
    if cwd is not None:
        commit = _remember(cache, ("commit", str(cwd)), lambda: _commit(Path(cwd)))
        if commit:
            record["commit"] = commit

    text = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return record, "sha256:%s" % hashlib.sha256(text.encode("utf-8")).hexdigest()
