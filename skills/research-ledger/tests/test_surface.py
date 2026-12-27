"""Stage 17: every operation an Agent needs has a command.

Nine operations lived only in the Python package. An Agent works through a
shell, so an operation with no command is an operation it does not have.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUE = "/usr/bin/true" if Path("/usr/bin/true").exists() else "true"


class SurfaceCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.db"
        self.cli("init")
        self.hid = self.hypothesis()

    def tearDown(self):
        self.dir.cleanup()

    def cli(self, *args, expect: int = 0, agent: str = "agent-1"):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db),
             "--agent", agent, "--session", "s1"] + [str(part) for part in args],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(
            finished.returncode, expect,
            "%s\n%s" % (finished.stdout.decode(), finished.stderr.decode()),
        )
        return json.loads(finished.stdout.decode())

    def hypothesis(self, statement="solver A beats solver B on case C"):
        return self.cli("hypothesis", "--statement", statement,
                        "--falsifier", "solver B finishes first")["hypothesis"]

    def claim(self, body="the residual falls below 1e-8 by iteration 200",
              hypothesis=None, agent="agent-1", command=None):
        token = self.cli("search", body, agent=agent)["token"]
        written = {
            "form": "prose",
            "body": body,
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": ["solver-a"],
            "hypothesis": hypothesis or self.hid,
            "direction": "supports",
            "proof_kind": "execution",
            "proof_body": {"command": command or [TRUE], "expect": {"exit_code": 0}},
            "token": token,
        }
        path = Path(self.dir.name) / "claim.json"
        path.write_text(json.dumps(written))
        answer = self.cli("record", "--from", str(path), agent=agent)
        return answer["claim"], answer["proofs"][0]["id"]


class BearsOnASecondHypothesis(SurfaceCase):
    """The gap that cost the experiment a connection."""

    def test_a_claim_can_bear_on_a_second_hypothesis(self):
        claim, _ = self.claim()
        second = self.hypothesis("the failure is numerical")
        self.cli("bears", "--claim", claim, "--hypothesis", second,
                 "--direction", "refutes")
        view = self.cli("dossier", second)
        self.assertEqual(view["counts"]["refutes"], 1)

    def test_the_first_hypothesis_keeps_its_own_relevance(self):
        claim, _ = self.claim()
        second = self.hypothesis("the failure is numerical")
        self.cli("bears", "--claim", claim, "--hypothesis", second,
                 "--direction", "refutes")
        self.assertEqual(self.cli("dossier", self.hid)["counts"]["supports"], 1)

    def test_an_unknown_direction_is_refused(self):
        claim, _ = self.claim()
        self.cli("bears", "--claim", claim, "--hypothesis", self.hid,
                 "--direction", "sort-of", expect=2)

    def test_an_unknown_hypothesis_is_refused(self):
        claim, _ = self.claim()
        self.cli("bears", "--claim", claim, "--hypothesis", "h_missing",
                 "--direction", "supports", expect=3)


class Rephrase(SurfaceCase):
    def test_a_claim_can_be_reworded_without_a_second_claim(self):
        claim, _ = self.claim()
        self.cli("rephrase", "--claim", claim, "--reason", "clearer",
                 "--body", "the residual drops under 1e-8 within 200 iterations")
        shown = self.cli("show", claim)
        self.assertEqual(shown["body"],
                         "the residual drops under 1e-8 within 200 iterations")

    def test_the_earlier_wording_stays_readable(self):
        claim, _ = self.claim()
        self.cli("rephrase", "--claim", claim, "--reason", "clearer",
                 "--body", "reworded")
        self.assertEqual(len(self.cli("show", claim)["phrasings"]), 2)

    def test_rewording_an_unknown_claim_is_refused(self):
        self.cli("rephrase", "--claim", "c_missing", "--body", "x",
                 "--reason", "clearer", expect=3)


class Contradict(SurfaceCase):
    def test_two_claims_can_be_declared_in_conflict(self):
        first, _ = self.claim()
        second, _ = self.claim("the residual stays above 1e-8 at iteration 400")
        self.cli("contradict", "--claim", first, "--with", second,
                 "--reason", "both cannot hold")
        declared = self.cli("dossier", self.hid)["contradictions"]["declared"]
        self.assertEqual(len(declared), 1)

    def test_a_claim_cannot_contradict_itself(self):
        first, _ = self.claim()
        self.cli("contradict", "--claim", first, "--with", first,
                 "--reason", "nonsense", expect=3)


class Supersede(SurfaceCase):
    def test_a_claim_can_replace_an_older_one(self):
        old, _ = self.claim("the condition number is below 1e4")
        new, _ = self.claim("the condition number is below 1e3")
        self.cli("supersede", "--claim", new, "--replaces", old,
                 "--reason", "tighter bound")
        self.assertEqual(self.cli("show", old)["state"], "superseded")

    def test_the_replacement_stays_current(self):
        old, _ = self.claim("the condition number is below 1e4")
        new, _ = self.claim("the condition number is below 1e3")
        self.cli("supersede", "--claim", new, "--replaces", old,
                 "--reason", "tighter bound")
        self.assertEqual(self.cli("show", new)["state"], "current")


class Unmerge(SurfaceCase):
    def test_a_merge_can_be_undone(self):
        seq = self.cli("merge", "solverA", "solver-a", "--reason", "one spelling")["merge"]
        self.cli("merge", "--retract", str(seq), "--reason", "different solvers")
        again = self.cli("merge", "solverA", "solver-a", "--reason", "one spelling again")
        self.assertNotEqual(again["merge"], seq)

    def test_retracting_a_merge_that_is_not_there_is_refused(self):
        self.cli("merge", "--retract", "999", "--reason", "nothing there", expect=3)

    def test_retracting_needs_a_reason(self):
        seq = self.cli("merge", "solverA", "solver-a", "--reason", "one spelling")["merge"]
        self.cli("merge", "--retract", str(seq), expect=2)


class Show(SurfaceCase):
    def test_it_reads_a_claim(self):
        claim, _ = self.claim()
        shown = self.cli("show", claim)
        self.assertEqual(shown["kind"], "claim")
        self.assertEqual(shown["claim"], claim)
        self.assertEqual(shown["state"], "current")
        self.assertEqual(len(shown["proofs"]), 1)

    def test_it_reads_a_proof_and_its_command_before_anyone_runs_it(self):
        _, proof = self.claim(command=[TRUE, "--flag-that-tells-you-something"])
        shown = self.cli("show", proof)
        self.assertEqual(shown["kind"], "proof")
        self.assertIn("--flag-that-tells-you-something", json.dumps(shown["subject"]))
        self.assertEqual(shown["runs"], [])

    def test_it_reads_a_run_and_says_whether_it_still_holds(self):
        _, proof = self.claim()
        seq = self.cli("run", "--trusted-local", proof)["run"]["seq"]
        shown = self.cli("show", str(seq))
        self.assertEqual(shown["kind"], "run")
        self.assertEqual(shown["state"], "fresh")
        self.assertEqual(shown["run"]["verdict"], "pass")

    def test_it_reads_a_hypothesis(self):
        shown = self.cli("show", self.hid)
        self.assertEqual(shown["kind"], "hypothesis")
        self.assertEqual(shown["state"], "open")

    def test_it_reads_an_artifact_and_whether_it_matches_its_hash(self):
        path = Path(self.dir.name) / "data.csv"
        path.write_text("iteration,seconds\n200,4.11\n")
        digest = self.cli("artifact", str(path))["artifact"]
        shown = self.cli("show", digest)
        self.assertEqual(shown["kind"], "artifact")
        self.assertEqual(shown["state"], "inline")
        self.assertTrue(shown["matches_hash"])

    def test_it_reads_a_retracted_claim_as_retracted(self):
        claim, _ = self.claim()
        self.cli("retract", claim, "--because", "withdrawn", "--reason", "I misread it")
        self.assertEqual(self.cli("show", claim)["state"], "retracted")

    def test_an_id_it_cannot_place_is_refused(self):
        answer = self.cli("show", "banana", expect=3)
        self.assertIn("c_", answer["error"])

    def test_an_id_of_the_right_shape_that_is_not_there_is_refused(self):
        self.cli("show", "c_0000000000000000", expect=3)


class Leases(SurfaceCase):
    def test_nothing_is_held_in_a_new_store(self):
        answer = self.cli("leases")
        self.assertEqual(answer["live"], [])
        self.assertEqual(answer["abandoned"], [])

    def test_an_expired_lease_reads_as_abandoned(self):
        sys.path.insert(0, str(ROOT))
        from ledger.store import Ledger

        led = Ledger.open(self.db)
        try:
            led.take_lease("proof:p_1", "agent-that-died", "s9", seconds=-1)
        finally:
            led.close()
        answer = self.cli("leases")
        self.assertEqual(answer["live"], [])
        self.assertEqual(len(answer["abandoned"]), 1)
        self.assertEqual(answer["abandoned"][0]["holder"], "agent-that-died")

    def test_a_live_lease_reads_as_live(self):
        sys.path.insert(0, str(ROOT))
        from ledger.store import Ledger

        led = Ledger.open(self.db)
        try:
            led.take_lease("proof:p_1", "agent-at-work", "s9", seconds=600)
        finally:
            led.close()
        answer = self.cli("leases")
        self.assertEqual(len(answer["live"]), 1)
        self.assertEqual(answer["live"][0]["resource"], "proof:p_1")
        self.assertEqual(answer["abandoned"], [])



class RefusalsNameTheProblem(SurfaceCase):
    def supersede(self, claim, replaces, reason="tighter bound", expect=0):
        return self.cli("supersede", "--claim", claim, "--replaces", replaces,
                        "--reason", reason, expect=expect)

    def test_a_claim_cannot_replace_itself(self):
        claim, _ = self.claim()
        self.assertIn("itself", self.supersede(claim, claim, expect=3)["error"])

    def test_replacements_cannot_form_a_circle(self):
        # Each claim in a circle is replaced, so none of them is left standing.
        first, second, third = (self.claim("the residual is %d" % n)[0] for n in range(3))
        self.supersede(second, first)
        self.supersede(third, second)
        self.assertIn("circle", self.supersede(first, third, expect=3)["error"])
        self.assertEqual(self.cli("show", third)["state"], "current")

    def test_a_replacement_needs_a_reason(self):
        first, second = (self.claim("the residual is %d" % n)[0] for n in range(2))
        self.assertIn("reason", self.supersede(second, first, reason=" ", expect=2)["error"])

    def test_the_same_replacement_twice_is_one_row(self):
        first, second, third = (self.claim("the residual is %d" % n)[0] for n in range(3))
        seq = self.supersede(second, first)["supersession"]
        self.supersede(third, second)
        self.assertEqual(self.supersede(second, first)["supersession"], seq)

    def test_an_unknown_claim_is_named(self):
        claim, _ = self.claim()
        for command in (
            ("supersede", "--claim", claim, "--replaces", "c_nope", "--reason", "r"),
            ("supersede", "--claim", "c_nope", "--replaces", claim, "--reason", "r"),
            ("rephrase", "--claim", "c_nope", "--parent", "1", "--body", "b", "--reason", "r"),
            ("retract", "c_nope", "--because", "withdrawn", "--reason", "r"),
            ("readback", "c_nope", "--usable"),
        ):
            with self.subTest(command=command[0]):
                self.assertIn("no claim c_nope", self.cli(*command, expect=3)["error"])

    def test_search_says_whether_a_claim_still_stands(self):
        old, _ = self.claim("the residual falls below 1e-8 slowly")
        new, _ = self.claim("the residual falls below 1e-8 quickly")
        self.supersede(new, old)
        found = self.cli("search", "the residual falls below 1e-8")["candidates"]
        self.assertEqual({row["claim"]: row["state"] for row in found},
                         {old: "superseded", new: "current"})

if __name__ == "__main__":
    unittest.main()
