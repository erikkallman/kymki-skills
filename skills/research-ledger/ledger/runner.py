"""Running an execution Proof and reading a verdict off the result.

The store runs the command and decides the verdict. An Agent never states it.
See docs/adr/0007.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shlex
import subprocess
from pathlib import Path

from ledger.environment import tool_files
from ledger.validate import EXPECTATIONS

#: A number as a command prints one, including scientific notation.
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

DEFAULT_TIMEOUT = 600


def execution_review(command, cwd, timeout, **scope):
    """Describe the exact local execution a caller can approve."""
    argv = shlex.split(command) if isinstance(command, str) else [str(part) for part in command]
    directory = Path(cwd).resolve()
    request = dict(scope, command=argv, cwd=str(directory), timeout_seconds=timeout,
                   command_files=tool_files([argv], cwd=directory))
    payload = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"execution": request, "approval": "sha256:" + hashlib.sha256(payload).hexdigest()}


def execute(command, cwd=None, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """Run one command and report what happened, without judging it."""
    if isinstance(command, str):
        command = shlex.split(command)
    else:
        command = [str(part) for part in command]

    try:
        finished = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {
            "exit_code": None,
            "stdout": "",
            "stderr": "timed out after %s seconds" % timeout,
            "timed_out": True,
        }
    except OSError as error:
        return {
            "exit_code": None,
            "stdout": "",
            "stderr": "%s: %s" % (command[0], error),
            "timed_out": False,
        }

    return {
        "exit_code": finished.returncode,
        "stdout": finished.stdout.decode("utf-8", "replace"),
        "stderr": finished.stderr.decode("utf-8", "replace"),
        "timed_out": False,
    }


def _last_number(stdout: str):
    for line in reversed([line.strip() for line in stdout.splitlines() if line.strip()]):
        try:
            return float(line)
        except ValueError:
            continue
    return None


def read_number(stdout: str, read: dict = None):
    """Find the one number a Proof asked for, or nothing.

    With no instruction this scans backward for a line that is a number on its
    own, which is how every Proof written before this worked. Those Proofs are
    append-only, so the scan stays.

    `{"json": "a.b"}` reads a named field out of JSON output. `{"after": "total:"}`
    reads the number that follows a label, on that label's own line, because a
    real check prints `entries across three phrasings: 0` rather than a bare
    number.
    """
    if not read:
        return _last_number(stdout)

    if "json" in read:
        try:
            found = json.loads(stdout)
        except ValueError:
            return None
        for step in str(read["json"]).split("."):
            if not isinstance(found, dict) or step not in found:
                return None
            found = found[step]
        if isinstance(found, bool) or not isinstance(found, (int, float)):
            return None
        return float(found)

    label = str(read["after"])
    at = stdout.find(label)
    if at < 0:
        return None
    # That label's own line. Reaching onto the next line would pick up a number
    # the author never offered.
    rest = stdout[at + len(label):].split("\n", 1)[0]
    match = NUMBER.search(rest)
    return float(match.group()) if match else None


def _where(read: dict) -> str:
    if not read:
        return "as a line of its own"
    if "json" in read:
        return "in the JSON field %r" % read["json"]
    return "after %r" % read["after"]


def verdict_for(expect: dict, result: dict, read: dict = None):
    """Judge one result against one expectation.

    Every stated expectation has to hold. A command that could not run at all
    is an error rather than a failure, because a failure would read as evidence
    against the Claim.
    """
    unknown = sorted(set(expect) - set(EXPECTATIONS) - {"tolerance"})
    if unknown:
        # `check_proof` refuses these on the way in. Refusing them here too
        # means a Proof built by hand cannot pass on a check nobody performed.
        return "error", "the expect block holds %s, which nothing checks" % ", ".join(unknown)
    if result["timed_out"]:
        return "error", result["stderr"] or "the command timed out"
    if result["exit_code"] is None:
        return "error", result["stderr"] or "the command could not run"

    notes = []

    if "exit_code" in expect:
        if result["exit_code"] != expect["exit_code"]:
            return "fail", "expected exit code %s, got %s" % (
                expect["exit_code"], result["exit_code"],
            )
        notes.append("exit code %s" % result["exit_code"])

    if "stdout_contains" in expect:
        if expect["stdout_contains"] not in result["stdout"]:
            return "fail", "the output does not contain %r" % expect["stdout_contains"]
        notes.append("output contains %r" % expect["stdout_contains"])

    wanted = [key for key in ("value", "at_least", "at_most") if key in expect]
    if wanted:
        found = read_number(result["stdout"], read)
        if found is None:
            return "inconclusive", "the output holds no number %s" % _where(read)
        # NaN compares false against everything, so a distance test against it
        # was false and the Claim passed on a number that is not one.
        if not math.isfinite(found):
            return "inconclusive", "the output gave %s, which is not a finite number" % found

        if "value" in expect:
            if abs(found - expect["value"]) > expect["tolerance"]:
                return "fail", "expected %s within %s, got %s" % (
                    expect["value"], expect["tolerance"], found,
                )
            notes.append("%s is within %s of %s" % (found, expect["tolerance"], expect["value"]))
        if "at_least" in expect:
            if found < expect["at_least"]:
                return "fail", "expected at least %s, got %s" % (expect["at_least"], found)
            notes.append("%s is at least %s" % (found, expect["at_least"]))
        if "at_most" in expect:
            if found > expect["at_most"]:
                return "fail", "expected at most %s, got %s" % (expect["at_most"], found)
            notes.append("%s is at most %s" % (found, expect["at_most"]))

    return "pass", "; ".join(notes)
