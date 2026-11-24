"""Exercise the local pilot protocol without a model provider."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

from pilot_grade import fixtures, grade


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
    if sys.argv[1:] == ["--fake-driver"]:
        fake_driver()
    else:
        unittest.main()
