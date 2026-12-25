"""Adapt fresh Claude Code sessions to the research handoff pilot."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from archive_tasks import SESSIONS
from long_tasks import SESSIONS as LONG_SESSIONS
from pilot_app_server import emit


TOOLS = {"Bash", "Read", "Edit", "Write"}
KEPT_VARIABLES = ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR")
EXIT_CODE = re.compile(r"Exit code (\d+)")


def clean_environment(source):
    """Keep what a sign-in needs, so nothing leaks in from the session that starts this one."""
    kept = {name: source[name] for name in KEPT_VARIABLES if name in source}
    return {**kept, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "SHELL": "/bin/bash"}


def session_settings(work, stage, home):
    return {
        "sandbox": {
            "enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "filesystem": {"denyRead": [str(home)], "allowRead": [str(work)]},
            "network": {"allowedDomains": []},
        },
        # --restricted still keeps the file tools in the workspace.
        "permissions": {"allow": sorted(TOOLS)},
        "env": {"AGENT": "pilot", "SESSION": stage, "LEDGER_PILOT_STAGE": stage},
    }


def claude_command(claude, model, effort, settings):
    return [
        claude, "--print", "--safe-mode", "--restricted", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence",
        "--tools", ",".join(sorted(TOOLS)),
        "--permission-mode", "dontAsk", "--permission-prompts", "none",
        "--model", model, "--effort", effort, "--settings", json.dumps(settings),
        "--output-format", "stream-json", "--verbose", "--include-partial-messages",
    ]


def total_usage(usage):
    """Count cached input as input, as the Codex log does."""
    cached = usage.get("cache_read_input_tokens") or 0
    return {
        "input_tokens": usage["input_tokens"] + (usage.get("cache_creation_input_tokens") or 0) + cached,
        "cached_input_tokens": cached,
        "output_tokens": usage["output_tokens"],
        "reasoning_output_tokens": (usage.get("output_tokens_details") or {}).get("thinking_tokens"),
    }


def result_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or ())


class Translator:
    """Turn the event stream of one Claude session into the pilot's log format."""

    def __init__(self, work, model, effort):
        self.work = work
        self.model = model
        self.effort = effort
        self.items = {}
        self.waiting = None
        self.limited = False
        self.completed = None

    def handle(self, event):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            self.open(event)
        elif kind == "stream_event":
            self.stream(event["event"])
        elif kind == "assistant":
            for block in event["message"]["content"]:
                if block["type"] == "tool_use":
                    self.start(block)
        elif kind == "user" and isinstance(event["message"]["content"], list):
            for block in event["message"]["content"]:
                if block.get("type") == "tool_result":
                    self.finish(block)
        elif kind == "rate_limit_event":
            self.allowance(event["rate_limit_info"])
        elif kind == "result":
            self.close(event)

    def open(self, event):
        """Refuse a session that carries anything but the pilot's own setup."""
        extra = {name: event[name] for name in ("mcp_servers", "skills", "slash_commands") if event[name]}
        plugins = [item["name"] for item in event["plugins"] if not item["source"].endswith("@builtin")]
        if extra or plugins or set(event["tools"]) != TOOLS:
            raise RuntimeError(f"Claude session has extra setup: {extra or plugins or event['tools']}")
        if not event["sandbox_enabled"]:
            raise RuntimeError("Claude session has no sandbox")
        self.require_model(event["model"])
        emit("thread.started", provider="claude", model=self.model, model_provider="anthropic",
             reasoning_effort=self.effort, user_agent=f"claude-code/{event['claude_code_version']}")

    def require_model(self, model):
        if model != self.model:
            raise RuntimeError(f"asked for {self.model} and got {model}")

    def stream(self, event):
        if event["type"] == "message_start":
            self.require_model(event["message"]["model"])
            emit("response.started")
            self.waiting = []
        elif event["type"] == "message_delta":
            emit("response.completed", usage=total_usage(event["usage"]))
            for kind, item in self.waiting or ():
                emit(kind, item=item)
            self.waiting = None

    def send(self, kind, item):
        # Claude can start a tool before it reports the usage of the response.
        # The summary reads the response first, so hold the tool events back.
        if self.waiting is None:
            emit(kind, item=item)
        else:
            self.waiting.append((kind, item))

    def inside(self, path):
        path = Path(path)
        return str(path.relative_to(self.work)) if path.is_relative_to(self.work) else str(path)

    def start(self, block):
        name, given = block["name"], block["input"]
        item = {"id": block["id"]}
        if name == "Bash":
            item.update(type="command_execution", command=given.get("command", ""))
        elif name == "Read":
            item.update(type="command_execution", command="cat " + self.inside(given.get("file_path", "")))
        elif name in TOOLS:
            item.update(type="file_change", paths=[self.inside(given.get("file_path", ""))])
        else:
            raise RuntimeError(f"unexpected Claude tool: {name}")
        self.items[block["id"]] = (item, time.monotonic())
        self.send("item.started", item)

    def finish(self, block):
        item, began = self.items.pop(block["tool_use_id"])
        text = result_text(block.get("content"))
        code = 0
        if block.get("is_error"):
            found = EXIT_CODE.match(text)
            code = int(found.group(1)) if found else 1
        self.send("item.completed", {
            **item, "output": text, "exit_code": code,
            "duration_ms": round((time.monotonic() - began) * 1000)})

    def allowance(self, info):
        self.limited |= info.get("status") == "rejected"
        windows = info.get("unifiedWindows") or {}
        emit("allowance", **{name: (windows.get(name) or {}).get("utilization")
                             for name in ("five_hour", "seven_day")})

    def close(self, event):
        self.completed = not event["is_error"]
        if self.completed:
            emit("turn.completed", usage=total_usage(event["usage"]))
            return
        limited = self.limited or event.get("api_error_status") == 429
        emit("turn.failed", error={
            "message": ("usage limit: " if limited else "") + str(event.get("result"))})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude", default="claude")
    parser.add_argument("--model", required=True, help="full model name, so that a fallback is noticed")
    parser.add_argument("--effort", default="medium", help="the default of Claude Code for these models")
    args = parser.parse_args()
    work = Path.cwd().resolve()
    stage = os.environ.get("LEDGER_PILOT_STAGE")
    pilot = stage in ("build", "interrupt", "resume") and (work / "probe.py").is_file()
    if not pilot and not (stage in (*SESSIONS, *LONG_SESSIONS) and (work / "handoff").is_dir()):
        parser.error("run this adapter from a prepared pilot workspace")
    if os.environ.get("LEDGER_PILOT_METER_RECEIPT"):
        parser.error("Claude reports usage before a tool runs; leave out --metered-interrupt")
    claude = shutil.which(args.claude)
    if claude is None:
        parser.error(f"Claude executable not found: {args.claude}")
    command = claude_command(claude, args.model, args.effort,
                             session_settings(work, stage, Path.home().resolve()))
    translator = Translator(work, args.model, args.effort)
    with subprocess.Popen(command, cwd=work, env=clean_environment(os.environ),
                          stdin=sys.stdin, stdout=subprocess.PIPE, text=True) as process:
        try:
            for line in process.stdout:
                translator.handle(json.loads(line))
        except (KeyError, RuntimeError, ValueError) as error:
            sys.exit(f"pilot Claude session failed: {error!r}")
        finally:
            if translator.completed is None:
                process.kill()
    return 0 if translator.completed else 1


if __name__ == "__main__":
    sys.exit(main())
