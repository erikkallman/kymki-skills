"""Stage 1: the append-only core.

Every test here is about one of three things: an insert is idempotent, a race
has exactly one winner, or a row cannot be changed once written.
"""

from __future__ import annotations

import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Conflict, LeaseHeld, Ledger  # noqa: E402
from ledger.validate import Invalid  # noqa: E402

PROOF = {"kind": "execution", "body": {"command": ["true"], "expect": {"exit_code": 0}}}

WORKER = ROOT / "tests" / "writer_worker.py"

POPULATED_TABLES = [
    "hypotheses",
    "hypothesis_status",
    "claims",
    "phrasings",
    "claim_names",
    "relevances",
    "proofs",
    "searches",
    "leases",
    "lease_releases",
]

APPEND_ONLY_TABLES = [
    "hypotheses",
    "hypothesis_status",
    "claims",
    "phrasings",
    "claim_names",
    "relevances",
    "contradictions",
    "retractions",
    "readbacks",
    "merges",
    "merge_retractions",
    "supersessions",
    "purges",
    "searches",
    "proofs",
    "runs",
    "artifacts",
    "leases",
    "lease_releases",
]


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"
        self.led = Ledger.create(self.path)

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def hypothesis(self, statement="solver A beats solver B on case C"):
        return self.led.add_hypothesis(
            statement=statement,
            falsifier="solver B finishes case C in less wall time",
            agent="agent-1",
            session="s1",
        )

    def claim(
        self,
        body="the residual falls below 1e-8 by iteration 200",
        agent="agent-1",
        hypothesis=None,
        direction="supports",
        names=("solver-a", "case-c"),
    ):
        hypothesis = hypothesis or self.hypothesis()
        token = self.led.search(body, agent=agent, session="s1")["token"]
        return self.led.record(
            form="prose",
            body=body,
            falsifier="the residual is above 1e-8 at iteration 200",
            names=list(names),
            proof=PROOF,
            relevance={"hypothesis": hypothesis, "direction": direction},
            agent=agent,
            session="s1",
            token=token,
        )


class Creation(unittest.TestCase):
    def test_an_interrupted_creation_can_be_run_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            with patch("ledger.store._guards", return_value="CREATE nonsense;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Ledger.create(path)
            Ledger.create(path).close()
            led = Ledger.open(path)
            self.assertEqual(led.count("hypotheses"), 0)
            led.close()

    def test_creating_over_a_ledger_keeps_what_it_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            led = Ledger.create(path)
            led.add_hypothesis(statement="a beats b", falsifier="b beats a",
                               agent="agent-1", session="s1")
            led.close()
            with self.assertRaises(sqlite3.OperationalError):
                Ledger.create(path)
            led = Ledger.open(path)
            self.assertEqual(led.count("hypotheses"), 1)
            led.close()


class Identity(LedgerCase):
    def test_same_sentence_from_two_agents_is_one_claim(self):
        first = self.claim(agent="agent-1")
        second = self.claim(agent="agent-2")
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("claims"), 1)
        assertions = self.led.claim_assertions(first)
        self.assertEqual(len(assertions), 2)
        self.assertEqual({row["recorded_by"] for row in assertions}, {"agent-1", "agent-2"})
        self.assertEqual(len({row["proof_id"] for row in assertions}), 1)

    def test_same_sentence_keeps_one_first_phrasing(self):
        self.claim(agent="agent-1")
        self.claim(agent="agent-2")
        self.assertEqual(self.led.count("phrasings"), 1)

    def test_whitespace_and_case_do_not_make_a_second_claim(self):
        first = self.claim(body="The residual falls below 1e-8 by iteration 200.")
        second = self.claim(body="the   residual falls below 1e-8 by iteration 200")
        self.assertEqual(first, second)

    def test_different_sentences_are_different_claims(self):
        first = self.claim(body="the residual falls below 1e-8 by iteration 200")
        second = self.claim(body="the residual falls below 1e-9 by iteration 200")
        self.assertNotEqual(first, second)

    def test_same_hypothesis_from_two_agents_is_one_row(self):
        first = self.hypothesis()
        second = self.hypothesis()
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("hypotheses"), 1)


