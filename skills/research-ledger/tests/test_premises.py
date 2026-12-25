"""A conclusion is no better than what it rests on. See docs/adr/0019."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger  # noqa: E402

READ = "import sys; print(open(sys.argv[1]).read())"


class PremiseCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"
        self.led = Ledger.create(self.path)
        self.hid = self.led.add_hypothesis(
            statement="solver A beats solver B", falsifier="solver B is faster",
            agent="agent-1", session="s1")
        self.reading = Path(self.dir.name) / "reading.txt"
        self.reading.write_text("9")

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def claim(self, body, proof):
        token = self.led.search(body, agent="agent-1", session="s1")["token"]
        return self.led.record(
            form="prose", body=body, falsifier="a reading that says otherwise",
            names=["solver-a"], proof=proof,
            relevance={"hypothesis": self.hid, "direction": "supports"},
            agent="agent-1", session="s1", token=token)

    def proof_of(self, claim):
        return self.led.proofs_of(claim)[-1]["id"]

    def measured(self, body="the reading is 9", path=None):
        """A finding the store can test against a file."""
        claim = self.claim(body, {"kind": "execution", "body": {
            "command": [sys.executable, "-c", READ, str(path or self.reading)],
            "expect": {"value": 9, "tolerance": 0}}})
        self.led.run(self.proof_of(claim), agent="agent-1", session="s1")
        return claim

    def attested(self, body, kind, fields, horizon=None):
        proof = {"kind": kind, "body": fields}
        if horizon is not None:
            proof["horizon_days"] = horizon
        claim = self.claim(body, proof)
        self.led.attest(self.proof_of(claim), "pass", agent="agent-1", session="s1", note="checked")
        return claim

    def concluded(self, body, *premises):
        return self.attested(body, "derivation",
                             {"premises": list(premises), "steps": "compare them"})

    def state(self, claim):
        return self.led.run_state(self.led.runs(self.proof_of(claim))[-1]["seq"])

    def assertFell(self, claim, premise):
        state = self.state(claim)
        self.assertEqual(state["state"], "stale")
        self.assertIn(premise, state["reason"])
        self.assertIsNone(self.led.grade(claim)["strongest"])


class Doubt(PremiseCase):
    def test_a_conclusion_stands_on_a_proved_premise(self):
        conclusion = self.concluded("solver A is fast enough", self.measured())
        self.assertEqual(self.led.grade(conclusion)["strongest"], "derivation")

    def test_a_conclusion_falls_when_the_evidence_of_its_premise_changes(self):
        premise = self.measured()
        conclusion = self.concluded("solver A is fast enough", premise)
        self.reading.write_text("12")
        self.assertFell(conclusion, premise)

    def test_a_conclusion_falls_when_the_proof_of_its_premise_fails(self):
        premise = self.measured()
        conclusion = self.concluded("solver A is fast enough", premise)
        self.reading.write_text("12")
        self.led.run(self.proof_of(premise), agent="agent-1", session="s1")
        self.assertFell(conclusion, premise)

    def test_a_conclusion_falls_when_its_premise_is_retracted(self):
        premise = self.measured()
        conclusion = self.concluded("solver A is fast enough", premise)
        self.led.retract(premise, because="withdrawn", reason="the rig was broken",
                         agent="agent-1", session="s1")
        self.assertFell(conclusion, premise)
        self.assertIn("retracted", self.state(conclusion)["reason"])

    def test_a_conclusion_falls_when_nobody_proved_its_premise(self):
        premise = self.claim("the reading is 9", {"kind": "execution", "body": {
            "command": ["true"], "expect": {"exit_code": 0}}})
        self.assertFell(self.concluded("solver A is fast enough", premise), premise)

    def test_a_conclusion_falls_when_its_premise_is_not_in_the_ledger(self):
        self.assertFell(self.concluded("solver A is fast enough", "c_missing"), "c_missing")

    def test_a_new_pass_restores_the_conclusion(self):
        premise = self.measured()
        conclusion = self.concluded("solver A is fast enough", premise)
        self.reading.write_text("9.0")
        self.assertFell(conclusion, premise)
        self.led.run(self.proof_of(premise), agent="agent-1", session="s1")
        self.assertEqual(self.state(conclusion)["state"], "fresh")

    def test_a_second_proof_keeps_the_premise_standing(self):
        premise = self.measured()
        conclusion = self.concluded("solver A is fast enough", premise)
        other = self.led.add_proof(premise, {"kind": "citation", "horizon_days": 90, "body": {
            "source": "log book", "quote": "it reads 9", "read_on": "2026-12-25"}},
            agent="agent-1", session="s1")
        self.led.attest(other, "pass", agent="agent-1", session="s1", note="page 4")
        self.reading.write_text("12")
        self.assertEqual(self.led.run_state(self.led.runs(self.proof_of(conclusion))[-1]["seq"])
                         ["state"], "fresh")

    def test_a_conclusion_on_a_measurement_is_aged_like_the_measurement(self):
        premise = self.attested("the gauge read 9", "measurement", {
            "procedure": "read the gauge", "observed_at": "2026-12-25T09:00:00Z"})
        conclusion = self.concluded("solver A is fast enough", premise)
        state = self.state(conclusion)
        self.assertEqual(state["state"], "aged")
        self.assertIn(premise, state["reason"])

    def test_a_chain_of_findings_falls_together(self):
        first = self.measured()
        second = self.concluded("solver A is fast enough", first)
        third = self.concluded("solver A is the one to use", second)
        self.assertEqual(self.state(third)["state"], "fresh")
        self.reading.write_text("12")
        self.assertFell(second, first)
        self.assertFell(third, second)
        dossier = self.led.dossier(self.hid)
        self.assertEqual(dossier["evidence"]["supports"], 0)
        self.assertEqual({item["claim"] for item in dossier["stale"]}, {first, second, third})

    def loop(self):
        """Two findings that rest on each other."""
        first = self.concluded("solver A is fast enough", "c_missing")
        second = self.concluded("solver A is the one to use", first)
        back = self.led.add_proof(first, {"kind": "derivation", "body": {
            "premises": [second], "steps": "the other way round"}}, agent="agent-1", session="s1")
        self.led.attest(back, "pass", agent="agent-1", session="s1", note="checked")
        return first, second

    def test_two_findings_cannot_hold_each_other_up(self):
        first, second = self.loop()
        self.assertIsNone(self.led.grade(first)["strongest"])
        self.assertIsNone(self.led.grade(second)["strongest"])

    def test_one_outside_proof_holds_a_loop_up_in_any_reading_order(self):
        first, second = self.loop()
        outside = self.led.add_proof(first, {"kind": "derivation", "body": {
            "premises": [self.measured()], "steps": "from the reading"}},
            agent="agent-1", session="s1")
        self.led.attest(outside, "pass", agent="agent-1", session="s1", note="checked")
        for order in ((first, second), (second, first)):
            memo = {}
            for claim in order:
                self.assertEqual(self.led.grade(claim, memo)["strongest"], "derivation")


class Dependents(PremiseCase):
    def show(self, thing):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.path), "show", str(thing)],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return json.loads(finished.stdout.decode())

    def dependents(self, thing):
        return {item["claim"]: item["direct"] for item in self.show(thing)["dependents"]}

    def test_a_claim_lists_what_rests_on_it(self):
        first = self.measured()
        second = self.concluded("solver A is fast enough", first)
        third = self.concluded("solver A is the one to use", second)
        self.assertEqual(self.dependents(first), {second: True, third: False})
        self.assertEqual(self.dependents(third), {})

    def test_a_dependent_says_whether_it_still_stands(self):
        first = self.measured()
        second = self.concluded("solver A is fast enough", first)
        item, = self.show(first)["dependents"]
        self.assertEqual(item, {"claim": second, "body": "solver A is fast enough",
                                "state": "current", "supported": True, "direct": True})
        self.reading.write_text("12")
        item, = self.show(first)["dependents"]
        self.assertFalse(item["supported"])

    def test_an_artifact_lists_the_claims_that_use_it(self):
        digest = self.led.add_file(self.reading, "agent-1", "s1")
        claim = self.claim("the stored reading is 9", {"kind": "execution", "body": {
            "command": ["true"], "inputs": [digest], "expect": {"exit_code": 0}}})
        above = self.concluded("solver A is fast enough", claim)
        self.assertEqual(self.dependents(digest), {claim: True, above: False})

    def test_an_artifact_lists_the_claims_whose_run_read_the_same_bytes(self):
        digest = self.led.add_file(self.reading, "agent-1", "s1")
        claim = self.measured()
        self.assertEqual(self.dependents(digest), {claim: True})

    def test_a_file_lists_the_claims_that_read_it(self):
        claim = self.measured()
        above = self.concluded("solver A is fast enough", claim)
        other = Path(self.dir.name) / "other.txt"
        other.write_text("9")
        self.measured("the other reading is 9", other)
        shown = self.show(self.reading)
        self.assertEqual(shown["kind"], "source")
        self.assertEqual(shown["source"], str(self.reading))
        self.assertEqual({item["claim"]: item["direct"] for item in shown["dependents"]},
                         {claim: True, above: False})

    def test_a_file_is_found_by_its_name_and_after_it_is_gone(self):
        claim = self.measured()
        self.reading.unlink()
        self.assertEqual(self.dependents("reading.txt"), {claim: True})

    def test_a_watched_folder_is_a_source(self):
        (Path(self.dir.name) / "src").mkdir()
        claim = self.claim("the build passes", {"kind": "execution", "body": {
            "command": ["true"], "watch": ["src"], "expect": {"exit_code": 0}}})
        self.assertEqual(self.dependents("src"), {claim: True})

    def test_a_cited_source_lists_the_claims_that_cite_it(self):
        claim = self.attested("the freeze is on 4 May", "citation", {
            "source": "memo-1 rev 2", "quote": "4 May", "read_on": "2026-12-25"}, horizon=90)
        self.attested("the launch is on 9 May", "citation", {
            "source": "memo-17 rev 2", "quote": "9 May", "read_on": "2026-12-25"}, horizon=90)
        self.assertEqual(self.dependents("memo-1"), {claim: True})

    def test_a_web_address_is_a_source(self):
        claim = self.attested("the rate is 4", "citation", {
            "source": "https://example.org/rates", "quote": "4", "read_on": "2026-12-25"}, horizon=90)
        self.assertEqual(self.dependents("https://example.org/rates"), {claim: True})

    def test_a_source_that_a_quote_only_mentions_is_not_what_the_claim_rests_on(self):
        self.attested("the freeze is on 4 May", "citation", {
            "source": "memo-20", "quote": "this replaces memo-17", "read_on": "2026-12-25"}, horizon=90)
        self.assertIn("error", self.show("memo-17"))

    def test_a_source_nobody_uses_is_refused(self):
        self.assertIn("memo-99", self.show("memo-99")["error"])


if __name__ == "__main__":
    unittest.main()
