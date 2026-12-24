"""Adapt fresh Codex CLI sessions to the research handoff pilot."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

import pilot_app_server


TIMES = ".python-times"


def time_python(work, python=sys.executable):
    """Put a `python3` first on the path that logs the time of each run.

    Codex sends both events of a short command after it ends, so the event
    stream cannot time it. Return the directory to add to PATH.
    """
    folder = work / ".bin"
    folder.mkdir()
    wrapper = folder / "python3"
    wrapper.write_text(
        "#!/bin/bash\n"
        "start=$EPOCHREALTIME\n"
        f'{shlex.quote(str(python))} "$@"\n'
        "code=$?\n"
        'case " $* " in *" -m ledger "*) kind=ledger ;; *) kind=other ;; esac\n'
        f'echo "$start $EPOCHREALTIME $kind" >> {shlex.quote(str(work / TIMES))}\n'
        "exit $code\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return folder


def overrides(work, stage, codex, timer=None):
    profile = "ledger_pilot"
    python = Path(sys.executable).resolve()
    files = {":minimal": "read", str(Path(sys.base_prefix).resolve()): "read",
             str(work): "write"}
    if sys.platform == "linux":
        # Bubblewrap re-executes Codex inside the sandbox.
        files[str(Path(codex).resolve())] = "read"
    settings = {
        "default_permissions": json.dumps(profile),
        "approval_policy": '"never"',
        f"permissions.{profile}.filesystem": "{" + ", ".join(
            f"{json.dumps(path)}={json.dumps(access)}" for path, access in files.items()
        ) + "}",
        f"permissions.{profile}.network.enabled": "false",
        "shell_environment_policy.inherit": '"none"',
        "shell_environment_policy.set.PATH": json.dumps(
            ":".join([*([str(timer)] if timer else []), str(python.parent), "/usr/bin", "/bin"])),
        "shell_environment_policy.set.LEDGER_PILOT_STAGE": json.dumps(stage),
        "shell_environment_policy.set.AGENT": '"pilot"',
        "shell_environment_policy.set.SESSION": json.dumps(stage),
        "features.apps": "false",
        "web_search": '"disabled"',
    }
    return [arg for key, value in settings.items() for arg in ("-c", f"{key}={value}")]


def verify_timer(codex, work, config, timer):
    """Require the wrapper to log a run from inside the sandbox."""
    subprocess.run(
        [codex, "sandbox", *config, "-P", "ledger_pilot", "-C", str(work),
         "--", str(timer / "python3"), "-c", "pass"],
        check=True, stdout=sys.stderr, timeout=15,
    )
    log = work / TIMES
    if not log.is_file():
        raise OSError("the python3 wrapper logged no time")
    log.unlink()


def verify_boundary(codex, work, config):
    """Require a readable own workspace and a denied neighboring file."""
    with tempfile.TemporaryDirectory(prefix="ledger-canary-", dir=work.parent) as outside:
        canary = Path(outside) / "controller-only"
        canary.write_text("outside", encoding="utf-8")
        probe = (
            "from pathlib import Path; import sys\n"
            "assert Path('probe.py').is_file(), 'workspace is unreadable'\n"
            "marker = Path('.sandbox-preflight')\n"
            "with marker.open('x') as handle: handle.write('check')\n"
            "marker.unlink()\n"
            "try: Path(sys.argv[1]).read_bytes()\n"
            "except (PermissionError, FileNotFoundError): pass\n"
            "else: raise SystemExit('sandbox can read a neighboring workspace')\n"
        )
        subprocess.run(
            [codex, "sandbox", *config, "-P", "ledger_pilot", "-C", str(work),
             "--", sys.executable, "-c", probe, str(canary)],
            check=True, stdout=sys.stderr, timeout=15,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--model")
    parser.add_argument("--app-server", action="store_true", help="stream incremental usage")
    parser.add_argument("--trace", action="store_true",
                        help="log command output and the usage of each model response")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    work = Path.cwd().resolve()
    stage = os.environ.get("LEDGER_PILOT_STAGE")
    meter_path = os.environ.get("LEDGER_PILOT_METER_RECEIPT")
    if stage not in ("build", "interrupt", "resume") or not (work / "probe.py").is_file():
        parser.error("run this adapter from a prepared pilot workspace")
    if meter_path and (not args.app_server or stage != "interrupt"):
        parser.error("metered interruption requires the app-server adapter")
    if args.trace and not args.app_server:
        parser.error("tracing requires the app-server adapter")
    codex = shutil.which(args.codex)
    if codex is None:
        parser.error(f"Codex executable not found: {args.codex}")
    timer = time_python(work) if args.trace else None
    config = overrides(work, stage, codex, timer)
    try:
        verify_boundary(args.codex, work, config)
        if timer:
            verify_timer(args.codex, work, config, timer)
    except (OSError, subprocess.SubprocessError) as error:
        sys.exit(f"pilot isolation preflight failed: {error}")
    if args.app_server:
        try:
            return pilot_app_server.run(
                args.codex, work, config, args.model,
                "" if args.check_only else sys.stdin.read(), check_only=args.check_only,
                meter_path=Path(meter_path) if meter_path else None, trace=args.trace,
            )
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            sys.exit(f"pilot app-server failed: {error}")
    if args.check_only:
        return
    command = [
        args.codex, "exec", *config, "--ignore-user-config", "--ignore-rules",
        "--ephemeral", "--skip-git-repo-check", "--json", "--color", "never",
        "--cd", str(work),
    ]
    if args.model:
        command.extend(["--model", args.model])
    command.append("-")
    os.execvp(command[0], command)


if __name__ == "__main__":
    sys.exit(main())