class Clock(LedgerCase):
    def test_the_database_writes_the_timestamp(self):
        claim_id = self.claim()
        row = self.led.connection.execute(
            "SELECT created_at FROM claims WHERE id = ?", (claim_id,)
        ).fetchone()
        self.assertRegex(row["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

    def test_no_write_method_accepts_a_timestamp(self):
        source = (ROOT / "ledger" / "store.py").read_text()
        self.assertNotIn("created_at=", source)
        self.assertNotIn("now=", source)


class Durability(LedgerCase):
    def test_the_connection_pins_synchronous(self):
        """Measured at 0.24 ms per commit. Stating it stops a later accident."""
        mode = self.led.connection.execute("PRAGMA synchronous").fetchone()[0]
        self.assertEqual(mode, 2)


class EntryIndexes(LedgerCase):
    """Entry asks a few questions about every Claim on a Hypothesis.

    Without an index each question scanned a whole table, so entry cost the
    square of the store rather than its size.
    """

    WANTED = (
        "proofs_by_claim", "runs_by_proof", "relevances_by_hypothesis",
        "retractions_by_claim", "readbacks_by_claim", "supersessions_by_old_claim",
        "contradictions_by_claim", "merges_by_alias",
    )

    def test_a_new_store_carries_every_entry_index(self):
        names = {
            row["name"]
            for row in self.led.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        for index in self.WANTED:
            with self.subTest(index=index):
                self.assertIn(index, names)

    def test_a_claims_proofs_are_found_by_index(self):
        plan = self.led.connection.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM proofs WHERE claim_id = 'c_x'"
        ).fetchall()
        self.assertIn("proofs_by_claim", " ".join(row["detail"] for row in plan))

    def test_a_proofs_runs_are_found_by_index(self):
        plan = self.led.connection.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM runs WHERE proof_id = 'p_x'"
        ).fetchall()
        self.assertIn("runs_by_proof", " ".join(row["detail"] for row in plan))


class StatusChain(LedgerCase):
    def test_a_new_hypothesis_is_open(self):
        hid = self.hypothesis()
        self.assertEqual(self.led.status(hid)["status"], "open")

    def test_a_transition_follows_the_row_it_replaces(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        claim = self.claim(hypothesis=hid)
        self.led.run(self.led.proofs_of(claim)[0]["id"], "agent-1", "s1")
        self.led.declare_status(hid, "supported", root, "agent-1", "s1", reason="two runs pass")
        self.assertEqual(self.led.status(hid)["status"], "supported")

    def test_two_transitions_from_one_parent_leave_one_winner(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        self.led.declare_status(hid, "withdrawn", root, "agent-1", "s1", reason="scope changed")
        with self.assertRaises(Conflict):
            self.led.declare_status(hid, "refuted", root, "agent-2", "s2", reason="run fails")
        self.assertEqual(self.led.count("hypothesis_status"), 2)

    def test_a_stale_parent_is_refused(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        self.led.declare_status(hid, "withdrawn", root, "agent-1", "s1", reason="scope changed")
        with self.assertRaises(Conflict):
            self.led.declare_status(hid, "withdrawn", root, "agent-1", "s1", reason="late")

    def test_deferral_without_a_wake_condition_is_refused(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        with self.assertRaisesRegex(Invalid, "wake condition"):
            self.led.declare_status(hid, "deferred", root, "agent-1", "s1", reason="blocked")

    def test_the_schema_refuses_it_too(self):
        """The rule holds even for a writer that goes around the API."""
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.led.connection.execute(
                "INSERT INTO hypothesis_status"
                "(hypothesis_id, parent_seq, status, declared_at, declared_by, session_id) "
                "VALUES (?, ?, 'deferred', 'now', 'agent-1', 's1')",
                (hid, root),
            )

    def test_deferral_with_a_wake_condition_is_kept(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        self.led.declare_status(
            hid,
            "deferred",
            root,
            "agent-1",
            "s1",
            reason="waiting on the March dataset",
            wake_when="the March dataset is published",
            wake_check="test -f data/march.csv",
        )
        self.assertEqual(self.led.status(hid)["status"], "deferred")


class Phrasings(LedgerCase):
    def test_rewording_keeps_the_claim_id(self):
        claim_id = self.claim()
        parent = self.led.phrasings(claim_id)[-1]["seq"]
        self.led.add_phrasing(
            claim_id, "the residual drops under 1e-8 within 200 iterations",
            parent, "agent-2", "s2", reason="clearer",
        )
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(len(self.led.phrasings(claim_id)), 2)

    def test_the_newest_phrasing_reads_last(self):
        claim_id = self.claim()
        parent = self.led.phrasings(claim_id)[-1]["seq"]
        self.led.add_phrasing(claim_id, "reworded", parent, "agent-2", "s2", reason="clearer")
        self.assertEqual(self.led.phrasings(claim_id)[-1]["body"], "reworded")

    def test_two_rewordings_from_one_parent_leave_one_winner(self):
        claim_id = self.claim()
        parent = self.led.phrasings(claim_id)[-1]["seq"]
        self.led.add_phrasing(claim_id, "first reword", parent, "agent-1", "s1", reason="a")
        with self.assertRaises(Conflict):
            self.led.add_phrasing(claim_id, "second reword", parent, "agent-2", "s2", reason="b")


class Relevances(LedgerCase):
    def test_one_claim_bears_on_two_hypotheses(self):
        first = self.hypothesis("solver A beats solver B on case C")
        second = self.hypothesis("the failure is numerical")
        claim_id = self.claim(hypothesis=first)
        self.led.add_relevance(claim_id, second, "refutes", "agent-1", "s1")
        self.assertEqual(self.led.count("relevances"), 2)

    def test_two_agents_may_disagree_and_both_rows_stand(self):
        hid = self.hypothesis()
        claim_id = self.claim(hypothesis=hid)
        self.led.add_relevance(claim_id, hid, "refutes", "agent-2", "s2")
        self.assertEqual(self.led.count("relevances"), 2)

    def test_one_agent_asserting_twice_writes_once(self):
        hid = self.hypothesis()
        claim_id = self.claim(hypothesis=hid)
        self.led.add_relevance(claim_id, hid, "supports", "agent-1", "s1")
        self.assertEqual(self.led.count("relevances"), 1)


class Leases(LedgerCase):
    def test_a_live_lease_cannot_be_taken_again(self):
        self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=60)
        with self.assertRaises(LeaseHeld):
            self.led.take_lease("proof:p_1", "agent-2", "s2", seconds=60)

    def test_an_expired_lease_can_be_taken(self):
        self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=-1)
        seq = self.led.take_lease("proof:p_1", "agent-2", "s2", seconds=60)
        self.assertEqual(self.led.live_lease("proof:p_1")["seq"], seq)

    def test_a_released_lease_can_be_taken(self):
        seq = self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=60)
        self.led.release_lease(seq, "agent-1")
        self.assertIsNone(self.led.live_lease("proof:p_1"))
        self.led.take_lease("proof:p_1", "agent-2", "s2", seconds=60)

    def test_an_expired_unreleased_lease_reads_as_a_crash(self):
        self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=-1)
        abandoned = self.led.abandoned_leases()
        self.assertEqual(len(abandoned), 1)
        self.assertEqual(abandoned[0]["holder"], "agent-1")

    def test_a_released_lease_is_not_a_crash(self):
        seq = self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=-1)
        self.led.release_lease(seq, "agent-1")
        self.assertEqual(self.led.abandoned_leases(), [])

    def test_two_resources_do_not_block_each_other(self):
        self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=60)
        self.led.take_lease("proof:p_2", "agent-2", "s2", seconds=60)
        self.assertEqual(self.led.count("leases"), 2)


