"""Stage 5: the command line, driven the way an Agent drives it."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CliCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.db"
        self.ledger("init")

    def tearDown(self):
        self.dir.cleanup()

    def ledger(self, *args, expect: int = 0):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db),
             "--agent", "agent-1", "--session", "s1"] + [str(part) for part in args],
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(
            finished.returncode, expect,
            "%s\n%s" % (finished.stdout.decode(), finished.stderr.decode()),
        )
        return json.loads(finished.stdout.decode())

    def hypothesis(self):
        return self.ledger(
            "hypothesis",
            "--statement", "solver A beats solver B on case C",
            "--falsifier", "solver B finishes case C in less wall time",
        )["hypothesis"]

    def record(self, hypothesis, body="the residual falls below 1e-8 by iteration 200"):
        token = self.ledger("search", body)["token"]
        return self.ledger(
            "record",
            "--form", "prose",
            "--body", body,
            "--falsifier", "the residual is above 1e-8 at iteration 200",
            "--name", "solver-a",
            "--hypothesis", hypothesis,
            "--direction", "supports",
            "--proof-kind", "execution",
            "--proof-body", json.dumps(
                {"command": [sys.executable, "-c", "print('ok')"],
                 "expect": {"exit_code": 0}}
            ),
            "--token", token,
        )


class Walkthrough(CliCase):
    def test_a_new_ledger_starts_empty(self):
        hypothesis = self.hypothesis()
        view = self.ledger("dossier", hypothesis)
        self.assertEqual(view["counts"]["supports"], 0)
        self.assertEqual(view["declared_state"], "open")

    def test_a_claim_can_be_written_and_proved(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        run = self.ledger("run", written["proofs"][0]["id"])["run"]
        self.assertEqual(run["verdict"], "pass")
        self.assertEqual(run["how"], "executed")

    def test_the_dossier_reports_the_claim(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        self.ledger("run", written["proofs"][0]["id"])
        view = self.ledger("dossier", hypothesis, "--cap", "5")
        self.assertEqual(len(view["supporting"]), 1)
        self.assertEqual(view["supporting"][0]["grade"]["strongest"], "execution")

    def test_every_command_prints_json(self):
        hypothesis = self.hypothesis()
        self.assertIn("token", self.ledger("search", "anything"))
        self.assertIn("wake", self.ledger("wake"))
        self.assertIn("status", self.ledger("status", hypothesis))


class Refusals(CliCase):
    def test_writing_without_a_search_is_refused(self):
        hypothesis = self.hypothesis()
        answer = self.ledger(
            "record",
            "--form", "prose",
            "--body", "the residual falls below 1e-8",
            "--falsifier", "it does not",
            "--name", "solver-a",
            "--hypothesis", hypothesis,
            "--direction", "supports",
            "--proof-kind", "execution",
            "--proof-body", json.dumps({"command": ["true"], "expect": {"exit_code": 0}}),
            "--token", "t_invented",
            expect=3,
        )
        self.assertIn("search before you write", answer["error"])

    def test_a_claim_without_a_falsifier_is_refused(self):
        hypothesis = self.hypothesis()
        token = self.ledger("search", "anything")["token"]
        answer = self.ledger(
            "record",
            "--form", "prose",
            "--body", "the residual falls below 1e-8",
            "--falsifier", "   ",
            "--name", "solver-a",
            "--hypothesis", hypothesis,
            "--direction", "supports",
            "--proof-kind", "execution",
            "--proof-body", json.dumps({"command": ["true"], "expect": {"exit_code": 0}}),
            "--token", token,
            expect=2,
        )
        self.assertIn("falsifier", answer["error"])

    def test_attesting_an_execution_proof_is_refused(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        answer = self.ledger(
            "attest", written["proofs"][0]["id"],
            "--verdict", "pass", "--note", "looked fine",
            expect=3,
        )
        self.assertIn("run by the store", answer["error"])

    def test_opening_a_ledger_that_is_not_there_is_refused(self):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db) + ".missing",
             "--agent", "a", "--session", "s", "wake"],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(finished.returncode, 1)
        self.assertIn("no ledger", json.loads(finished.stdout.decode())["error"])


class Deferral(CliCase):
    def test_a_deferred_hypothesis_needs_a_wake_condition(self):
        hypothesis = self.hypothesis()
        answer = self.ledger("status", hypothesis, "--set", "deferred", "--reason", "waiting",
                             expect=2)
        self.assertIn("wake condition", answer["error"])

    def test_a_deferred_hypothesis_wakes_when_its_check_passes(self):
        hypothesis = self.hypothesis()
        self.ledger(
            "status", hypothesis, "--set", "deferred", "--reason", "waiting",
            "--wake-when", "the dataset is published",
            "--wake-check", "%s -c \"raise SystemExit(0)\"" % sys.executable,
        )
        self.assertEqual(len(self.ledger("wake")["wake"]), 1)


if __name__ == "__main__":
    unittest.main()
