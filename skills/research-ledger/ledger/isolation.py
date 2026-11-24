"""Rootless Bubblewrap execution over content-addressed inputs."""

import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from ledger.environment import hash_file
from ledger.runner import OUTPUT_LIMIT, command_argv, execute
from ledger.validate import Invalid


BWRAP = Path("/usr/bin/bwrap")
PRLIMIT = Path("/usr/bin/prlimit")
PATH = "/usr/bin:/bin"
INPUT_LIMIT = 128 << 20
SCRATCH_LIMIT = 16 << 20
MEMORY_LIMIT = 512 << 20
PROCESS_LIMIT = 64
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def plan(body, timeout):
    """Return the reviewed command and the host runtime bound into approval."""
    if not sys.platform.startswith("linux") or not (BWRAP.is_file() and PRLIMIT.is_file()):
        raise Invalid("isolated execution requires Linux with /usr/bin/bwrap and /usr/bin/prlimit")
    if body.get("watch") or body.get("tools"):
        raise Invalid("isolated proofs use artifact inputs and system tools without watch or tools")
    argv = command_argv(body["command"])
    executable = shutil.which(argv[0], path=PATH)
    if executable is not None:
        executable = str(Path(executable).resolve())
    if executable is None or not executable.startswith(("/usr/bin/", "/bin/")):
        raise Invalid("isolated proofs need an executable in /usr/bin or /bin")
    inputs = body.get("inputs", [])
    if not isinstance(inputs, list) or any(
        not isinstance(value, str) or not DIGEST.fullmatch(value) for value in inputs
    ):
        raise Invalid("isolated proof inputs must be a list of artifact digests")
    return {
        "mode": "bubblewrap",
        "profile_hash": hash_file(Path(__file__)),
        "command": [executable, *argv[1:]],
        "cwd": "/work",
        "timeout_seconds": timeout,
        "output_limit_bytes": OUTPUT_LIMIT,
        "input_limit_bytes": INPUT_LIMIT,
        "scratch_limit_bytes": SCRATCH_LIMIT,
        "memory_limit_bytes_per_process": MEMORY_LIMIT,
        "process_limit": PROCESS_LIMIT,
        "inputs": inputs,
        "runtime_files": {str(path): hash_file(path) for path in (BWRAP, PRLIMIT, Path(executable))},
    }


def run(plan, read_input):
    """Mount only checked inputs and the system runtime, with networking off."""
    remaining = INPUT_LIMIT
    with tempfile.TemporaryDirectory(prefix="ledger-inputs-") as directory, tempfile.TemporaryFile() as info:
        inputs = Path(directory)
        for digest in dict.fromkeys(plan["inputs"]):
            data = read_input(digest, remaining)
            if len(data) > remaining:
                raise Invalid("isolated proof inputs exceed the combined size limit")
            if hashlib.sha256(data).hexdigest() != digest.split(":", 1)[1]:
                raise Invalid("isolated input %s does not match its digest" % digest)
            (inputs / digest).write_bytes(data)
            remaining -= len(data)

        argv = [
            str(PRLIMIT), f"--as={MEMORY_LIMIT}:{MEMORY_LIMIT}",
            f"--fsize={SCRATCH_LIMIT}:{SCRATCH_LIMIT}",
            "--nofile=64:64", "--core=0:0", "--", str(BWRAP),
            "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent",
            "--cap-drop", "ALL", "--clearenv", "--info-fd", str(info.fileno()),
            "--setenv", "PATH", PATH, "--setenv", "HOME", "/work", "--setenv", "TMPDIR", "/tmp",
            "--ro-bind", "/usr/bin", "/usr/bin", "--ro-bind", "/bin", "/bin",
            "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/lib", "/lib",
            "--ro-bind-try", "/usr/lib64", "/usr/lib64", "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind", "/usr/share", "/usr/share",
            "--proc", "/proc", "--dev", "/dev", "--ro-bind", directory, "/inputs",
            "--size", str(SCRATCH_LIMIT), "--tmpfs", "/tmp",
            "--size", str(SCRATCH_LIMIT), "--tmpfs", "/work",
            "--remount-ro", "/", "--chdir", "/work", "--",
            str(PRLIMIT), f"--nproc={PROCESS_LIMIT}:{PROCESS_LIMIT}", "--", *plan["command"],
        ]
        result = execute(argv, timeout=plan["timeout_seconds"], pass_fds=(info.fileno(),),
                         env={"PATH": PATH, "LANG": "C"})
        info.seek(0)
        try:
            ready = isinstance(json.load(info)["child-pid"], int)
        except (ValueError, KeyError, TypeError):
            ready = False
        if not result["error"] and (not ready or result["stderr"].startswith(("bwrap:", "prlimit:"))):
            result["error"] = "the isolated runtime could not launch the command"
        return result
