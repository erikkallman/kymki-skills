"""Check the Claude driver with a stand-in for the claude command."""

import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout


TESTS = Path(__file__).resolve().parent
BENCH = TESTS.parent / "bench"
sys.path[:0] = [str(BENCH), str(TESTS)]

from pilot_claude import TOOLS, Translator, claude_command, clean_environment, session_settings
from pilot_run import codex_telemetry
from trace_summary import read_run, summarize_session


INIT = {
    "type": "system", "subtype": "init", "model": "claude-test", "claude_code_version": "2.1.339",
    "tools": sorted(TOOLS), "mcp_servers": [], "skills": [], "slash_commands": [],
    "plugins": [{"name": "x", "source": "x@builtin"}], "sandbox_enabled": True,
}


def started(model="claude-test"):
    return {"type": "stream_event", "event": {"type": "message_start", "message": {"model": model}}}


def usage(fresh, written, cached, output, thinking=0):
    return {"input_tokens": fresh, "cache_creation_input_tokens": written,
            "cache_read_input_tokens": cached, "output_tokens": output,
            "output_tokens_details": {"thinking_tokens": thinking}}


def finished(*counts):
    return {"type": "stream_event", "event": {"type": "message_delta", "usage": usage(*counts)}}


def call(identifier, name, **given):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": identifier, "name": name, "input": given}]}}


def answer(identifier, text, error=False):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": identifier, "content": text, "is_error": error}]}}


def result(*counts, error=False, text="done", status=None):
    return {"type": "result", "is_error": error, "result": text, "api_error_status": status,
            "usage": usage(*counts)}


def translate(*events, work="/work"):
    out = io.StringIO()
    with redirect_stdout(out):
        translator = Translator(Path(work), "claude-test", "high")
        for event in events:
            translator.handle(event)
    return [json.loads(line) for line in out.getvalue().splitlines()], translator


class Translation(unittest.TestCase):
    def test_session_becomes_the_events_the_summary_reads(self):
        rows, translator = translate(
            INIT, started(), call("t1", "Bash", command="ls"), finished(2, 100, 50, 9, 4),
            answer("t1", "a.json"), started(), finished(3, 10, 150, 5), result(5, 110, 200, 14))
        self.assertEqual([row["type"] for row in rows], [
            "thread.started", "response.started", "response.completed", "item.started",
            "item.completed", "response.started", "response.completed", "turn.completed"])
        self.assertEqual(rows[2]["usage"], {
            "input_tokens": 152, "cached_input_tokens": 50, "output_tokens": 9,
            "reasoning_output_tokens": 4})
        self.assertEqual(rows[-1]["usage"]["input_tokens"], 315)
        self.assertTrue(translator.completed)

    def test_early_result_waits_for_the_usage_of_its_response(self):
        rows, _ = translate(INIT, started(), call("t1", "Bash", command="ls"),
                            answer("t1", "x"), finished(1, 1, 1, 1))
        self.assertEqual([row["type"] for row in rows[2:]],
                         ["response.completed", "item.started", "item.completed"])

    def test_tools_map_to_the_steps_the_summary_labels(self):
        cases = (
            ("Bash", {"command": "python3 x.py"}, {"type": "command_execution", "command": "python3 x.py"}),
            ("Read", {"file_path": "/work/toolkit/SKILL.md"},
             {"type": "command_execution", "command": "cat toolkit/SKILL.md"}),
            ("Write", {"file_path": "/work/handoff/notes.md", "content": "x"},
             {"type": "file_change", "paths": ["handoff/notes.md"]}),
            ("Edit", {"file_path": "/work/answer.json"},
             {"type": "file_change", "paths": ["answer.json"]}),
        )
        for name, given, expected in cases:
            with self.subTest(tool=name):
                rows, _ = translate(INIT, started(), call("t1", name, **given), finished(1, 1, 1, 1),
                                    answer("t1", "ok"))
                item = rows[-1]["item"]
                self.assertEqual({key: item[key] for key in expected}, expected)
                self.assertEqual((item["exit_code"], item["output"]), (0, "ok"))

    def test_failed_command_keeps_its_exit_code(self):
        for text, code in (("Exit code 3\nno", 3), ("refused", 1)):
            rows, _ = translate(INIT, started(), call("t1", "Bash", command="x"), finished(1, 1, 1, 1),
                                answer("t1", [{"type": "text", "text": text}], error=True))
            self.assertEqual(rows[-1]["item"]["exit_code"], code)
            self.assertEqual(rows[-1]["item"]["output"], text)

    def test_session_with_the_users_own_setup_is_refused(self):
        for change in ({"skills": ["plain"]}, {"mcp_servers": [{"name": "x"}]},
                       {"tools": ["Bash", "WebFetch"]}, {"sandbox_enabled": False},
                       {"plugins": [{"name": "mine", "source": "mine@market"}]},
                       {"slash_commands": ["x"]}, {"model": "claude-other"}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                translate({**INIT, **change})

    def test_a_response_from_another_model_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "claude-other"):
            translate(INIT, started("claude-other"))

    def test_usage_limit_is_reported_as_a_provider_fault(self):
        for events in ([result(0, 0, 0, 0, error=True, text="stopped", status=429)],
                       [{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
                        result(0, 0, 0, 0, error=True, text="stopped")]):
            rows, _ = translate(INIT, *events)
            with tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp) / "stdout.log"
                log.write_text("\n".join(map(json.dumps, rows)))
                seen = codex_telemetry(log)
            self.assertEqual(seen["provider_error"], "rate_or_usage_limit")
            self.assertEqual(seen["provider"], "claude")

    def test_allowance_is_logged(self):
        rows, _ = translate(INIT, {"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "unifiedWindows": {
                "five_hour": {"utilization": 0.38}, "seven_day": {"utilization": 0.64}}}})
        self.assertEqual((rows[-1]["five_hour"], rows[-1]["seven_day"]), (0.38, 0.64))

    def test_summary_counts_a_response_whose_usage_never_came(self):
        rows, _ = translate(INIT, started(), finished(1, 1, 1, 1), started())
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "stdout.log"
            log.write_text("\n".join(map(json.dumps, rows)))
            self.assertEqual(summarize_session(log, 1.0)["unmetered_responses"], 1)


