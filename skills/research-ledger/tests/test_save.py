"""One command saves a finding, with its test or its verdict.

An agent used to search, then save, then test, in up to three commands. The
search went unread, and some findings never got their verdict. Now the store
searches inside the save, where no other agent can write in between, and one
command holds the whole finding. See docs/adr/0020.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
from threading import Barrier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger  # noqa: E402
from ledger.validate import Invalid  # noqa: E402

CITATION = {"source": "a paper", "quote": "nine volts", "read_on": "2026-12-01"}
TABLES = ("claims", "phrasings", "claim_names", "proofs", "relevances", "claim_assertions",
          "searches", "runs")


class SaveCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = self.root / "ledger.db"
        self.led = Ledger.create(self.db)
        self.hid = self.led.add_hypothesis("the reading is nine", "another reading", "a", "s")

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def cli(self, *args, expect: int = 0, agent="agent-1"):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db), "--agent", agent,
             "--session", "s1"] + [str(p) for p in args],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(finished.returncode, expect, finished.stdout + finished.stderr)
        return json.loads(finished.stdout.decode())

    def finding(self, body="the highest reading is nine volts", **fields):
        return dict({
            "hypothesis": self.hid, "direction": "supports", "form": "prose", "body": body,
            "falsifier": "a reading above nine", "names": ["probe-7"], "proof_kind": "citation",
            "proof_body": CITATION, "horizon_days": 90}, **fields)

    def command(self, body="the highest reading is nine volts", code="print(9)", **fields):
        return self.finding(body, proof_kind="execution", horizon_days=None, proof_body={
            "command": [sys.executable, "-c", code], "expect": {"value": 9, "tolerance": 0}},
            **fields)

    def save(self, finding, *flags, **how):
        path = self.root / "finding.json"
        path.write_text(json.dumps(finding))
        return self.cli("record", "--from", path, *flags, **how)

    def rows(self):
        return {table: self.led.count(table) for table in TABLES}


class TheLedgerSearches(SaveCase):
    def test_a_save_needs_no_search_first(self):
        self.assertTrue(self.save(self.finding())["claim"].startswith("c_"))

    def test_a_save_shows_the_closest_claims_and_their_state(self):
        old = self.save(self.finding("the highest reading is eight volts"))["claim"]
        near = self.save(self.finding("the highest reading is about nine volts"))["claim"]
        self.led.supersede(near, old, "a", "s", reason="newer")
        saved = self.save(self.finding())
        self.assertEqual({row["claim"]: row["state"] for row in saved["similar"]},
                         {near: "current", old: "superseded"})
        self.assertEqual({row["similar_to"] for row in saved["similar"]}, {saved["claim"]})

    def test_a_save_shows_three_and_stores_what_it_found(self):
        for number in range(5):
            self.save(self.finding("the highest reading is nine volts in run %d" % number))
        saved = self.save(self.finding())
        self.assertEqual(len(saved["similar"]), 3)
        token = self.led.claim_assertions(saved["claim"])[0]["search_token"]
        stored = self.led.connection.execute(
            "SELECT * FROM searches WHERE token = ?", (token,)).fetchone()
        self.assertEqual(stored["query"], "the highest reading is nine volts")
        self.assertEqual(len(json.loads(stored["candidates"])), 5)

    def test_a_token_still_works_and_the_ledger_searches_as_well(self):
        token = self.cli("search", "something else")["token"]
        near = self.save(self.finding("the highest reading is about nine volts"))["claim"]
        saved = self.save(self.finding(token=token))
        self.assertEqual([row["claim"] for row in saved["similar"]], [near])

    def test_of_two_agents_saving_at_once_the_later_sees_the_earlier(self):
        words = ("peak", "top", "maximum", "largest", "highest", "upper", "greatest", "extreme")
        start = Barrier(len(words), timeout=20)

        def save(word):
            ledger = Ledger.open(self.db)
            try:
                start.wait()
                return ledger.save_many([{
                    "form": "prose", "body": "the %s reading of probe seven is nine volts" % word,
                    "falsifier": "a reading above nine", "names": ["probe-7"],
                    "proof": {"kind": "citation", "body": CITATION, "horizon_days": 90},
                    "relevance": {"hypothesis": self.hid, "direction": "supports"},
                }], agent=word, session=word)[0]["claim"]
            finally:
                ledger.close()

        with ThreadPoolExecutor(len(words)) as pool:
            claims = list(pool.map(save, words))
        found = {}
        for claim in claims:
            token = self.led.claim_assertions(claim)[0]["search_token"]
            found[claim] = {row["claim"] for row in json.loads(self.led.connection.execute(
                "SELECT candidates FROM searches WHERE token = ?", (token,)).fetchone()[0])}
        missed = [pair for pair in combinations(claims, 2)
                  if pair[0] not in found[pair[1]] and pair[1] not in found[pair[0]]]
        self.assertEqual(missed, [])


class SendingItAgain(SaveCase):
    def test_the_same_save_twice_leaves_the_rows_of_one(self):
        self.save(self.finding("the highest reading is eight volts"))
        finding = self.finding(verdict="pass", note="read page 4")
        first = self.save(finding)
        rows = self.rows()
        self.assertEqual(self.save(finding), first)
        self.assertEqual(self.rows(), rows)

    def test_a_batch_sent_twice_answers_the_same(self):
        batch = [self.finding("the reading of run %d is nine" % n, verdict="pass", note="read it")
                 for n in range(3)]
        first, rows = self.save(batch), self.rows()
        self.assertEqual(self.save(batch), first)
        self.assertEqual(self.rows(), rows)

    def test_a_verdict_sent_later_is_not_lost(self):
        claim = self.save(self.finding())["claim"]
        saved = self.save(self.finding(verdict="pass", note="read page 4"))
        self.assertEqual((saved["claim"], saved["run"]["verdict"]), (claim, "pass"))

    def test_a_changed_falsifier_is_refused_and_not_skipped(self):
        self.save(self.finding())
        self.assertIn("falsifier",
                      self.save(self.finding(falsifier="other"), expect=2)["error"])

    def test_two_agents_with_one_finding_are_one_claim_with_two_authors(self):
        claims = {self.save(self.finding(), agent=name)["claim"] for name in ("ada", "bo")}
        self.assertEqual(len(claims), 1)
        self.assertEqual({row["recorded_by"] for row in self.led.claim_assertions(claims.pop())},
                         {"ada", "bo"})


class SavingWithAVerdict(SaveCase):
    def test_a_citation_and_its_verdict_are_one_save(self):
        saved = self.save(self.finding(verdict="pass", note="read page 4"))
        self.assertEqual((saved["run"]["how"], saved["run"]["verdict"], saved["run"]["note"]),
                         ("attested", "pass", "read page 4"))
        self.assertEqual(saved["unattested_proofs"], [])
        self.assertEqual(self.cli("show", self.hid)["evidence"]["supports"], 1)

    def test_without_a_verdict_it_says_that_nobody_attested_it(self):
        saved = self.save(self.finding())
        self.assertEqual(saved["unattested_proofs"], [saved["proofs"][0]["id"]])

    def test_the_verdict_of_a_command_is_refused(self):
        # The line this store rests on, ADR 0007.
        refused = self.save(self.command(verdict="pass", note="trust me"), expect=2)
        self.assertIn("run by the store", refused["error"])
        self.save(self.command(verdict="pass", note="trust me"), "--trusted-local", expect=2)
        self.assertEqual(self.led.count("claims"), 0)

    def test_a_verdict_needs_a_note_and_a_note_a_verdict(self):
        self.assertIn("reason", self.save(self.finding(verdict="pass"), expect=2)["error"])
        self.assertIn("verdict", self.save(self.finding(note="read it"), expect=2)["error"])
        self.assertIn("maybe", self.save(self.finding(verdict="maybe", note="x"), expect=2)["error"])
        self.assertEqual(self.led.count("claims"), 0)

    def test_a_batch_carries_verdicts(self):
        saved = self.save([self.finding("run one is nine", verdict="pass", note="read it"),
                           self.finding("run two is nine")])
        self.assertEqual([row["verdict"] for row in saved["runs"]], ["pass"])
        self.assertEqual(len(saved["unattested_proofs"]), 1)


class SavingAndRunning(SaveCase):
    def test_run_shows_the_command_first_and_saves_nothing(self):
        near = self.save(self.finding("the highest reading is about nine volts"))["claim"]
        rows = self.rows()
        preview = self.save(self.command(), "--run")
        self.assertIn("command", json.dumps(preview["execution"]))
        self.assertEqual([row["claim"] for row in preview["similar"]], [near])
        self.assertEqual(self.rows(), rows)

        saved = self.save(self.command(), "--run", "--approve-local", preview["approval"])
        self.assertEqual((saved["run"]["how"], saved["run"]["verdict"]), ("executed", "pass"))
        self.assertEqual(saved["unrun_proofs"], [])

    def test_a_trusted_caller_runs_it_at_once(self):
        saved = self.save(self.command(), "--trusted-local", "--cwd", self.root)
        self.assertEqual(saved["run"]["verdict"], "pass")

    def test_without_run_it_says_that_nobody_tested_it(self):
        saved = self.save(self.command())
        self.assertEqual(saved["unrun_proofs"], [saved["proofs"][0]["id"]])
        self.assertNotIn("run", saved)

    def test_a_flag_that_would_do_nothing_is_refused(self):
        self.save(self.command(), "--cwd", self.root, expect=2)
        self.save([self.command()], "--trusted-local", expect=2)
        self.save(self.finding(), "--trusted-local", expect=2)
        self.assertEqual(self.led.count("claims"), 0)

    def test_observe_stores_what_record_stores(self):
        path = self.root / "finding.json"
        path.write_text(json.dumps(self.command()))
        seen = self.cli("observe", "--from", path, "--trusted-local")
        self.assertEqual({"claim", "proof", "run", "similar"}, set(seen))
        rows = self.rows()
        saved = self.save(self.command(), "--trusted-local")
        self.assertEqual(saved["claim"], seen["claim"])
        self.assertEqual({k: v for k, v in self.rows().items() if k != "runs"},
                         {k: v for k, v in rows.items() if k != "runs"})


if __name__ == "__main__":
    unittest.main()