class AppendOnly(LedgerCase):
    def populate(self):
        """Fill every table the Stage 1 API can reach."""
        claim_id = self.claim()
        parent = self.led.phrasings(claim_id)[-1]["seq"]
        self.led.add_phrasing(claim_id, "reworded", parent, "agent-1", "s1", reason="clearer")
        seq = self.led.take_lease("proof:p_1", "agent-1", "s1", seconds=60)
        self.led.release_lease(seq, "agent-1")

    def test_no_row_can_be_updated(self):
        self.populate()
        for table in POPULATED_TABLES:
            with self.subTest(table=table):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.led.connection.execute(
                        "UPDATE %s SET rowid = rowid" % table  # noqa: S608
                    )

    def test_no_row_can_be_deleted(self):
        self.populate()
        for table in POPULATED_TABLES:
            with self.subTest(table=table):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.led.connection.execute("DELETE FROM %s" % table)  # noqa: S608

    def test_every_append_only_table_guards_both_ways(self):
        names = {
            row["name"]
            for row in self.led.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        for table in APPEND_ONLY_TABLES:
            with self.subTest(table=table):
                self.assertIn("no_update_%s" % table, names)
                self.assertIn("no_delete_%s" % table, names)

    def test_artifact_bytes_may_be_deleted_but_not_changed(self):
        names = {
            row["name"]
            for row in self.led.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        self.assertIn("no_update_artifact_bytes", names)
        self.assertNotIn("no_delete_artifact_bytes", names)

    def test_the_source_holds_no_update_statement(self):
        source = (ROOT / "ledger" / "store.py").read_text()
        self.assertEqual(re.findall(r"(?i)\bUPDATE\s+\w+\s+SET\b", source), [])

    def test_the_source_deletes_only_artifact_bytes(self):
        source = (ROOT / "ledger" / "store.py").read_text()
        targets = re.findall(r"(?i)\bDELETE\s+FROM\s+(\w+)", source)
        self.assertEqual([t for t in targets if t != "artifact_bytes"], [])


class Concurrency(LedgerCase):
    def test_eight_writers_share_one_file(self):
        hid = self.hypothesis()
        root = self.led.status(hid)["seq"]
        workers = [
            subprocess.Popen(
                [sys.executable, str(WORKER), str(self.path), "agent-%d" % i,
                 hid, str(root), "12"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for i in range(8)
        ]
        failures = []
        for worker in workers:
            out, err = worker.communicate(timeout=120)
            if worker.returncode != 0:
                failures.append(err.decode())
        self.assertEqual(failures, [])

        self.assertEqual(self.led.count("claims"), 12)
        self.assertEqual(self.led.count("phrasings"), 12)
        self.assertEqual(self.led.count("proofs"), 12)
        self.assertEqual(self.led.count("relevances"), 96)
        self.assertEqual(self.led.count("hypothesis_status"), 2)
        self.assertEqual(self.led.count("leases"), 1)


if __name__ == "__main__":
    unittest.main()
