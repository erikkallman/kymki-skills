"""One command shows the whole ledger, and one reads any single thing in it.

An agent that returned had to run `list`, `queue`, `wake` and `leases`, and then
read a question with `show`, `status` and `dossier`. Each held a part that the
others lacked. These tests hold the two promises that let the commands be
joined: nothing is lost, and reading never runs a command.
"""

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

WHO = {"agent": "agent-1", "session": "s1"}


class ReadingCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = self.root / "ledger.db"
        self.led = Ledger.create(self.db)

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def cli(self, *args, expect: int = 0):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db)] + [str(p) for p in args],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(finished.returncode, expect, finished.stdout + finished.stderr)
        return json.loads(finished.stdout.decode())

    def question(self, statement):
        return self.led.add_hypothesis(statement, "a counterexample is found", **WHO)

    def declare(self, hid, status, **more):
        return self.led.declare_status(hid, status, self.led.status(hid)["seq"],
                                       reason=more.pop("reason", "said so"), **WHO, **more)

    def defer(self, hid, check="test -f /nowhere"):
        self.declare(hid, "deferred", reason="no data yet", wake_when="the data arrives",
                     wake_check=check)

    def claim(self, hid, body, kind="citation", direction="supports"):
        proofs = {
            "citation": {"kind": "citation", "horizon_days": 90, "body": {
                "source": "a paper", "quote": body, "read_on": "2026-12-01"}},
            "execution": {"kind": "execution", "body": {
                "command": [sys.executable, "-c", "pass"], "expect": {"exit_code": 0}}},
        }
        return self.led.record(
            "prose", body, "the opposite", ["thing"], proofs[kind],
            {"hypothesis": hid, "direction": direction},
            token=self.led.search(body, **WHO)["token"], **WHO)


class Overview(ReadingCase):
    def test_each_question_appears_once_under_what_it_needs(self):
        ranked, unjudged, waiting, settled = (
            self.question("question %s" % name) for name in ("one", "two", "three", "four"))
        self.led.triage(ranked, "cheap", "decisive", "one search settles it", **WHO)
        self.led.triage(waiting, "cheap", "minor", "a short run", **WHO)
        self.defer(waiting)
        self.declare(settled, "withdrawn")

        view = self.cli("overview")
        self.assertEqual(
            {part: [row["hypothesis"] for row in view[part]]
             for part in ("next", "unjudged", "waiting", "settled")},
            {"next": [ranked], "unjudged": [unjudged], "waiting": [waiting],
             "settled": [settled]})
        self.assertEqual(view["totals"], {"next": 1, "unjudged": 1, "waiting": 1, "settled": 1})

    def test_an_order_keeps_its_reasons(self):
        hid = self.question("a cheap one")
        self.led.triage(hid, "cheap", "decisive", "one search settles it", **WHO)
        row = self.cli("overview")["next"][0]
        self.assertEqual((row["cost"], row["consequence"], row["reason"]),
                         ("cheap", "decisive", "one search settles it"))

    def test_a_waiting_question_says_what_it_waits_for(self):
        hid = self.question("a waiting one")
        self.defer(hid)
        row = self.cli("overview")["waiting"][0]
        self.assertEqual((row["wake_when"], row["deferred_because"]),
                         ("the data arrives", "no data yet"))

    def test_it_counts_the_claims_that_stand(self):
        hid = self.question("one with claims")
        first, second = self.claim(hid, "the first"), self.claim(hid, "the second")
        self.led.supersede(second, first, reason="newer", **WHO)
        row = self.cli("overview")["unjudged"][0]
        self.assertEqual((row["supports"], row["refutes"], row["inactive"]), (1, 0, 1))

    def test_it_runs_no_wake_check(self):
        stamp = self.root / "it-ran"
        self.defer(self.question("a waiting one"), "touch %s" % stamp)
        self.cli("overview")
        self.assertFalse(stamp.exists())

    def test_settled_questions_come_in_pages(self):
        for number in range(61):
            self.declare(self.question("question %d" % number), "withdrawn")
        first, second = self.cli("overview"), self.cli("overview", "--offset", "50")
        self.assertEqual((len(first["settled"]), len(second["settled"])), (50, 11))
        self.assertEqual(first["totals"]["settled"], 61)
        self.assertEqual(
            len({row["hypothesis"] for row in first["settled"] + second["settled"]}), 61)

    def test_proofs_in_progress_are_named_only_when_there_are_any(self):
        self.assertNotIn("live", self.cli("overview"))
        self.led.take_lease("proof:p_1", "agent-2", "s2", seconds=60)
        self.led.take_lease("proof:p_2", "agent-3", "s3", seconds=-60)
        view = self.cli("overview")
        self.assertEqual([row["holder"] for row in view["live"]], ["agent-2"])
        self.assertEqual([row["holder"] for row in view["abandoned"]], ["agent-3"])

    def test_a_page_below_one_is_refused(self):
        self.cli("overview", "--limit", "0", expect=3)
        self.cli("overview", "--offset", "-1", expect=3)


