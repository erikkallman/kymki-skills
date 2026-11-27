"""Triage: what to check next, and what nobody has judged.

A store full of open questions is not a plan. These tests are about the
ordering: that it puts the cheap decisive check first, that it refuses a rank
with no reason behind it, that it does not quietly rank a question nobody has
judged, and that changing your mind is recorded rather than overwritten.
"""

from __future__ import annotations

import re
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import MIGRATIONS, Conflict, Ledger  # noqa: E402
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
        self.led.declare_status(hid, "withdrawn", state["seq"], "agent-1", "s1",
                                reason="the question is outside the project")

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

    def test_version_three_history_survives_provenance_migration(self):
        led = Ledger.create(self.path)
        hid = led.add_hypothesis("solver A converges", "A exceeds its limit", "Ada", "build")
        token = led.search("solver A converges", "Ada", "build")["token"]
        claim = led.record(
            "prose", "solver A converges on case B", "solver A exceeds 20 iterations",
            ["solver A"], {"kind": "execution",
                           "body": {"command": [sys.executable, "-c", "pass"],
                                    "expect": {"exit_code": 0}}},
            {"hypothesis": hid, "direction": "supports"}, "Ada", "build", token,
        )
        proof = led.proofs_of(claim)[0]["id"]
        seq = led.run(proof, "Ada", "build")["seq"]
        digest = led.add_bytes(b"old artifact", "Ada", "build", made_by_command=["collect"])
        led.connection.execute("DROP TABLE record_receipts")
        led.connection.execute("DROP TABLE claim_assertions")
        led.connection.execute("DROP TABLE artifact_observations")
        led.connection.execute("DELETE FROM schema_migrations WHERE version > 3")
        led.connection.execute("INSERT INTO schema_migrations VALUES (3, '2026-01-01')")
        led.close()

        def show(identifier):
            output = subprocess.check_output(
                [sys.executable, "-m", "ledger", "--db", str(self.path), "show", str(identifier)],
                cwd=ROOT,
            )
            return json.loads(output)

        shown = show(claim)
        self.assertEqual(shown["assertions"][0]["legacy"], 1)
        self.assertEqual(shown["assertions"][0]["recorded_by"], "Ada")
        self.assertIsNone(shown["assertions"][0]["proof_id"])
        self.assertEqual(shown["proofs"][0]["id"], proof)
        self.assertEqual(show(seq)["run"]["verdict"], "pass")
        artifact = show(digest)
        self.assertTrue(artifact["matches_hash"])
        self.assertEqual(artifact["observations"][0]["legacy"], 1)
        self.assertEqual(artifact["observations"][0]["made_by_command"], '["collect"]')

    def rewind_to_version_one(self, led):
        """Undo everything the migrations create, following the migration data.

        Naming the pieces by hand meant this test passed the newest store off as
        an old one the moment a version was added, so nothing migrated and the
        test still went green for the wrong reason.
        """
        for version in sorted(MIGRATIONS, reverse=True):
            for statement in MIGRATIONS[version]:
                made = re.match(
                    r"\s*CREATE (TABLE|INDEX|TRIGGER) (?:IF NOT EXISTS )?(\w+)",
                    statement,
                )
                if made:
                    led.connection.execute("DROP %s IF EXISTS %s" % (made.group(1),
                                                                     made.group(2)))
        led.connection.execute("DELETE FROM schema_migrations WHERE version > 1")
        led.connection.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) "
            "VALUES (1, '2026-01-01T00:00:00.000Z')"
        )

    def test_a_version_one_store_gains_every_later_change_on_open(self):
        led = Ledger.create(self.path)
        hid = led.add_hypothesis(
            statement="written before triage existed",
            falsifier="a counterexample is found",
            agent="agent-1",
            session="s1",
        )
        self.rewind_to_version_one(led)
        led.close()

        reopened = Ledger.open(self.path)
        try:
            seq = reopened.triage(hid, "cheap", "decisive", "still works", "a", "s")
            self.assertGreater(seq, 0)
            names = {
                row["name"]
                for row in reopened.connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
            self.assertIn("proofs_by_claim", names)
            self.assertIn("runs_by_proof", names)
        finally:
            reopened.close()

    def test_rewinding_really_removes_what_the_migrations_made(self):
        """Without this, the test above can pass by never rewinding anything."""
        led = Ledger.create(self.path)
        self.rewind_to_version_one(led)
        tables = {
            row["name"]
            for row in led.connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'index')"
            )
        }
        led.close()
        self.assertNotIn("triage", tables)
        self.assertNotIn("proofs_by_claim", tables)


if __name__ == "__main__":
    unittest.main()
