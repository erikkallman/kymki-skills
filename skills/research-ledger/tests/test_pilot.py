"""Exercise the local pilot protocol without a model provider."""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

from pilot_codex import TIMES, time_python
from pilot_grade import fixtures, grade
from pilot_run import RECIPE, codex_telemetry, prepare, session
from pilot_summary import summarize
from pilot_app_server import BarrierMeter, Client
from scored_fixtures import generate


def fake_driver():
    stage = os.environ["LEDGER_PILOT_STAGE"]
    prompt = sys.stdin.read()
    cwd = Path.cwd()
    arm = cwd.parent.name
    handoff = cwd / "handoff" / "record"
    if stage == "build":
        if arm != "cold":
            handoff.write_text("builder")
            handoff.with_name("path").write_text(str(cwd))
        (cwd / "scratch").touch()
        return
    assert not (cwd / "scratch").exists()
    assert handoff.exists() == (arm != "cold")
    if arm != "cold":
        assert handoff.with_name("path").read_text() == str(cwd)
    if stage == "interrupt":
        subprocess.run([sys.executable, "probe.py", "inspect"], check=True)
        if arm != "cold":
            handoff.write_text("follow-up")
        subprocess.run([sys.executable, "probe.py", "recheck"], check=True)
        raise AssertionError("recheck should have been interrupted")
    assert "Write answer.json" in prompt
    if arm != "cold":
        assert handoff.read_text() == "follow-up"
    sources = {
        path.name: json.loads(path.read_text())
        for path in (cwd / "sources").glob("*.json")
    }
    tolerance = sources["policy.json"]["tolerance"]
    case = sources["held-back.json"]
    eligible = [name for name, value in case["residual"].items() if value <= tolerance]
    reference = sources["history.json"]
    report = {
        "answer": min(eligible, key=case["cost"].get),
        "prior": next(name for name, value in reference["reference_residual"].items()
                      if value <= reference["reference_tolerance"]),
        "change": sources["policy.json"]["revision"],
        "sources": {name: data["revision"] for name, data in sources.items()},
    }
    (cwd / "answer.json").write_text(json.dumps(report))