class ShowReadsOneThing(ReadingCase):
    def test_a_question_holds_everything_the_dossier_does(self):
        hid = self.question("one with a claim")
        self.claim(hid, "the first")
        shown, dossier = self.cli("show", hid), self.cli("dossier", hid)
        self.assertEqual({key: shown.get(key) for key in dossier}, dossier)

    def test_a_question_says_why_it_was_settled(self):
        hid = self.question("a settled one")
        self.declare(hid, "withdrawn", reason="the scope changed")
        self.assertEqual(self.cli("show", hid)["status"]["reason"], "the scope changed")

    def test_a_question_keeps_the_cap(self):
        hid = self.question("one with claims")
        for number in range(3):
            self.claim(hid, "the claim %d" % number)
        self.assertEqual(len(self.cli("show", hid, "--cap", "2")["unproven"]), 2)

    def test_a_claim_names_the_proofs_nobody_tested(self):
        hid = self.question("one with claims")
        run, attest = self.claim(hid, "by command", "execution"), self.claim(hid, "by source")
        proof = {claim: self.led.proofs_of(claim)[0]["id"] for claim in (run, attest)}
        self.assertEqual(self.cli("show", run)["unrun_proofs"], [proof[run]])
        self.assertEqual(self.cli("show", attest)["unattested_proofs"], [proof[attest]])
        self.led.attest(proof[attest], "pass", note="read it", **WHO)
        self.assertEqual(self.cli("show", attest)["unattested_proofs"], [])


class ComplaintsAreSeen(ReadingCase):
    def setUp(self):
        super().setUp()
        self.hid = self.question("one with claims")
        self.unclear = self.claim(self.hid, "it is faster")
        self.led.readback(self.unclear, False, note="faster than what?", **WHO)

    def test_the_claim_and_its_question_show_the_complaint(self):
        for identifier in (self.unclear, self.hid):
            found = self.cli("show", identifier)["complaints"]
            self.assertEqual([(row["claim"], row["note"]) for row in found],
                             [(self.unclear, "faster than what?")])

    def test_a_usable_claim_has_no_complaint(self):
        clear = self.claim(self.hid, "A is faster than B")
        self.led.readback(clear, True, **WHO)
        self.assertEqual(self.cli("show", clear)["complaints"], [])

    def test_rewording_the_claim_closes_the_complaint(self):
        parent = self.led.phrasings(self.unclear)[-1]["seq"]
        self.led.add_phrasing(self.unclear, "A is faster than B", parent, reason="unclear", **WHO)
        self.assertEqual(self.cli("show", self.hid)["complaints"], [])

    def test_a_withdrawn_claim_no_longer_needs_rewording(self):
        self.led.retract(self.unclear, "withdrawn", "wrong", **WHO)
        self.assertEqual(self.cli("show", self.hid)["complaints"], [])


if __name__ == "__main__":
    unittest.main()
