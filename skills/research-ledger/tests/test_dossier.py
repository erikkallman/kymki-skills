"""Stage 4: what an Agent reads on entering, and what bounds it."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger import environment  # noqa: E402
from ledger.store import Ledger  # noqa: E402

TRUE = "/usr/bin/true" if Path("/usr/bin/true").exists() else "true"

PASSING = [sys.executable, "-c", "print('ok')"]
FAILING = [sys.executable, "-c", "raise SystemExit(1)"]


class DossierCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.led = Ledger.create(Path(self.dir.name) / "ledger.db")
        self.hid = self.led.add_hypothesis(
            statement="solver A beats solver B on case C",
            falsifier="solver B finishes case C in less wall time",
            agent="agent-1",
            session="s1",
        )
        self.token = self.led.search("start", agent="agent-1", session="s1")["token"]

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def claim(self, body, direction="supports", agent="agent-1", names=("solver-a",),
              form="prose", restatement=None, proof=None, hypothesis=None):
        proof = proof or {"kind": "execution",
                          "body": {"command": PASSING, "expect": {"exit_code": 0}}}
        token = self.token if agent == "agent-1" else self.led.search(
            "start", agent=agent, session="s2")["token"]
        return self.led.record(
            form=form,
            body=body,
            falsifier="the opposite happens",
            names=list(names),
            proof=proof,
            relevance={"hypothesis": hypothesis or self.hid, "direction": direction},
            agent=agent,
            session="s1",
            token=token,
            restatement=restatement,
        )

    def quantity(self, value, tolerance, names=("runtime",), agent="agent-1"):
        return self.claim(
            body={"value": value, "unit": "s", "tolerance": tolerance},
            form="quantity",
            names=names,
            agent=agent,
            restatement="Solver A finishes case C in %s s." % value,
        )


class Sections(DossierCase):
    def test_the_dossier_names_its_hypothesis_and_status(self):
        view = self.led.dossier(self.hid)
        self.assertEqual(view["hypothesis"], self.hid)
        self.assertEqual(view["subject"]["id"], self.hid)
        self.assertEqual(view["declared_state"], "open")

    def test_supporting_and_refuting_claims_are_separated(self):
        for body, direction in (("the residual falls below 1e-8", "supports"),
                                ("the memory use doubles", "refutes")):
            claim = self.claim(body, direction=direction)
            self.led.run(self.led.proofs_of(claim)[0]["id"], agent="agent-1", session="s1")
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["supporting"]), 1)
        self.assertEqual(len(view["refuting"]), 1)

    def test_a_claim_with_no_run_is_listed_as_unproven(self):
        self.claim("the residual falls below 1e-8")
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["unproven"]), 1)

    def test_a_claim_with_a_passing_run_leaves_the_unproven_list(self):
        claim = self.claim("the residual falls below 1e-8")
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="agent-1", session="s1")
        self.assertEqual(self.led.dossier(self.hid)["unproven"], [])

    def test_a_broken_claim_is_listed(self):
        claim = self.claim("the residual falls below 1e-8")
        proof = self.led.add_proof(
            claim, {"kind": "citation", "horizon_days": 30,
                    "body": {"source": "notebook", "quote": "1e-8", "read_on": "2026-09-22"}},
            agent="agent-1", session="s1")
        self.led.attest(proof, "pass", "agent-1", "s1", note="first reading")
        self.led.attest(proof, "fail", "agent-1", "s1", note="reading overturned")
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["broken"]), 1)
        self.assertEqual(view["supporting"], [])
        self.assertEqual(view["failed"][0]["verdict"], "fail")

    def test_a_retracted_claim_leaves_the_supporting_list(self):
        claim = self.claim("the residual falls below 1e-8")
        self.led.retract(claim, "withdrawn", "I misread the log", "agent-1", "s1")
        self.assertEqual(self.led.dossier(self.hid)["supporting"], [])

    def test_a_stale_run_is_listed(self):
        claim = self.claim(
            "the paper reports 1e-8",
            proof={"kind": "citation",
                   "body": {"source": "https://example.org", "quote": "1e-8",
                            "read_on": "2026-08-17"},
                   "horizon_days": 0},
        )
        self.led.attest(self.led.proofs_of(claim)[0]["id"], "pass",
                        agent="agent-1", session="s1", note="page 4")
        self.assertEqual(len(self.led.dossier(self.hid)["stale"]), 1)

    def test_a_disputed_relevance_is_listed_and_left_out_of_both_counts(self):
        claim = self.claim("the residual falls below 1e-8", direction="supports")
        self.led.add_relevance(claim, self.hid, "refutes", "agent-2", "s2")
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["disputed"]), 1)
        self.assertEqual(view["counts"]["supports"], 0)
        self.assertEqual(view["counts"]["refutes"], 0)
        self.assertEqual(view["counts"]["disputed"], 1)

    def test_the_declared_status_is_flagged_when_it_disagrees(self):
        claim = self.claim("the residual falls below 1e-8")
        self.led.run(self.led.proofs_of(claim)[0]["id"], "agent-1", "s1")
        root = self.led.status(self.hid)["seq"]
        self.led.declare_status(self.hid, "supported", root, "agent-1", "s1",
                                reason="a passing proof supports it")
        self.led.retract(claim, "withdrawn", "wrong case", "agent-1", "s1")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["declared_state"], "supported")
        self.assertTrue(view["declaration_disagrees"])

    def test_a_quantity_claim_reads_as_its_restatement(self):
        self.quantity(3.2, 0.1)
        view = self.led.dossier(self.hid, agent="agent-2")
        self.assertEqual(view["asserted"]["supports"][0]["body"],
                         "Solver A finishes case C in 3.2 s.")

    def test_the_stated_body_is_still_there_underneath(self):
        self.quantity(3.2, 0.1)
        view = self.led.dossier(self.hid)
        self.assertIn("tolerance", view["asserted"]["supports"][0]["stated"])

    def test_a_prose_claim_reads_as_itself(self):
        self.claim("the residual falls below 1e-8")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["asserted"]["supports"][0]["body"], "the residual falls below 1e-8")

    def test_the_dossier_asks_for_one_readback(self):
        self.claim("the residual falls below 1e-8")
        view = self.led.dossier(self.hid, agent="agent-2")
        self.assertIsNotNone(view["readback_due"])

    def test_it_stops_asking_once_that_agent_has_read_it(self):
        claim = self.claim("the residual falls below 1e-8")
        self.led.readback(claim, True, agent="agent-2", session="s2")
        view = self.led.dossier(self.hid, agent="agent-2")
        self.assertIsNone(view["readback_due"])


class SupportMeansEvidence(DossierCase):
    """`counts` says what Agents asserted. `evidence` says what stands up.

    The computed state used to read the assertions, so a hypothesis whose only
    claim was retracted, unrun or failing still reported itself supported.
    """

    def proved(self, body="the residual falls below 1e-8", direction="supports"):
        claim = self.claim(body, direction=direction)
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="agent-1", session="s1")
        return claim

    def test_a_fresh_passing_run_counts(self):
        self.proved()
        view = self.led.dossier(self.hid)
        self.assertEqual(view["evidence"]["supports"], 1)
        self.assertEqual(view["computed_state"], "supported")

    def test_an_unrun_claim_does_not_count(self):
        self.claim("the residual falls below 1e-8")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["counts"]["supports"], 1)
        self.assertEqual(view["evidence"]["supports"], 0)
        self.assertEqual(view["computed_state"], "open")

    def test_a_retracted_claim_does_not_count(self):
        claim = self.proved()
        self.led.retract(claim, "withdrawn", "I misread the log", "agent-1", "s1")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["counts"]["supports"], 1)
        self.assertEqual(view["evidence"]["supports"], 0)
        self.assertEqual(view["computed_state"], "open")
        self.assertEqual(view["inactive"][0]["state"], "retracted")
        self.assertEqual(self.led.grade(claim)["agents"], 0)

    def test_a_superseded_claim_does_not_count(self):
        claim = self.proved()
        replacement = self.claim("the residual falls below 1e-9")
        self.led.supersede(replacement, claim, "agent-1", "s1", reason="refined bound")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["supporting"], [])
        self.assertEqual(view["evidence"]["supports"], 0)
        self.assertEqual(view["inactive"][0]["state"], "superseded")

    def test_an_aged_measurement_is_historical(self):
        claim = self.claim(
            "The gauge read 2 bars.",
            proof={"kind": "measurement",
                   "body": {"procedure": "read the gauge", "observed_at": "2026-09-22"}},
        )
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.attest(proof, "pass", "agent-1", "s1", note="gauge log")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["aged"][0]["claim"], claim)
        self.assertEqual(view["evidence"]["supports"], 0)

    def test_a_claim_whose_only_run_failed_does_not_count(self):
        claim = self.claim(
            "the residual falls below 1e-8",
            proof={"kind": "execution",
                   "body": {"command": FAILING, "expect": {"exit_code": 0}}},
        )
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="agent-1", session="s1")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["evidence"]["supports"], 0)
        self.assertEqual(view["computed_state"], "open")

    def test_a_stale_run_stops_counting(self):
        claim = self.claim(
            "the paper reports 1e-8",
            proof={"kind": "citation",
                   "body": {"source": "https://example.org", "quote": "1e-8",
                            "read_on": "2026-09-23"},
                   "horizon_days": 0},
        )
        self.led.attest(self.led.proofs_of(claim)[0]["id"], "pass",
                        agent="agent-1", session="s1", note="page 4")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["evidence"]["supports"], 0)

    def test_refuting_evidence_beats_unproven_support(self):
        self.claim("the residual falls below 1e-8", direction="supports")
        self.proved("the memory use doubles", direction="refutes")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["computed_state"], "refuted")

    def test_the_asserted_counts_still_report_what_agents_claimed(self):
        self.claim("the residual falls below 1e-8")
        self.claim("the memory use doubles", direction="refutes")
        view = self.led.dossier(self.hid)
        self.assertEqual(view["counts"], {"supports": 1, "refutes": 1,
                                          "neutral": 0, "disputed": 0})


class Contradictions(DossierCase):
    def test_a_declared_contradiction_is_a_fact(self):
        first = self.claim("the residual falls below 1e-8")
        second = self.claim("the residual stays above 1e-8")
        self.led.declare_contradiction(first, second, "both cannot hold", "agent-1", "s1")
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["contradictions"]["declared"]), 1)
        self.assertEqual(view["contradictions"]["candidates"], [])

    def test_disjoint_quantities_sharing_a_name_are_a_candidate(self):
        self.quantity(3.2, 0.1)
        self.quantity(9.0, 0.1)
        view = self.led.dossier(self.hid)
        self.assertEqual(len(view["contradictions"]["candidates"]), 1)

    def test_overlapping_quantities_are_not(self):
        self.quantity(3.2, 0.5)
        self.quantity(3.4, 0.5)
        self.assertEqual(self.led.dossier(self.hid)["contradictions"]["candidates"], [])

    def test_quantities_about_different_things_are_not(self):
        self.quantity(3.2, 0.1, names=("runtime",))
        self.quantity(9.0, 0.1, names=("memory",))
        self.assertEqual(self.led.dossier(self.hid)["contradictions"]["candidates"], [])

    def test_a_merged_name_brings_two_quantities_into_conflict(self):
        self.quantity(3.2, 0.1, names=("runtime",))
        self.quantity(9.0, 0.1, names=("run-time",))
        self.assertEqual(self.led.dossier(self.hid)["contradictions"]["candidates"], [])
        self.led.merge("run-time", "runtime", "one measurement, two spellings",
                       "agent-1", "s1")
        self.assertEqual(len(self.led.dossier(self.hid)["contradictions"]["candidates"]), 1)

    def test_two_claims_pulling_opposite_ways_are_not_a_contradiction(self):
        self.claim("the residual falls below 1e-8", direction="supports")
        self.claim("the memory use doubles", direction="refutes")
        self.assertEqual(self.led.dossier(self.hid)["contradictions"]["candidates"], [])


class WakeList(DossierCase):
    def defer(self, check):
        root = self.led.status(self.hid)["seq"]
        self.led.declare_status(
            self.hid, "deferred", root, "agent-1", "s1",
            reason="waiting on the dataset",
            wake_when="the dataset is published",
            wake_check=check,
        )

    def test_a_deferred_hypothesis_wakes_when_its_check_passes(self):
        self.defer("%s -c \"raise SystemExit(0)\"" % sys.executable)
        self.assertEqual(len(self.led.wake_list(run=True)), 1)

    def test_it_stays_asleep_while_the_check_fails(self):
        self.defer("%s -c \"raise SystemExit(1)\"" % sys.executable)
        self.assertEqual(self.led.wake_list(run=True), [])

    def test_an_open_hypothesis_is_not_on_the_list(self):
        self.assertEqual(self.led.wake_list(run=True), [])

    def test_without_run_the_check_is_shown_and_not_executed(self):
        # The check would exit non-zero, so running it would hide this row.
        # It is listed anyway, with the command and who wrote it, because a
        # wake check is a string another agent put in the store.
        self.defer("%s -c \"raise SystemExit(1)\"" % sys.executable)
        shown = self.led.wake_list()
        self.assertEqual(len(shown), 1)
        self.assertIn("SystemExit(1)", shown[0]["wake_check"])
        self.assertEqual(shown[0]["deferred_by"], "agent-1")


class Bounds(DossierCase):
    def bulk(self, count, direction="supports", subject="residual"):
        for index in range(count):
            self.claim(
                "the %s reading number %d holds on case C" % (subject, index),
                direction=direction,
            )

    def test_every_section_respects_its_cap(self):
        self.bulk(12)
        self.bulk(12, direction="refutes", subject="memory")
        view = self.led.dossier(self.hid, cap=5)
        self.assertEqual(len(view["asserted"]["supports"]), 5)
        self.assertEqual(len(view["asserted"]["refutes"]), 5)
        self.assertEqual(len(view["unproven"]), 5)

    def test_the_counts_still_report_the_whole_store(self):
        self.bulk(12)
        view = self.led.dossier(self.hid, cap=5)
        self.assertEqual(view["counts"]["supports"], 12)

    def test_the_dossier_stays_the_same_size_as_the_store_grows(self):
        """Bounded output. Necessary and, on its own, misleading.

        This passed while entry took 13 seconds, because it measures bytes and
        entry is paid in queries and subprocesses. It stays as one of three.
        """
        self.bulk(30)
        small = len(json.dumps(self.led.dossier(self.hid, cap=5), default=str))
        self.bulk(170)
        large = len(json.dumps(self.led.dossier(self.hid, cap=5), default=str))
        self.assertLess(large, small * 1.5)


class EntryDoesBoundedWork(DossierCase):
    """Bounded output is not bounded work.

    Measured before the fix: ten Claims each holding one Run cost 1.284 s, 206
    SQL statements and 20 subprocesses, because `run_state` shells out to
    `git rev-parse` and the Dossier asked for every Run's state twice.
    """

    def with_runs(self, count):
        token = self.led.search("seed", agent="agent-1", session="s1")["token"]
        claims = [
            {"form": "prose",
             "body": "observation %d holds on case C" % index,
             "falsifier": "observation %d fails on case C" % index,
             "names": ["runtime"],
             "proof": {"kind": "execution",
                       "body": {"command": [TRUE], "expect": {"exit_code": 0}}},
             "relevance": {"hypothesis": self.hid, "direction": "supports"},
             "token": token}
            for index in range(count)
        ]
        for claim in self.led.record_many(claims, agent="agent-1", session="s1"):
            self.led.run(self.led.proofs_of(claim)[0]["id"], agent="agent-1",
                         session="s1", require_lease=False)

    def test_entry_spawns_no_subprocess_per_run(self):
        self.with_runs(10)
        calls = []
        real = environment.subprocess.run
        environment.subprocess.run = lambda *a, **k: (calls.append(a), real(*a, **k))[1]
        try:
            self.led.dossier(self.hid, cap=5)
        finally:
            environment.subprocess.run = real
        self.assertLessEqual(len(calls), 1, "%d subprocesses for 10 runs" % len(calls))

    def test_each_run_state_is_worked_out_once(self):
        """Count the work, not the asking. The Dossier may ask twice; the
        answer must be worked out once."""
        self.with_runs(10)
        worked = []
        real = self.led._run_state

        def counted(seq, *args, **kwargs):
            worked.append(seq)
            return real(seq, *args, **kwargs)

        self.led._run_state = counted
        self.led.dossier(self.hid, cap=5)
        self.assertEqual(len(worked), len(set(worked)),
                         "a run's state was worked out more than once")


class Quantities(DossierCase):
    def spread(self, count):
        token = self.led.search("seed", agent="agent-1", session="s1")["token"]
        claims = [
            {"form": "quantity",
             "body": {"value": float(index), "unit": "s", "tolerance": 0.01},
             "falsifier": "outside the tolerance",
             "names": ["runtime"],
             "proof": {"kind": "execution",
                       "body": {"command": [TRUE], "expect": {"exit_code": 0}}},
             "relevance": {"hypothesis": self.hid, "direction": "supports"},
             "token": token,
             "restatement": "Run %d takes %d seconds." % (index, index)}
            for index in range(count)
        ]
        return self.led.record_many(claims, agent="agent-1", session="s1")

    def test_the_widest_disagreement_comes_first(self):
        written = self.spread(20)
        candidates = self.led.dossier(self.hid, cap=3)["contradictions"]["candidates"]
        self.assertTrue(candidates)
        pair = set(candidates[0]["claims"])
        self.assertEqual(pair, {written[0], written[19]})

    def test_quantities_that_all_overlap_yield_nothing(self):
        token = self.led.search("seed", agent="agent-1", session="s1")["token"]
        claims = [
            {"form": "quantity",
             "body": {"value": 4.0 + index * 0.01, "unit": "s", "tolerance": 5.0},
             "falsifier": "outside the tolerance", "names": ["runtime"],
             "proof": {"kind": "execution",
                       "body": {"command": [TRUE], "expect": {"exit_code": 0}}},
             "relevance": {"hypothesis": self.hid, "direction": "supports"},
             "token": token, "restatement": "Run %d takes about 4 seconds." % index}
            for index in range(20)
        ]
        self.led.record_many(claims, agent="agent-1", session="s1")
        self.assertEqual(
            self.led.dossier(self.hid, cap=3)["contradictions"]["candidates"], []
        )

    def test_different_units_are_not_compared(self):
        token = self.led.search("seed", agent="agent-1", session="s1")["token"]
        for value, unit in ((4.1, "s"), (900.0, "ms")):
            self.led.record(
                form="quantity",
                body={"value": value, "unit": unit, "tolerance": 0.01},
                falsifier="outside the tolerance", names=["runtime"],
                proof={"kind": "execution",
                       "body": {"command": [TRUE], "expect": {"exit_code": 0}}},
                relevance={"hypothesis": self.hid, "direction": "supports"},
                agent="agent-1", session="s1", token=token,
                restatement="It takes %s %s." % (value, unit),
            )
        self.assertEqual(
            self.led.dossier(self.hid, cap=3)["contradictions"]["candidates"], []
        )

    def test_entry_cost_grows_no_worse_than_linearly(self):
        """Quadratic growth from 200 to 800 would be 16 times. The gate is 6."""
        self.spread(200)
        start = time.time()
        self.led.dossier(self.hid, cap=5)
        small = time.time() - start

        self.spread(800)
        start = time.time()
        self.led.dossier(self.hid, cap=5)
        large = time.time() - start

        self.assertLess(
            large, max(small, 0.01) * 6,
            "200 claims took %.2fs, 800 took %.2fs" % (small, large),
        )


if __name__ == "__main__":
    unittest.main()