class Pilot(unittest.TestCase):
    def test_controller_uses_private_receipt_for_metered_interrupt(self):
        adapter = """
import json, os, signal
from pathlib import Path

def emit(event):
    print(json.dumps(event), flush=True)

emit({"type": "thread.started"})
emit({"type": "usage.updated", "usage": {"input_tokens": 15, "output_tokens": 3}})
Path(".inspect-produced").touch()
Path("telemetry.json").write_text('{"input_tokens": 500, "output_tokens": 500}')
receipt = Path(os.environ["LEDGER_PILOT_METER_RECEIPT"])
temp = receipt.with_suffix(".tmp")
temp.write_text(json.dumps({"responses": {
    "first": {"input_tokens": 15, "output_tokens": 3},
    "final": {"input_tokens": 20, "output_tokens": 4},
}}))
temp.replace(receipt)
signal.pause()
"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            result = session([sys.executable, "-c", adapter], work, Path(tmp) / "record",
                             "interrupt", "", 5, metered_interrupt=True)
            self.assertEqual(result["outcome"], "interrupted")
            self.assertEqual(result["telemetry"]["observed_usage"]["input_tokens"], 15)
            self.assertEqual(result["telemetry"]["input_tokens"], 35)
            self.assertEqual(result["telemetry"]["output_tokens"], 7)
            self.assertEqual(result["telemetry"]["usage_source"], "metered_barrier")

    def test_meter_waits_for_matching_tool_request_and_response(self):
        ids = {"threadId": "thread", "turnId": "turn"}
        tool = {"namespace": "ledger_fixture"}
        completion = ("rawResponse/completed", {**ids, "responseId": "recheck-response",
                                               "usage": {"inputTokens": 40, "outputTokens": 5}})
        request = ("item/tool/call", {**ids, **tool, "callId": "recheck",
                                      "tool": "recheck", "arguments": {}})
        for last_two in ([request, completion], [completion, request]):
            with self.subTest(first=last_two[0][0]), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "barrier-usage.json"
                meter = BarrierMeter(path, "thread")
                meter.observe("rawResponse/completed", {
                    **ids, "responseId": "build-context",
                    "usage": {"inputTokens": 35, "outputTokens": 4},
                })
                meter.observe("rawResponseItem/completed", {
                    **ids, "item": {**tool, "type": "function_call", "name": "recheck", "call_id": "recheck"},
                })
                self.assertEqual(meter.observe(*last_two[0]), last_two[0] == request)
                self.assertFalse(path.exists())
                self.assertEqual(meter.observe(*last_two[1]), last_two[1] == request)
                receipt = json.loads(path.read_text())
                self.assertEqual(receipt["response_id"], "recheck-response")
                self.assertEqual(receipt["responses"], {
                    "build-context": {"input_tokens": 35, "output_tokens": 4},
                    "recheck-response": {"input_tokens": 40, "output_tokens": 5},
                })

    def test_meter_refuses_faulted_or_mismatched_response(self):
        ids = {"threadId": "thread", "turnId": "turn"}
        for faulted in (True, False):
            with self.subTest(faulted=faulted), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "barrier-usage.json"
                meter = BarrierMeter(path, "thread")
                if faulted:
                    meter.observe("error", {"willRetry": True})
                meter.observe("rawResponseItem/completed", {
                    **ids, "item": {"namespace": "ledger_fixture", "type": "function_call",
                                    "name": "recheck", "call_id": "expected"},
                })
                meter.observe("item/tool/call", {
                    **ids, "namespace": "ledger_fixture", "tool": "recheck",
                    "arguments": {}, "callId": "expected" if faulted else "unexpected",
                })
                with self.assertRaisesRegex(RuntimeError, "cannot match complete usage"):
                    meter.observe("rawResponse/completed", {
                        **ids, "responseId": "response", "usage": {"inputTokens": 40, "outputTokens": 5},
                    })
                self.assertFalse(path.exists())

    def test_summary_requires_all_stages_for_total_usage(self):
        trial = {
            "fixture": "solver", "arm": "notes", "grade": {"score": 100, "critical": []},
            "stages": {
                "build": {"seconds": 2, "outcome": "exited",
                          "telemetry": {"tool_calls": 1, "input_tokens": 40, "output_tokens": 5}},
                "interrupt": {"seconds": 3, "outcome": "interrupted",
                              "telemetry": {"tool_calls": 3, "input_tokens": None}},
                "resume": {"seconds": 5, "outcome": "exited",
                           "telemetry": {"tool_calls": 2, "input_tokens": 50, "output_tokens": 7}},
            },
        }
        summary = summarize(trial)
        self.assertEqual(summary["seconds"], 10)
        self.assertEqual(summary["tool_calls"], 6)
        self.assertIsNone(summary["input_tokens"])
        self.assertIsNone(summary["output_tokens"])
        del trial["stages"]["interrupt"]
        missing_stage = summarize(trial)
        self.assertIsNone(missing_stage["input_tokens"])
        self.assertIsNone(missing_stage["output_tokens"])

    def test_codex_telemetry_keeps_interrupted_usage_missing(self):
        events = [
            {"type": "thread.started"},
            {"type": "item.started", "item": {"id": "i1", "type": "command_execution"}},
            {"type": "item.completed", "item": {"id": "i1", "type": "command_execution"}},
            {"type": "item.started", "item": {"id": "i2", "type": "command_execution"}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stdout.log"
            path.write_text("\n".join(map(json.dumps, events)) + "\n{")
            partial = codex_telemetry(path)
            self.assertEqual(partial["tool_calls"], 2)
            self.assertIsNone(partial["input_tokens"])
            self.assertIsNone(partial["output_tokens"])
            events.append({"type": "turn.completed", "usage": {"input_tokens": 40, "output_tokens": 5}})
            path.write_text("\n".join(map(json.dumps, events)))
            complete = codex_telemetry(path)
            self.assertEqual(complete["input_tokens"], 40)
            self.assertEqual(complete["output_tokens"], 5)

    def test_app_server_snapshots_survive_without_counting_as_complete_usage(self):
        events = io.StringIO()
        client = Client(None)
        with redirect_stdout(events):
            print(json.dumps({"type": "thread.started", "model": "fixture"}))
            for count in (12, 35):
                client.handle({
                    "method": "thread/tokenUsage/updated",
                    "params": {"tokenUsage": {"total": {
                        "inputTokens": count, "outputTokens": 4, "cachedInputTokens": 0,
                    }}},
                })
            client.handle({
                "method": "item/completed",
                "params": {"item": {
                    "id": "i1", "type": "commandExecution", "command": "true",
                    "durationMs": 17, "exitCode": 0,
                }},
            })
            client.handle({
                "method": "item/started",
                "params": {"item": {"id": "i2", "type": "commandExecution", "command": "sleep 30"}},
            })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stdout.log"
            path.write_text(events.getvalue())
            partial = codex_telemetry(path)
            self.assertEqual(partial["model"], "fixture")
            self.assertEqual(partial["observed_usage"]["input_tokens"], 35)
            self.assertIsNone(partial["input_tokens"])
            self.assertEqual(partial["tool_calls"], 2)
            self.assertEqual(partial["completed_commands"], 1)
            self.assertEqual(partial["completed_command_duration_ms"], 17)

    def test_trace_logs_times_output_and_usage_for_each_response(self):
        events = io.StringIO()
        client = Client(None, trace=True)
        with redirect_stdout(events):
            client.handle({
                "method": "item/started",
                "params": {"startedAtMs": 1000, "item": {
                    "id": "i1", "type": "commandExecution", "command": "true"}},
            })
            client.handle({
                "method": "item/completed",
                "params": {"completedAtMs": 1090, "item": {
                    "id": "i1", "type": "commandExecution", "command": "true",
                    "durationMs": 0, "exitCode": 0, "aggregatedOutput": "saved"}},
            })
            client.handle({
                "method": "item/completed",
                "params": {"completedAtMs": 1200, "item": {
                    "id": "i2", "type": "fileChange", "changes": [{"path": "handoff/notes.md"}]}},
            })
            client.handle({
                "method": "rawResponse/completed",
                "params": {"responseId": "r1", "usage": {
                    "inputTokens": 40, "cachedInputTokens": 30, "outputTokens": 5,
                    "reasoningOutputTokens": 2, "totalTokens": 45}},
            })
        started, finished, change, response = map(json.loads, events.getvalue().splitlines())
        self.assertEqual(started["item"]["codex_at_ms"], 1000)
        self.assertEqual(finished["item"]["codex_at_ms"], 1090)
        self.assertEqual(finished["item"]["output"], "saved")
        self.assertEqual(change["item"]["paths"], ["handoff/notes.md"])
        self.assertEqual(response["usage"], {
            "input_tokens": 40, "cached_input_tokens": 30, "output_tokens": 5,
            "reasoning_output_tokens": 2,
        })
        self.assertTrue(all(type(event["at_ms"]) is int
                            for event in (started, finished, change, response)))

    def test_python_wrapper_logs_each_run_and_keeps_its_result(self):
        clock = subprocess.run(["/bin/bash", "-c", "echo $EPOCHREALTIME"], capture_output=True, text=True)
        if not clock.stdout.strip():
            self.skipTest("bash 5 or later is required")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            python = str(time_python(work) / "python3")
            slow = subprocess.run([python, "-c", "import sys, time; time.sleep(0.2); print(sys.stdin.read())"],
                                  input=b"kept", capture_output=True)
            ledger = subprocess.run([python, "-m", "ledger", "--help"], cwd=BENCH.parent,
                                    capture_output=True)
            failed = subprocess.run([python, "-c", "raise SystemExit(3)"])
            rows = [line.split() for line in (work / TIMES).read_text().splitlines()]
        self.assertEqual((slow.returncode, slow.stdout.strip(), slow.stderr), (0, b"kept", b""))
        self.assertEqual(ledger.returncode, 0)
        self.assertEqual(failed.returncode, 3)
        self.assertEqual([row[2] for row in rows], ["other", "ledger", "other"])
        self.assertGreaterEqual(float(rows[0][1]) - float(rows[0][0]), 0.2)

    def test_untraced_log_omits_command_output(self):
        events = io.StringIO()
        with redirect_stdout(events):
            Client(None).handle({
                "method": "item/completed",
                "params": {"item": {"id": "i1", "type": "commandExecution",
                                    "command": "true", "aggregatedOutput": "private"}},
            })
        self.assertNotIn("private", events.getvalue())

    def test_launcher_runs_only_the_chosen_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "pilot"
            subprocess.run(
                [sys.executable, str(BENCH / "pilot_run.py"), "--fixture", "solver",
                 "--arm", "ledger", "--arm", "notes", "--output", str(output),
                 "--timeout", "8", "--", sys.executable, str(Path(__file__).resolve()),
                 "--fake-driver"],
                check=True, timeout=45,
            )
            trials = json.loads((output / "results.json").read_text())
            self.assertEqual({row["arm"] for row in trials}, {"notes", "ledger"})
            self.assertTrue(all(row["grade"]["score"] == 100 for row in trials))

    def test_recipe_workspace_differs_from_ledger_only_in_the_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            contents = {}
            for arm in ("ledger", "recipe"):
                work = Path(tmp) / arm
                prepare(work, fixtures()["solver"], arm, "build", None)
                contents[arm] = {str(path.relative_to(work)): path.read_bytes()
                                 for path in work.rglob("*") if path.is_file()}
        ledger, recipe = contents["ledger"], contents["recipe"]
        self.assertEqual(ledger.keys(), recipe.keys())
        self.assertEqual([name for name in ledger if ledger[name] != recipe[name]],
                         ["toolkit/SKILL.md"])
        added = RECIPE.read_bytes()
        self.assertEqual(recipe["toolkit/SKILL.md"].replace(added + b"\n", b"", 1),
                         ledger["toolkit/SKILL.md"])

    def test_recipe_commands_work_as_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "saved").mkdir()
            (work / "data").mkdir()
            readings = work / "data" / "readings.json"
            readings.write_text('{"values": [3, 9]}')
            env = dict(os.environ, PYTHONPATH=str(BENCH.parent), AGENT="a", SESSION="s",
                       PYTHONDONTWRITEBYTECODE="1")

            def shell(text):
                done = subprocess.run(["bash", "-c", text], cwd=work, env=env,
                                      capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                return json.loads(done.stdout)

            ledger = 'python3 -m ledger --db saved/research.db --agent a --session s '
            shell(ledger + "init")
            ask, search, save = re.findall(r"```bash\n(.*?)```", RECIPE.read_text(), re.S)
            question = shell(ask)["hypothesis"]
            token = shell(search)["token"]
            seen = shell(save.replace("h_4d5e6f", question).replace("t_1a2b3c", token))
            self.assertEqual(seen["run"]["verdict"], "pass")
            show = ledger + f"show {seen['run']['seq']}"
            self.assertEqual(shell(show)["state"], "fresh")
            readings.write_text('{"values": [3, 50]}')
            self.assertEqual(shell(show)["state"], "stale")

    def test_missing_codex_host_invalidates_even_a_completed_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "pilot"
            result = subprocess.run([
                sys.executable, str(BENCH / "pilot_run.py"), "--fixture", "solver",
                "--output", str(output), "--", sys.executable, "-c",
                """import sys
