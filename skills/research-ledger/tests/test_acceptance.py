"""One research story, told end to end.

The unit tests ask whether each mechanism works. This asks whether the design's
promise holds: an Agent that dies without warning loses nothing it had written,
and a second Agent who never spoke to the first can pick the work up from the
store alone.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger  # noqa: E402

WORKER = ROOT / "tests" / "session_worker.py"
PASSING = [sys.executable, "-c", "print('ok')"]


class Story(unittest.TestCase):
    """Three sessions, two Agents, one Hypothesis, no conversation between them."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.path = self.root / "research.db"
        self.led = Ledger.create(self.path)
        self.hypothesis = self.led.add_hypothesis(
            statement="solver A beats solver B on case C",
            falsifier="solver B finishes case C in less wall time",
            agent="ada",
            session="monday",
        )

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    # -- helpers ----------------------------------------------------------

    def record(self, body, agent, session, direction="supports", proof=None,
               names=("solver-a", "case-c"), form="prose", restatement=None,
               falsifier=None):
        proof = proof or {"kind": "execution",
                          "body": {"command": PASSING, "expect": {"exit_code": 0}}}
        token = self.led.search(str(body), agent=agent, session=session)["token"]
        return self.led.record(
            form=form,
            body=body,
            falsifier=falsifier or "the opposite happens",
            names=list(names),
            proof=proof,
            relevance={"hypothesis": self.hypothesis, "direction": direction},
            agent=agent,
            session=session,
            token=token,
            restatement=restatement,
        )

    def data_file(self, seconds, name="run7.csv"):
        path = self.root / name
        path.write_text("iteration,seconds\n200,%s\n" % seconds)
        return path

    # -- session one, which is killed --------------------------------------

    def test_a_session_killed_without_warning_loses_only_what_it_had_not_written(self):
        committed = []
        with subprocess.Popen(
            [sys.executable, str(WORKER), str(self.path), self.hypothesis, "ada", "40"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as worker:
            try:
                for _ in range(6):
                    line = worker.stdout.readline().decode().strip()
                    if not line:
                        break
                    committed.append(line)
            finally:
                worker.kill()

        self.assertGreaterEqual(len(committed), 6, "the session never got going")
        self.assertLess(worker.returncode, 0, "the session was not killed")

        reopened = Ledger.open(self.path)
        try:
            for claim in committed:
                self.assertIsNotNone(
                    reopened.current_phrasing(claim),
                    "a Claim reported as committed is gone after the kill",
                )
            self.assertLess(reopened.count("claims"), 40)
        finally:
            reopened.close()

    def test_nothing_half_written_survives_a_kill(self):
        with subprocess.Popen(
            [sys.executable, str(WORKER), str(self.path), self.hypothesis, "ada", "60"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as worker:
            try:
                for _ in range(4):
                    worker.stdout.readline()
                time.sleep(0.02)
            finally:
                worker.kill()

        reopened = Ledger.open(self.path)
        try:
            claims = [
                row["id"] for row in reopened.connection.execute("SELECT id FROM claims")
            ]
            self.assertTrue(claims)
            for claim in claims:
                self.assertTrue(
                    reopened.proofs_of(claim),
                    "%s survived without the Proof it was written with" % claim,
                )
                self.assertTrue(
                    reopened.directions_on(claim, self.hypothesis),
                    "%s survived without the Relevance it was written with" % claim,
                )
                self.assertTrue(reopened.current_phrasing(claim))
        finally:
            reopened.close()

    # -- session two, cold, weeks later ------------------------------------

    def test_a_cold_agent_reads_the_dead_end_and_does_not_repeat_it(self):
        claim = self.record(
            "probing solver A with tolerance 1e-6 leaves the residual above 1e-8",
            agent="ada", session="monday", direction="refutes",
        )
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="ada", session="monday")
        view = self.led.dossier(self.hypothesis, agent="bo")
        told = " ".join(item["body"] for item in view["refuting"])
        self.assertIn("tolerance 1e-6", told)

    def test_a_cold_agent_can_trace_support_without_a_transcript(self):
        claim = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        proof = self.led.proofs_of(claim)[0]["id"]
        self.led.run(proof, agent="ada", session="monday")

        view = self.led.dossier(self.hypothesis, agent="bo")
        found = view["supporting"][0]
        trail = []
        for proof in self.led.proofs_of(found["claim"]):
            for run in self.led.runs(proof["id"]):
                trail.append((proof["kind"], run["verdict"], run["ran_by"],
                              run["environment_digest"]))
        self.assertEqual(trail[0][:3], ("execution", "pass", "ada"))
        self.assertIsNotNone(trail[0][3])

    def test_a_second_agent_corroborating_raises_the_grade(self):
        claim = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="ada", session="monday")
        self.assertEqual(self.led.grade(claim), {"strongest": "execution",
                                                 "agents": 1, "kinds": 1})

        second = self.led.add_proof(
            claim,
            {"kind": "citation",
             "body": {"source": "lab notebook p.14", "quote": "residual 8e-9",
                      "read_on": "2026-08-21"},
             "horizon_days": 90},
            agent="bo", session="thursday",
        )
        self.led.attest(second, "pass", agent="bo", session="thursday",
                        note="the line is on page 14")
        self.assertEqual(self.led.grade(claim), {"strongest": "execution",
                                                 "agents": 2, "kinds": 2})

    def test_two_agents_who_never_met_can_disagree_on_the_record(self):
        claim = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        self.led.add_relevance(claim, self.hypothesis, "refutes", "bo", "thursday")
        view = self.led.dossier(self.hypothesis, agent="bo")
        self.assertEqual(view["counts"]["disputed"], 1)
        self.assertEqual(view["counts"]["supports"], 0)
        self.assertEqual(len(view["disputed"]), 1)

    def test_a_measurement_that_cannot_be_right_surfaces_as_a_candidate(self):
        self.record({"value": 4.1, "unit": "s", "tolerance": 0.05},
                    agent="ada", session="monday", form="quantity",
                    names=("runtime",), restatement="Case C takes 4.1 s.",
                    falsifier="the last row is outside 4.1 plus or minus 0.05")
        self.record({"value": 9.4, "unit": "s", "tolerance": 0.05},
                    agent="bo", session="thursday", form="quantity",
                    names=("runtime",), restatement="Case C takes 9.4 s.",
                    falsifier="the last row is outside 9.4 plus or minus 0.05")
        candidates = self.led.dossier(self.hypothesis)["contradictions"]["candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertIn("4.1", candidates[0]["reason"])

    # -- session three, when the world has moved ---------------------------

    def test_a_passing_run_goes_stale_when_its_data_drifts(self):
        path = self.data_file(4.11)
        # Only a locator Artifact can drift. Bytes the store holds cannot.
        self.led.inline_limit = 4
        self.led.copy_limit = 8
        digest = self.led.add_file(path, agent="ada", session="monday")
        self.assertEqual(self.led.artifact_state(digest), "locator")

        claim = self.record(
            "the last iteration of run 7 takes 4.11 seconds",
            agent="ada", session="monday",
            proof={"kind": "execution",
                   "body": {"command": PASSING, "expect": {"exit_code": 0},
                            "inputs": [digest]}},
        )
        run = self.led.run(self.led.proofs_of(claim)[0]["id"], agent="ada", session="monday")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")

        path.write_text("iteration,seconds\n200,9.40\n")
        state = self.led.run_state(run["seq"])
        self.assertEqual(state["state"], "stale")
        self.assertIn("drifted", state["reason"])

    def test_a_claim_that_breaks_is_reported_and_never_retracted_by_the_store(self):
        claim = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="ada", session="monday")
        broken = self.led.add_proof(
            claim,
            {"kind": "execution",
             "body": {"command": [sys.executable, "-c", "raise SystemExit(1)"],
                      "expect": {"exit_code": 0}}},
            agent="bo", session="thursday",
        )
        self.led.run(broken, agent="bo", session="thursday")

        view = self.led.dossier(self.hypothesis, agent="bo")
        self.assertEqual(view["broken"], [])
        self.assertEqual(len(view["failed"]), 1)
        self.assertFalse(self.led.is_retracted(claim))
        self.assertEqual(len(view["supporting"]), 1)

    def test_an_agent_retracts_it_and_the_dossier_moves_on(self):
        claim = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        self.led.run(self.led.proofs_of(claim)[0]["id"], agent="ada", session="monday")
        broken = self.led.add_proof(
            claim,
            {"kind": "execution",
             "body": {"command": [sys.executable, "-c", "raise SystemExit(1)"],
                      "expect": {"exit_code": 0}}},
            agent="bo", session="thursday",
        )
        run = self.led.run(broken, agent="bo", session="thursday")
        self.led.retract(claim, "failing_run", "the extraction fails on the new data",
                         "bo", "thursday", run_seq=run["seq"])

        view = self.led.dossier(self.hypothesis, agent="bo")
        self.assertEqual(view["supporting"], [])
        self.assertEqual(view["counts"]["supports"], 1)
        self.assertIsNotNone(self.led.current_phrasing(claim))

    def test_the_work_can_be_put_down_and_picked_up_again(self):
        marker = self.root / "march.csv"
        root = self.led.status(self.hypothesis)["seq"]
        self.led.declare_status(
            self.hypothesis, "deferred", root, "ada", "monday",
            reason="waiting on the March data",
            wake_when="the March dataset lands",
            wake_check="test -f %s" % marker,
        )
        # Without `run` the check is shown, not executed, so the deferred
        # hypothesis is listed whether or not its condition holds. Running a
        # command another agent wrote into the store is asked for, not assumed.
        shown = self.led.wake_list()
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]["wake_check"], "test -f %s" % marker)

        self.assertEqual(self.led.wake_list(run=True), [])
        marker.write_text("iteration,seconds\n200,4.11\n")
        awake = self.led.wake_list(run=True)
        self.assertEqual(len(awake), 1)
        self.assertEqual(awake[0]["hypothesis"], self.hypothesis)

    # -- the whole story ---------------------------------------------------

    def test_entry_stays_readable_after_every_session(self):
        """Whatever happened, a cold Agent gets one bounded page it can act on."""
        first = self.record("the residual falls below 1e-8 by iteration 200",
                            agent="ada", session="monday")
        self.led.run(self.led.proofs_of(first)[0]["id"], agent="ada", session="monday")
        for index in range(30):
            self.record("probe %d leaves the residual above 1e-8" % index,
                        agent="bo", session="thursday", direction="refutes")
        self.led.add_relevance(first, self.hypothesis, "refutes", "bo", "thursday")

        view = self.led.dossier(self.hypothesis, cap=5, agent="cass")
        for section in ("supporting", "refuting", "disputed", "unproven", "broken", "stale"):
            self.assertLessEqual(len(view[section]), 5, section)
        self.assertEqual(view["counts"]["refutes"], 30)
        self.assertEqual(view["counts"]["disputed"], 1)
        self.assertIsNotNone(view["readback_due"])
        self.assertLess(len(json.dumps(view, default=str)), 20000)


if __name__ == "__main__":
    unittest.main()
