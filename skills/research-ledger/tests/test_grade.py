"""Stage 4: how strongly a Claim stands, and what weakens it."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger, LedgerError  # noqa: E402
from ledger.validate import Invalid  # noqa: E402

PASSING = [sys.executable, "-c", "print('ok')"]
FAILING = [sys.executable, "-c", "raise SystemExit(1)"]


class GradeCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.led = Ledger.create(Path(self.dir.name) / "ledger.db")
        self.hid = self.led.add_hypothesis(
            statement="solver A beats solver B on case C",
            falsifier="solver B finishes case C in less wall time",
            agent="agent-1",
            session="s1",
        )

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def claim(self, body="the residual falls below 1e-8 by iteration 200",
              proof=None, agent="agent-1", direction="supports", names=("solver-a",),
              form="prose", falsifier=None, restatement=None):
        proof = proof or {"kind": "execution",
                          "body": {"command": PASSING, "expect": {"exit_code": 0}}}
        token = self.led.search(str(body), agent=agent, session="s1")["token"]
        return self.led.record(
            form=form,
            body=body,
            falsifier=falsifier or "the residual is above 1e-8 at iteration 200",
            names=list(names),
            proof=proof,
            relevance={"hypothesis": self.hid, "direction": direction},
            agent=agent,
            session="s1",
            token=token,
            restatement=restatement,
        )

    def citation(self, quote="residual 1e-8", horizon=90):
        return {"kind": "citation",
                "body": {"source": "https://example.org", "quote": quote,
                         "read_on": "2026-08-17"},
                "horizon_days": horizon}


class Grade(GradeCase):
    def test_a_claim_with_no_run_has_no_grade(self):
        claim = self.claim()
        grade = self.led.grade(claim)
        self.assertIsNone(grade["strongest"])
        self.assertEqual(grade["agents"], 0)

    def test_one_passing_run_grades_by_its_kind(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        grade = self.led.grade(claim)
        self.assertEqual(grade["strongest"], "execution")
        self.assertEqual(grade["agents"], 1)
        self.assertEqual(grade["kinds"], 1)

    def test_a_failing_run_earns_no_grade(self):
        claim = self.claim(
            proof={"kind": "execution", "body": {"command": FAILING, "expect": {"exit_code": 0}}}
        )
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.grade(claim)["agents"], 0)

    def test_a_second_agent_raises_the_agent_count(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.led.run(proof, agent="agent-2", session="s2")
        self.assertEqual(self.led.grade(claim)["agents"], 2)

    def test_the_same_agent_running_twice_does_not(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.grade(claim)["agents"], 1)

    def test_a_second_kind_raises_the_kind_count(self):
        claim = self.claim()
        self.led.add_proof(claim, self.citation(), agent="agent-2", session="s2")
        for proof in self.led.proofs_of(claim):
            if proof["kind"] == "execution":
                self.led.run(proof["id"], agent="agent-1", session="s1")
            else:
                self.led.attest(proof["id"], "pass", agent="agent-2", session="s2",
                                note="the line is on page 4")
        grade = self.led.grade(claim)
        self.assertEqual(grade["kinds"], 2)
        self.assertEqual(grade["strongest"], "execution")

    def test_a_stale_run_stops_counting(self):
        claim = self.claim(proof=self.citation(horizon=0))
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.attest(proof, "pass", agent="agent-1", session="s1", note="page 4")
        self.assertEqual(self.led.grade(claim)["agents"], 0)

    def test_a_citation_only_claim_grades_below_an_executed_one(self):
        weak = self.claim(body="the paper reports 1e-8", proof=self.citation())
        proof = self.led.proofs_of(weak)[0]["id"]
        self.led.attest(proof, "pass", agent="agent-1", session="s1", note="page 4")
        self.assertEqual(self.led.grade(weak)["strongest"], "citation")


class Broken(GradeCase):
    def test_a_claim_whose_proof_now_fails_is_broken(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        citation = self.led.add_proof(claim, self.citation(), "agent-1", "s1")
        self.led.attest(citation, "pass", "agent-2", "s2", note="looked up")
        self.led.attest(citation, "fail", "agent-2", "s2", note="contrary reading")
        self.assertTrue(self.led.is_broken(claim))
        self.assertEqual(self.led.grade(claim), {"strongest": "execution", "agents": 1, "kinds": 1})
        self.led.attest(citation, "pass", "agent-3", "s3", note="verified again")
        self.assertFalse(self.led.is_broken(claim))
        self.assertEqual(self.led.grade(claim), {"strongest": "execution", "agents": 2, "kinds": 2})

    def test_a_claim_that_only_ever_passed_is_not_broken(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertFalse(self.led.is_broken(claim))

    def test_a_claim_that_never_passed_is_not_broken(self):
        claim = self.claim(
            proof={"kind": "execution", "body": {"command": FAILING, "expect": {"exit_code": 0}}}
        )
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertFalse(self.led.is_broken(claim))

    def test_the_store_never_retracts_a_broken_claim_by_itself(self):
        claim = self.claim()
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="agent-1", session="s1")
        self.led.add_proof(
            claim,
            {"kind": "execution", "body": {"command": FAILING, "expect": {"exit_code": 0}}},
            agent="agent-1", session="s1",
        )
        self.led.run(self.led.proofs_of(claim)[-1]["id"], agent="agent-1", session="s1")
        self.assertFalse(self.led.is_retracted(claim))


class Retraction(GradeCase):
    def test_a_retraction_needs_a_reason_the_store_can_point_at(self):
        claim = self.claim()
        with self.assertRaises(Invalid):
            self.led.retract(claim, "failing_run", "it broke", "agent-1", "s1")

    def test_a_retraction_can_cite_a_failing_run(self):
        claim = self.claim(
            proof={"kind": "execution", "body": {"command": FAILING, "expect": {"exit_code": 0}}}
        )
        proof = self.led.proofs_of(claim)[0]["id"]
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.led.retract(claim, "failing_run", "the command fails now", "agent-1", "s1",
                         run_seq=run["seq"])
        self.assertTrue(self.led.is_retracted(claim))

    def test_a_retraction_can_cite_a_contradicting_claim(self):
        first = self.claim()
        second = self.claim(body="the residual stays above 1e-8 at iteration 400")
        with self.assertRaisesRegex(LedgerError, "no declared contradiction"):
            self.led.retract(first, "contradicting_claim", "the later run disagrees",
                             "agent-1", "s1", other_claim_id=second)
        self.assertFalse(self.led.is_retracted(first))
        self.led.declare_contradiction(second, first, "the residual cannot meet both bounds",
                                       "agent-1", "s1")
        self.led.retract(first, "contradicting_claim", "the later run disagrees", "agent-1", "s1",
                         other_claim_id=second)
        self.assertTrue(self.led.is_retracted(first))

    def test_a_retraction_cannot_cite_a_run_of_another_claim(self):
        first = self.claim()
        second = self.claim(
            body="the residual rises in the first iteration",
            proof={"kind": "execution",
                   "body": {"command": FAILING, "expect": {"exit_code": 0}}},
        )
        proof = self.led.proofs_of(second)[0]["id"]
        run = self.led.run(proof, agent="agent-1", session="s1")
        with self.assertRaisesRegex(LedgerError, "must have failed"):
            self.led.retract(first, "failing_run", "the other proof failed", "agent-1", "s1",
                             run_seq=run["seq"])
        self.assertFalse(self.led.is_retracted(first))

    def test_an_author_may_simply_withdraw(self):
        claim = self.claim()
        self.led.retract(claim, "withdrawn", "I misread the log", "agent-1", "s1")
        self.assertTrue(self.led.is_retracted(claim))

    def test_an_unknown_reason_is_refused(self):
        claim = self.claim()
        with self.assertRaises(Invalid):
            self.led.retract(claim, "felt wrong", "no reason", "agent-1", "s1")

    def test_a_retraction_pointing_at_nothing_is_refused(self):
        claim = self.claim()
        with self.assertRaises(LedgerError):
            self.led.retract(claim, "failing_run", "it broke", "agent-1", "s1", run_seq=999)


class Readbacks(GradeCase):
    def test_an_agent_records_that_it_could_act_on_a_claim(self):
        claim = self.claim()
        self.led.readback(claim, True, agent="agent-2", session="s2")
        self.assertEqual(self.led.count("readbacks"), 1)

    def test_an_agent_records_that_it_could_not(self):
        claim = self.claim()
        self.led.readback(claim, False, agent="agent-2", session="s2",
                          note="which case is C?")
        self.assertEqual(self.led.complaints([claim])[0]["claim"], claim)

    def test_a_claim_nobody_stumbled_on_is_not_listed(self):
        claim = self.claim()
        self.led.readback(claim, True, agent="agent-2", session="s2")
        self.assertEqual(self.led.complaints([claim]), [])

    def test_a_failed_readback_needs_a_note(self):
        claim = self.claim()
        with self.assertRaises(Invalid):
            self.led.readback(claim, False, agent="agent-2", session="s2")


class Merges(GradeCase):
    def test_a_name_resolves_to_itself_by_default(self):
        self.assertEqual(self.led.resolve_name("solver-a"), "solver-a")

    def test_a_merged_name_resolves_to_its_survivor(self):
        self.led.merge("solverA", "solver-a", "one solver, two spellings", "agent-1", "s1")
        self.assertEqual(self.led.resolve_name("solverA"), "solver-a")

    def test_merges_chain(self):
        self.led.merge("solverA", "solver_a", "spelling", "agent-1", "s1")
        self.led.merge("solver_a", "solver-a", "spelling", "agent-1", "s1")
        self.assertEqual(self.led.resolve_name("solverA"), "solver-a")

    def test_a_merge_that_would_close_a_loop_is_refused(self):
        self.led.merge("solverA", "solver-a", "spelling", "agent-1", "s1")
        with self.assertRaises(LedgerError):
            self.led.merge("solver-a", "solverA", "the other way", "agent-1", "s1")

    def test_a_retracted_merge_stops_resolving(self):
        seq = self.led.merge("solverA", "solver-a", "spelling", "agent-1", "s1")
        self.led.retract_merge(seq, "different solvers after all", "agent-1")
        self.assertEqual(self.led.resolve_name("solverA"), "solverA")

    def test_a_merge_leaves_the_claims_alone(self):
        claim = self.claim(names=("solverA",))
        self.led.merge("solverA", "solver-a", "spelling", "agent-1", "s1")
        names = [row["name"] for row in self.led.connection.execute(
            "SELECT name FROM claim_names WHERE claim_id = ?", (claim,))]
        self.assertEqual(names, ["solverA"])


if __name__ == "__main__":
    unittest.main()