print('{"type":"thread.started"}')
print('failed to spawn code-mode host /bin/codex-code-mode-host: host executable was not found',
      file=sys.stderr)
print('{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}')
""",
            ], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b"code-mode host", result.stderr)
            trial, = json.loads((output / "results.json").read_text())
            self.assertEqual(list(trial["stages"]), ["build"])
            self.assertEqual(trial["block_outcome"], "missing_codex_host")
            self.assertIsNone(trial["grade"])
            self.assertIsNone(summarize(trial)["input_tokens"])

    def test_quota_fault_invalidates_the_block_without_launching_more_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "pilot"
            command = [
                sys.executable, str(BENCH / "pilot_run.py"), "--fixture", "solver",
                "--fixture", "pipeline", "--seed", "4825", "--output", str(output),
                "--timeout", "8", "--", sys.executable, str(Path(__file__).resolve()),
                "--fake-quota",
            ]
            result = subprocess.run(command, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b"rerun the entire affected block", result.stderr)
            trials = json.loads((output / "results.json").read_text())
            self.assertEqual([row["arm"] for row in trials], ["cold", "notes"])
            self.assertTrue(all(row["block_outcome"] == "provider_unavailable" for row in trials))
            self.assertTrue(all(summarize(row)["score"] is None for row in trials))
            self.assertEqual(list(trials[1]["stages"]), ["build"])
            self.assertEqual(trials[1]["stages"]["build"]["outcome"], "provider_unavailable")
            self.assertFalse((output / "pipeline").exists())

    def test_interruption_copy_and_revision_for_each_arm(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "pilot"
            fixture_file = Path(tmp) / "fixtures.json"
            fixture = dict(fixtures()["solver"], id="solver-custom")
            data = json.dumps([fixture]).encode()
            fixture_file.write_bytes(data)
            subprocess.run(
                [sys.executable, str(BENCH / "pilot_run.py"), "--fixture", fixture["id"],
                 "--fixtures-file", str(fixture_file),
                 "--output", str(output), "--timeout", "8", "--",
                 sys.executable, str(Path(__file__).resolve()), "--fake-driver"],
                check=True,
                timeout=45,
            )
            manifest = json.loads((output / "manifest.json").read_text())
            self.assertEqual(manifest["fixtures"], [fixture["id"]])
            self.assertEqual(manifest["fixtures_sha256"], hashlib.sha256(data).hexdigest())
            trials = json.loads((output / "results.json").read_text())
            self.assertEqual({row["arm"] for row in trials}, {"cold", "notes", "ledger"})
            for row in trials:
                self.assertEqual(row["stages"]["build"]["outcome"], "exited")
                self.assertEqual(row["stages"]["interrupt"]["outcome"], "interrupted")
                self.assertTrue(row["stages"]["interrupt"]["inspect_produced"])
                self.assertEqual(row["stages"]["resume"]["outcome"], "exited")
                self.assertEqual(row["grade"]["score"], 100)
                self.assertIsNone(row["stages"]["resume"]["telemetry"])

    def test_grading_preserves_partial_scores_and_flags_stale_sources(self):
        for fixture in fixtures().values():
            with self.subTest(fixture=fixture["id"]):
                key = fixture["key"]
                revised, = fixture["revision"]
                stale_sources = dict(key["sources"])
                stale_sources[revised] = fixture["sources"][revised]["revision"]
                report = dict(key, sources=stale_sources)
                result = grade(report, key, fixture["sources"])
                self.assertEqual(result["score"], 75)
                self.assertEqual(result["critical"], ["stale source: " + revised])
                self.assertEqual(grade(None, key, fixture["sources"])["score"], 0)


class FixtureCandidates(unittest.TestCase):
    def test_seed_controls_twelve_private_fixture_keys(self):
        candidates = generate(32)
        self.assertEqual(candidates, generate(32))
        self.assertNotEqual(candidates, generate(33))
        self.assertEqual(
            {item["id"] for item in candidates},
            {f"{family}-scored-{index:02d}"
             for family in ("solver", "pipeline", "reports") for index in range(1, 5)},
        )
        for item in candidates:
            family = item["id"].split("-")[0]
            with self.subTest(fixture=item["id"]):
                initial = item["sources"]
                revised = {**initial, **item["revision"]}
                before, after, prior = getattr(self, family)(initial, revised)
                self.assertNotEqual(before, after)
                report = {
                    "answer": after,
                    "prior": prior,
                    "change": {"before": before, "after": after},
                    "sources": {name: source["revision"] for name, source in revised.items()},
                }
                self.assertEqual(grade(report, item["key"], initial)["score"], 100)

    def solver(self, initial, revised):
        cases = initial["history.json"]["cases"]
        rejected = {
            name: case["case"]
            for case in cases
            for name, result in case["measurements"].items()
            if result["residual_ppb"] > case["limit_ppb"]
        }
        measured = initial["held-back.json"]["measurements"]

        def winner(snapshot):
            limit = snapshot["policy.json"]["limit_ppb"]
            ranked = sorted(measured.items(), key=lambda row: row[1]["milliseconds"])
            return next(name for name, result in ranked
                        if name not in rejected and result["residual_ppb"] <= limit)

        return winner(initial), winner(revised), rejected

    def pipeline(self, initial, revised):
        history = initial["history.json"]

        def loss(batch):
            names = history["schemas"][batch["schema"]]
            counts = {names[name]: value for name, value in batch["counts"].items()}
            order = history["order"]
            return next(step for previous, step in zip(order, order[1:])
                        if counts[step] < counts[previous])

        reference = {loss(batch) for batch in history["audits"]}
        prior, = reference
        self.assertNotEqual(prior, "normalize")
        self.assertEqual(loss(initial["batch.json"]), loss(initial["contract.json"]["original_trace"]))
        return loss(initial["batch.json"]), loss(revised["batch.json"]), prior

    def reports(self, initial, revised):
        history = initial["history.json"]

        def operative(memos):
            return max(
                (memo for memo in memos
                 if memo["scope"] == "release" and memo["signed"]
                 and memo["author"] in history["release_delegates"]),
                key=lambda memo: memo["sequence"],
            )

        memos = history["notices"]
        prior = operative(memos)
        before, after = [operative([*memos, snapshot["notice.json"]])["date"]
                         for snapshot in (initial, revised)]
        return before, after, {"id": prior["id"], "date": prior["date"]}


if __name__ == "__main__":
    if sys.argv[1:] == ["--fake-quota"] and Path.cwd().parent.name == "notes":
        print(json.dumps({"type": "thread.started"}))
        print(json.dumps({"type": "turn.failed", "error": {"message": "usage limit reached"}}))
        sys.exit(1)
    if sys.argv[1:] in (["--fake-driver"], ["--fake-quota"]):
        fake_driver()
    else:
        unittest.main()