class Limits(unittest.TestCase):
    def test_settings_keep_commands_in_the_workspace(self):
        given = session_settings(Path("/home/me/run/workspace"), "build", Path("/home/me"))
        box = given["sandbox"]
        self.assertTrue(box["enabled"] and box["failIfUnavailable"])
        self.assertFalse(box["allowUnsandboxedCommands"])
        self.assertEqual(box["filesystem"], {
            "denyRead": ["/home/me"], "allowRead": ["/home/me/run/workspace"]})
        self.assertEqual(box["network"], {"allowedDomains": []})
        self.assertEqual(given["env"]["LEDGER_PILOT_STAGE"], "build")

    def test_command_leaves_out_the_users_own_setup(self):
        command = claude_command("claude", "claude-test", "high", {})
        for flag in ("--safe-mode", "--restricted", "--strict-mcp-config", "--disable-slash-commands",
                     "--no-session-persistence"):
            self.assertIn(flag, command)

    def test_environment_drops_this_session(self):
        kept = clean_environment({"HOME": "/h", "USER": "u", "CLAUDE_CODE_SESSION_ID": "x",
                                  "ANTHROPIC_BASE_URL": "x", "PYTHONPATH": "x", "PATH": "/secret"})
        self.assertEqual(set(kept), {"HOME", "USER", "PATH", "SHELL"})
        self.assertNotIn("secret", kept["PATH"])


class Trial(unittest.TestCase):
    def test_launcher_runs_and_interrupts_claude_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            stand_in = Path(tmp) / "claude"
            stand_in.write_text("#!/bin/sh\nexec %s %s --stand-in \"$@\"\n" % (
                shlex.quote(sys.executable), shlex.quote(str(Path(__file__).resolve()))))
            stand_in.chmod(0o755)
            output = Path(tmp) / "pilot"
            subprocess.run(
                [sys.executable, str(BENCH / "pilot_run.py"), "--fixture", "solver", "--arm", "ledger",
                 "--output", str(output), "--timeout", "10", "--", sys.executable,
                 str(BENCH / "pilot_claude.py"), "--claude", str(stand_in), "--model", "claude-test"],
                check=True, timeout=45)
            trial, = json.loads((output / "results.json").read_text())
            rows = read_run(output)
        self.assertEqual(trial["grade"]["score"], 100)
        self.assertEqual({name: stage["outcome"] for name, stage in trial["stages"].items()},
                         {"build": "exited", "interrupt": "interrupted", "resume": "exited"})
        self.assertEqual([row["tokens"]["input_tokens"] for row in rows], [30, 30, 30])
        self.assertEqual([row["unmetered_responses"] for row in rows], [0, 0, 0])


def stand_in():
    from test_pilot import fake_driver

    given = json.loads(sys.argv[sys.argv.index("--settings") + 1])
    os.environ.update(given["env"])

    events = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # Commands must not print into the event stream.

    def say(event):
        print(json.dumps(event), file=events, flush=True)

    say(INIT)
    say(started())
    say(call("t1", "Bash", command="python3 probe.py"))
    say(finished(10, 10, 10, 5))
    fake_driver()
    say(answer("t1", "ok"))
    say(result(10, 10, 10, 5))


if __name__ == "__main__":
    if "--stand-in" in sys.argv:
        stand_in()
    else:
        unittest.main()
