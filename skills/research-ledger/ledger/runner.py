"""Running an execution Proof and reading a verdict off the result.

The store runs the command and decides the verdict. An Agent never states it.
See docs/adr/0007.
"""

from __future__ import annotations

import math
import shlex
import subprocess

from ledger.validate import EXPECTATIONS

DEFAULT_TIMEOUT = 600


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


def verdict_for(expect: dict, result: dict):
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

    if "value" in expect:
        found = _last_number(result["stdout"])
        if found is None:
            return "inconclusive", "the output holds no number to compare"
        # NaN compares false against everything, so a distance test against it
        # was false and the Claim passed on a number that is not one.
        if not math.isfinite(found):
            return "inconclusive", "the output gave %s, which is not a finite number" % found
        distance = abs(found - expect["value"])
        if distance > expect["tolerance"]:
            return "fail", "expected %s within %s, got %s" % (
                expect["value"], expect["tolerance"], found,
            )
        notes.append("%s is within %s of %s" % (found, expect["tolerance"], expect["value"]))

    return "pass", "; ".join(notes)
