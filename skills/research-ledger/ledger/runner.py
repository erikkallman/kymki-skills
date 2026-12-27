"""Running an execution Proof and reading a verdict off the result.

The store runs the command and decides the verdict. An Agent never states it.
See docs/adr/0007.
"""

from __future__ import annotations

import json
import math
import os
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import time

from ledger.validate import EXPECTATIONS, Invalid

#: A number as a command prints one, including scientific notation.
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

DEFAULT_TIMEOUT = 600
OUTPUT_LIMIT = 1 << 20


def command_argv(command):
    try:
        argv = shlex.split(command) if isinstance(command, str) else [str(part) for part in command]
    except ValueError as error:
        raise Invalid("invalid command: %s" % error) from error
    if not argv or not argv[0]:
        raise Invalid("a command needs an executable")
    return argv


#: Signs a shell acts on. `execute` starts one program and no shell, so it would
#: hand these to the program as plain words.
SHELL_SIGNS = ("&&", "||", "|", ";", "&", ">", ">>", "<", "2>")


def cannot_start(command: str, cwd):
    """Say why this command line can never run here, or return None."""
    try:
        argv = command_argv(command)
    except Invalid as error:
        return str(error)
    for word in argv:
        quoted = any(mark + word + mark in command for mark in "'\"") or "\\" + word in command
        if (word in SHELL_SIGNS or word.endswith(";")) and not quoted:
            return "%r needs a shell, and the store starts one program without one" % word
    program = argv[0]
    if "/" in program:
        path = os.path.join(str(cwd), program)
        found = os.path.isfile(path) and os.access(path, os.X_OK)
    else:
        found = shutil.which(program) is not None
    return None if found else "there is no program %r here" % program


def _capture(process, deadline, limit, output):
    remaining = limit
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, "stdout")
        selector.register(process.stderr, selectors.EVENT_READ, "stderr")
        while selector.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                return "timeout"
            for key, _ in selector.select(left):
                chunk = os.read(key.fd, min(65536, remaining + 1))
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                output[key.data].extend(chunk[:remaining])
                if len(chunk) > remaining:
                    return "output_limit"
                remaining -= len(chunk)
    try:
        process.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        return "timeout"
    return None


def execute(command, cwd=None, timeout: int = DEFAULT_TIMEOUT, limit: int = OUTPUT_LIMIT,
            *, pass_fds=(), env=None) -> dict:
    """Run a local process group with bounded wall time and captured output."""
    command = command_argv(command)
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            pass_fds=pass_fds,
            env=env,
        )
    except (OSError, ValueError) as error:
        return {
            "exit_code": None,
            "stdout": "",
            "stderr": "%s: %s" % (command[0], error),
            "timed_out": False,
            "error": "could not launch command",
            "wall_seconds": time.monotonic() - started,
            "stdout_bytes": 0, "stderr_bytes": 0,
        }
    output = {"stdout": bytearray(), "stderr": bytearray()}
    with process:
        try:
            stopped = _capture(process, started + timeout, limit, output)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    errors = {"timeout": "timed out after %s seconds" % timeout,
              "output_limit": "exceeded the %s byte combined output limit" % limit}
    return {
        "exit_code": process.returncode,
        "stdout": output["stdout"].decode("utf-8", "replace"),
        "stderr": output["stderr"].decode("utf-8", "replace"),
        "timed_out": stopped == "timeout",
        "error": errors.get(stopped),
        "wall_seconds": time.monotonic() - started,
        "stdout_bytes": len(output["stdout"]),
        "stderr_bytes": len(output["stderr"]),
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
    if result.get("error"):
        return "error", result["error"]
    if result["timed_out"]:
        return "error", result["stderr"] or "the command timed out"
    if result["exit_code"] is not None and result["exit_code"] < 0:
        return "error", "the command stopped on signal %s" % -result["exit_code"]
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
