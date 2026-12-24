"""Check scoring and uncertainty for the 12-task comparison."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))

from paired_summary import compare, interval, TASKS
from pilot_run import DEFAULT_ARMS, STAGES


def trials():
    return [
        dict(fixture=task, arm=arm, grade=dict(score=100, critical=[]),
             stages={s: dict(seconds=1, outcome="interrupted" if s=="interrupt" else "exited",
                             telemetry=dict(input_tokens=7 if arm=="ledger" else 9, output_tokens=1))
                     for s in STAGES})
        for task in TASKS for arm in DEFAULT_ARMS
    ]


class PairedSummary(unittest.TestCase):
    def test_strata_and_pairing(self):
        self.assertEqual(interval([0]*4 + [1]*4 + [2]*4), [1, 1])
        rows = trials()
        result = compare(reversed(rows))["ledger_vs"]["notes"]
        self.assertTrue(result["cost_pass"])
        self.assertAlmostEqual(result["median_token_reduction"], .2)
        self.assertEqual(result["matches_or_wins"], 12)

    def test_missing_usage_keeps_time_and_scores(self):
        rows = trials()
        row = next(r for r in rows if r["arm"] == "ledger")
        row["stages"]["build"].update(outcome="timed_out", telemetry=None)
        row["grade"]["score"] = 75
        result = compare(rows)["ledger_vs"]["cold"]
        self.assertIsNone(result["cost_pass"])
        self.assertFalse(result["quality_pass"])
        self.assertEqual(result["median_time_ratio"], 1)

    def test_reject_incomplete_and_duplicate_blocks(self):
        rows = trials()
        for bad in (rows[:-1], rows + rows[:1]):
            with self.assertRaises(ValueError):
                compare(bad)
