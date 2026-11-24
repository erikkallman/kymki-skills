"""What a Run happened inside.

A Run without this is a rumour with a timestamp: "passed in August, fails in
March" has no diagnosis unless the store knows what moved. The record holds a
small fixed set of facts and never the whole environment block, which is noisy,
changes for irrelevant reasons, and carries secrets. See docs/adr/0007 and Q19.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from ledger.runner import OUTPUT_LIMIT, command_argv, execute

TOOL_TIMEOUT = 15

#: What the digest covers, and so what makes a Run Stale. The record holds more,
#: because a Run without a fingerprint is a rumour with a timestamp (ADR 0007),
#: but `python` is the interpreter of whichever process reads the store and
#: `machine` is that interpreter's architecture, so on one laptop they report
#: arm64 or x86_64 depending on which build opens the file. Neither says whether
#: the command would still pass. The commit moves on every commit, including one
#: touching nothing the command reads, and the code and watch hashes are the
#: sharper signal.
DIGEST_KEYS = ("platform", "tools", "inputs", "code", "watch")

#: A watched directory above this many files is a build tree, not source.
WATCH_LIMIT = 500


class WatchTooLarge(Exception):
    """A watched path holds more files than anyone meant to watch."""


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
    result = execute(command, timeout=TOOL_TIMEOUT)
    if result["error"]:
        return "missing"
    text = (result["stdout"] or result["stderr"]).strip()
    return text.splitlines()[0] if text else "missing"


def hash_file(path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:%s" % digest.hexdigest()


def digest_of(record: dict) -> str:
    """Hash the part of the record that should invalidate a verdict."""
    covered = {key: record[key] for key in DIGEST_KEYS if key in record}
    text = json.dumps(covered, sort_keys=True, separators=(",", ":"))
    return "sha256:%s" % hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hash_tree(path: Path, label: str) -> str:
    """One hash over every file under a directory, names included.

    Names are in it so a rename counts as a change. Dot-entries are skipped, so
    a `.git` or a `.venv` inside a watched path does not make every Run Stale.
    """
    digest = hashlib.sha256()
    found = []
    for child in sorted(path.rglob("*")):
        if any(part.startswith(".") for part in child.relative_to(path).parts):
            continue
        if child.is_file():
            found.append(child)
    if len(found) > WATCH_LIMIT:
        raise WatchTooLarge(
            "%s holds %d files and the limit is %d; name a narrower path"
            % (label, len(found), WATCH_LIMIT)
        )
    for child in found:
        digest.update(str(child.relative_to(path)).encode("utf-8"))
        digest.update(hash_file(child).encode("utf-8"))
    return "sha256:%s" % digest.hexdigest()


def watch_paths(paths, cwd=None) -> dict:
    """Hash paths whose contents matter beyond the command line.

    A command like `cargo run --manifest-path x/Cargo.toml` compiles source it
    never names, so nothing the command says pins that source. `watch` is how a
    Proof says where it is. A file is hashed. A directory is hashed whole.
    """
    found = {}
    for given in paths:
        path = Path(str(given))
        if not path.is_absolute() and cwd is not None:
            path = Path(cwd) / path
        if path.is_file():
            found[str(given)] = hash_file(path)
        elif path.is_dir():
            found[str(given)] = _hash_tree(path, str(given))
        else:
            found[str(given)] = "missing"
    return found


def code_in(command, cwd=None) -> dict:
    """Hash every file a command names, after the first.

    `inputs` pins the data a Proof reads. Nothing pinned the code it runs, so an
    Agent could register a script, edit it, and watch every Proof over it keep
    passing. Registering the script as an Artifact does not close that: the
    Artifact is a copy the store holds and the command runs the original.

    Every element that names an existing file is hashed, the first included. An
    earlier version skipped the first as the interpreter, which pinned nothing at
    all for `./checks/no_reported_state_spread.sh`, where the script is the whole
    command. Four Proofs in a real store were unpinned that way.

    A bare `python3` names no file and is skipped by that alone. An interpreter
    given by absolute path is hashed, so a toolchain upgrade marks those Runs
    Stale, which is the cost of the simpler rule.

    Known limit: this pins the files named on the command line, not what those
    files import or compile. Use `watch` for that.
    """
    if isinstance(command, str):
        command = shlex.split(command)
    found = {}
    for part in list(command):
        path = Path(str(part))
        if not path.is_absolute() and cwd is not None:
            path = Path(cwd) / path
        if path.is_file():
            found[str(path)] = hash_file(path)
    return found


def tool_files(tools, cwd) -> dict:
    """Pin tool executables and file arguments without invoking them."""
    found = {}
    search_path = os.pathsep.join(str(Path(cwd) / part) for part in os.get_exec_path())
    for tool in tools:
        command = [tool] if isinstance(tool, str) else list(tool)
        if not command:
            continue
        if not os.path.dirname(command[0]):
            executable = shutil.which(command[0], path=search_path)
            if executable:
                command[0] = executable
        found.update(code_in(command, cwd=cwd))
    return found


def execution_review(command, cwd, timeout, **scope):
    """Describe the exact local execution a caller can approve."""
    argv = command_argv(command)
    directory = Path(cwd).resolve()
    request = dict(scope, command=argv, cwd=str(directory), timeout_seconds=timeout,
                   output_limit_bytes=OUTPUT_LIMIT, command_files=tool_files([argv], cwd=directory))
    payload = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"execution": request, "approval": "sha256:" + hashlib.sha256(payload).hexdigest()}


def _remember(cache, key, work):
    """Look it up once. A missing cache means look it up every time."""
    if cache is None:
        return work()
    if key not in cache:
        cache[key] = work()
    return cache[key]


def fingerprint(inputs=(), tools=(), cwd=None, code=None, cache=None, watch=None,
                recorded_tools=None):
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
    if watch:
        record["watch"] = (
            watch if isinstance(watch, dict) else watch_paths(watch, cwd=cwd)
        )
    if recorded_tools is not None:
        if recorded_tools:
            record["tools"] = recorded_tools
    elif tools:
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

    return record, digest_of(record)
