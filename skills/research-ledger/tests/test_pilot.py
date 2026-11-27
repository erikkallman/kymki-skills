"""Exercise the local pilot protocol without a model provider."""

import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

from pilot_grade import fixtures, grade
from pilot_run import codex_telemetry
from pilot_summary import summarize
from pilot_app_server import Client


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
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stdout.log"
            path.write_text(events.getvalue())
            partial = codex_telemetry(path)
            self.assertEqual(partial["model"], "fixture")
            self.assertEqual(partial["observed_usage"]["input_tokens"], 35)
            self.assertIsNone(partial["input_tokens"])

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
            subprocess.run(
                [sys.executable, str(BENCH / "pilot_run.py"), "--fixture", "solver",
                 "--output", str(output), "--timeout", "8", "--",
                 sys.executable, str(Path(__file__).resolve()), "--fake-driver"],
                check=True,
                timeout=45,
            )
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


if __name__ == "__main__":
    if sys.argv[1:] == ["--fake-quota"] and Path.cwd().parent.name == "notes":
        print(json.dumps({"type": "thread.started"}))
        print(json.dumps({"type": "turn.failed", "error": {"message": "usage limit reached"}}))
        sys.exit(1)
    if sys.argv[1:] in (["--fake-driver"], ["--fake-quota"]):
        fake_driver()
    else:
        unittest.main()
