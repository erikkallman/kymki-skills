"""Triage: what to check next, and what nobody has judged.

A store full of open questions is not a plan. These tests are about the
ordering: that it puts the cheap decisive check first, that it refuses a rank
with no reason behind it, that it does not quietly rank a question nobody has
judged, and that changing your mind is recorded rather than overwritten.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Conflict, Ledger  # noqa: E402
from ledger.validate import Invalid  # noqa: E402


class TriageCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"
        self.led = Ledger.create(self.path)

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def hypothesis(self, statement, falsifier="a counterexample is found"):
        return self.led.add_hypothesis(
            statement=statement, falsifier=falsifier, agent="agent-1", session="s1"
        )

    def judge(self, hid, cost, consequence, reason="because"):
        return self.led.triage(hid, cost, consequence, reason, "agent-1", "s1")

    # -- ordering ----------------------------------------------------------

    def test_cheap_and_decisive_comes_first(self):
        cheap_minor = self.hypothesis("a cheap question that settles little")
        expensive_decisive = self.hypothesis("a costly question that settles the line")
        cheap_decisive = self.hypothesis("a cheap question that settles the line")

        self.judge(cheap_minor, "cheap", "minor")
        self.judge(expensive_decisive, "expensive", "decisive")
        self.judge(cheap_decisive, "cheap", "decisive")

        order = [row["hypothesis"] for row in self.led.queue()["next"]]
        self.assertEqual(order[0], cheap_decisive)

    def test_decisive_outranks_cheap(self):
        # An expensive decisive check still beats a cheap minor one. Refining a
        # line before knowing it is alive is the more expensive mistake.
        cheap_minor = self.hypothesis("cheap, settles little")
        expensive_decisive = self.hypothesis("costly, settles the line")
        self.judge(cheap_minor, "cheap", "minor")
        self.judge(expensive_decisive, "expensive", "decisive")

        order = [row["hypothesis"] for row in self.led.queue()["next"]]
        self.assertEqual(order, [expensive_decisive, cheap_minor])

    def test_an_unjudged_question_is_listed_apart_not_ranked_last(self):
        judged = self.hypothesis("somebody judged this one")
        unjudged = self.hypothesis("nobody judged this one")
        self.judge(judged, "moderate", "narrowing")

        queue = self.led.queue()
        self.assertEqual([r["hypothesis"] for r in queue["next"]], [judged])
        self.assertEqual([r["hypothesis"] for r in queue["unjudged"]], [unjudged])

    def test_a_settled_question_leaves_the_queue(self):
        hid = self.hypothesis("this one gets answered")
        self.judge(hid, "cheap", "decisive")
        state = self.led.status(hid)
        self.led.declare_status(hid, "refuted", state["seq"], "agent-1", "s1",
                                reason="the search returned a counterexample")

        queue = self.led.queue()
        self.assertEqual(queue["next"], [])
        self.assertEqual(queue["unjudged"], [])

    def test_a_deferred_question_stays_in_the_queue(self):
        # Deferred means waiting, not finished, so it still needs an order.
        hid = self.hypothesis("this one waits on something")
        self.judge(hid, "cheap", "decisive")
        state = self.led.status(hid)
        self.led.declare_status(hid, "deferred", state["seq"], "agent-1", "s1",
                                reason="waiting", wake_when="the paper appears",
                                wake_check="test -f paper.pdf")

        self.assertEqual([r["hypothesis"] for r in self.led.queue()["next"]], [hid])

    # -- refusals ----------------------------------------------------------

    def test_a_rank_with_no_reason_is_refused(self):
        hid = self.hypothesis("some question")
        with self.assertRaises(Invalid):
            self.judge(hid, "cheap", "decisive", reason="   ")

    def test_an_unknown_cost_is_refused(self):
        hid = self.hypothesis("some question")
        with self.assertRaises(Invalid):
            self.judge(hid, "quite cheap really", "decisive")

    def test_an_unknown_consequence_is_refused(self):
        hid = self.hypothesis("some question")
        with self.assertRaises(Invalid):
            self.judge(hid, "cheap", "interesting")

    def test_triaging_an_unknown_hypothesis_is_refused(self):
        with self.assertRaises(Conflict):
            self.judge("h_notreal", "cheap", "decisive")

    def test_triaging_a_settled_hypothesis_is_refused(self):
        hid = self.hypothesis("this one is done")
        state = self.led.status(hid)
        self.led.declare_status(hid, "withdrawn", state["seq"], "agent-1", "s1",
                                reason="the framework already exists")
        with self.assertRaises(Conflict):
            self.judge(hid, "cheap", "decisive")

    # -- history -----------------------------------------------------------

    def test_changing_your_mind_is_recorded_not_overwritten(self):
        hid = self.hypothesis("this one looked cheap at first")
        self.judge(hid, "cheap", "decisive", reason="looked like one search")
        self.judge(hid, "expensive", "decisive", reason="the search needs full texts")

        latest = self.led.latest_triage(hid)
        self.assertEqual(latest["cost"], "expensive")
        rows = self.led.connection.execute(
            "SELECT cost FROM triage WHERE hypothesis_id = ? ORDER BY seq", (hid,)
        ).fetchall()
        self.assertEqual([r["cost"] for r in rows], ["cheap", "expensive"])

    def test_a_triage_row_cannot_be_changed(self):
        hid = self.hypothesis("some question")
        seq = self.judge(hid, "cheap", "decisive")
        with self.assertRaises(sqlite3.IntegrityError):
            self.led.connection.execute(
                "UPDATE triage SET cost = 'expensive' WHERE seq = ?", (seq,)
            )


class MigrationCase(unittest.TestCase):
    """A store written before triage existed must carry forward."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"

    def tearDown(self):
        self.dir.cleanup()

    def test_a_version_one_store_gains_triage_on_open(self):
        led = Ledger.create(self.path)
        hid = led.add_hypothesis(
            statement="written before triage existed",
            falsifier="a counterexample is found",
            agent="agent-1",
            session="s1",
        )
        # Roll the store back to how version 1 left it.
        led.connection.execute("DROP TRIGGER no_update_triage")
        led.connection.execute("DROP TRIGGER no_delete_triage")
        led.connection.execute("DROP TABLE triage")
        led.connection.execute("DELETE FROM schema_migrations WHERE version = 2")
        led.connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) "
            "VALUES (1, '2026-01-01T00:00:00.000Z')"
        )
        led.close()

        reopened = Ledger.open(self.path)
        try:
            seq = reopened.triage(hid, "cheap", "decisive", "still works", "a", "s")
            self.assertGreater(seq, 0)
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
