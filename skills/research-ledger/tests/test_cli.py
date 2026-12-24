"""Stage 5: the command line, driven the way an Agent drives it."""

from __future__ import annotations

import json
import os
import sqlite3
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

    def record(self, hypothesis, body="the residual falls below 1e-8 by iteration 200",
               command=None):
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
                {"command": command or [sys.executable, "-c", "print('ok')"],
                 "expect": {"exit_code": 0}}
            ),
            "--token", token,
        )


class Walkthrough(CliCase):
    def test_a_missing_ledger_says_how_to_start_one(self):
        self.db = self.db.with_name("absent.db")
        refusal = self.ledger("list", expect=1)
        self.assertEqual(refusal["refused"], "ledger")
        self.assertIn("init", refusal["error"])
        self.assertFalse(self.db.exists())

    def test_a_readback_can_say_a_claim_is_usable(self):
        claim = self.record(self.hypothesis())["claim"]
        self.ledger("readback", claim, "--unusable", "--note", "which case is C?")
        self.ledger("readback", claim, "--usable")
        with sqlite3.connect(self.db) as connection:
            usable = [row[0] for row in connection.execute("SELECT usable FROM readbacks ORDER BY seq")]
        self.assertEqual(usable, [0, 1])

    def test_a_readback_cannot_be_both_usable_and_unusable(self):
        claim = self.record(self.hypothesis())["claim"]
        refusal = self.ledger("readback", claim, "--usable", "--unusable", expect=2)
        self.assertEqual(refusal["refused"], "structure")

    def test_a_new_ledger_starts_empty(self):
        hypothesis = self.hypothesis()
        view = self.ledger("dossier", hypothesis)
        self.assertEqual(view["counts"]["supports"], 0)
        self.assertEqual(view["declared_state"], "open")

    def test_a_claim_can_be_written_and_proved(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        run = self.ledger("run", "--trusted-local", written["proofs"][0]["id"])["run"]
        self.assertEqual(run["verdict"], "pass")
        self.assertEqual(run["how"], "executed")

    def test_the_dossier_reports_the_claim(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        self.ledger("run", "--trusted-local", written["proofs"][0]["id"])
        view = self.ledger("dossier", hypothesis, "--cap", "5")
        self.assertEqual(len(view["supporting"]), 1)
        self.assertEqual(view["supporting"][0]["grade"]["strongest"], "execution")

    def test_every_command_prints_json(self):
        hypothesis = self.hypothesis()
        self.assertIn("token", self.ledger("search", "anything"))
        self.assertIn("wake", self.ledger("wake"))
        self.assertIn("status", self.ledger("status", hypothesis))


class StructuredRefusals(CliCase):
    def test_bad_arguments_and_bad_claim_files_are_structured(self):
        broken = Path(self.dir.name) / "broken.json"
        broken.write_text("[null]")
        cases = [
            ("record",),
            ("hypothesis", "--unknown"),
            ("record", "--from", broken),
            ("record", "--from", broken.with_suffix(".missing")),
            ("hypothesis", "--statement", " ", "--falsifier", "otherwise"),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(self.ledger(*args, expect=2)["refused"], "structure")
        self.assertEqual(self.ledger("list")["total"], 0)

    def test_reads_need_no_identity_and_mutations_reject_missing_identity(self):
        env = dict(os.environ)
        env.pop("LEDGER_AGENT", None)
        env.pop("LEDGER_SESSION", None)
        command = [sys.executable, "-m", "ledger", "--db", str(self.db)]

        def run(*args, expect):
            result = subprocess.run(command + list(args), cwd=ROOT, env=env, capture_output=True)
            self.assertEqual(result.returncode, expect, result.stderr)
            return json.loads(result.stdout)

        args = ("hypothesis", "--statement", "a claim", "--falsifier", "an outcome")
        self.assertEqual(run(*args, expect=2)["refused"], "structure")
        self.assertEqual(
            run("--agent", "a", "--session", " ", *args, expect=2)["refused"], "structure"
        )
        self.assertEqual(run("list", expect=0)["total"], 0)

    def test_unknown_hypotheses_and_invalid_database_are_structured(self):
        for command in ("dossier", "status"):
            self.assertEqual(self.ledger(command, "h_missing", expect=3)["refused"], "state")
        path = Path(self.dir.name) / "invalid.db"
        path.write_text("invalid database contents")
        result = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(path), "list"],
            cwd=ROOT, capture_output=True,
        )
        self.assertEqual(result.returncode, 4)
        self.assertEqual(json.loads(result.stdout)["refused"], "schema")


class ObserveThroughTheCli(CliCase):
    def test_one_call_writes_a_proved_claim(self):
        hypothesis = self.hypothesis()
        token = self.ledger("search", "residual")["token"]
        claim = {
            "form": "prose",
            "body": "the residual falls below 1e-8 by iteration 200",
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": ["solver-a"],
            "hypothesis": hypothesis,
            "direction": "supports",
            "proof_kind": "execution",
            "proof_body": {"command": [sys.executable, "-c", "print('ok')"],
                           "expect": {"exit_code": 0}},
            "token": token,
        }
        path = Path(self.dir.name) / "claim.json"
        path.write_text(json.dumps(claim))
        preview = self.ledger("observe", "--from", str(path))
        self.assertEqual(preview["execution"]["draft"]["body"], claim["body"])
        self.assertEqual(self.ledger("dossier", hypothesis)["counts"]["supports"], 0)
        answer = self.ledger("observe", "--approve-local", preview["approval"], "--from", str(path))
        self.assertEqual(answer["run"]["verdict"], "pass")
        self.assertTrue(answer["claim"].startswith("c_"))

    def test_a_refused_claim_exits_non_zero(self):
        hypothesis = self.hypothesis()
        token = self.ledger("search", "residual")["token"]
        claim = {
            "form": "prose",
            "body": "the residual falls below 1e-8",
            "falsifier": "   ",
            "names": ["solver-a"],
            "hypothesis": hypothesis,
            "direction": "supports",
            "proof_kind": "execution",
            "proof_body": {"command": ["true"], "expect": {"exit_code": 0}},
            "token": token,
        }
        path = Path(self.dir.name) / "claim.json"
        path.write_text(json.dumps(claim))
        answer = self.ledger("observe", "--trusted-local", "--from", str(path), expect=2)
        self.assertIn("falsifier", answer["error"])


class BatchThroughTheCli(CliCase):
    def claims(self, hypothesis, count=3, spoil=None):
        made = []
        for index in range(count):
            claim = {
                "form": "prose",
                "body": "observation number %d holds on case C" % index,
                "falsifier": "observation number %d fails on case C" % index,
                "names": ["solver-a"],
                "hypothesis": hypothesis,
                "direction": "supports",
                "proof_kind": "execution",
                "proof_body": {"command": ["true"], "expect": {"exit_code": 0}},
                "token": self.ledger("search", f"observation number {index}")["token"],
            }
            made.append(claim)
        if spoil is not None:
            made[spoil]["falsifier"] = "   "
        return made

    def write(self, claims):
        path = Path(self.dir.name) / "claims.json"
        path.write_text(json.dumps(claims))
        return str(path)

    def test_a_list_writes_every_claim(self):
        path = self.write(self.claims(self.hypothesis()))
        answer = self.ledger("record", "--from", path)
        self.assertEqual(len(answer["claims"]), 3)
        replay = self.ledger("record", "--from", path)
        self.assertEqual(replay, answer)
        self.assertEqual(len(self.ledger("show", answer["claims"][0])["assertions"]), 1)

    def test_one_bad_claim_writes_nothing(self):
        path = self.write(self.claims(self.hypothesis(), spoil=1))
        self.ledger("record", "--from", path, expect=2)
        self.assertEqual(self.ledger("list")["hypotheses"][0]["supports"], 0)

    def test_a_single_claim_object_still_works(self):
        path = self.write(self.claims(self.hypothesis(), count=1)[0])
        answer = self.ledger("record", "--from", path)
        self.assertTrue(answer["claim"].startswith("c_"))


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


class ExecutionReview(CliCase):
    def test_preview_does_not_run_and_approval_binds_cwd_and_command_file(self):
        project = Path(self.dir.name)
        marker = project / "executed"
        script = project / "proof.py"
        script.write_text("from pathlib import Path\nPath(%r).touch()\n" % str(marker))
        record = self.record(self.hypothesis(), command=[sys.executable, str(script)])
        proof = record["proofs"][0]["id"]
        approval = self.ledger("run", proof)["approval"]
        self.assertFalse(marker.exists())
        self.ledger("run", proof, "--cwd", ROOT, "--approve-local", approval, expect=3)
        script.write_text(script.read_text() + "\n# changed\n")
        self.ledger("run", proof, "--approve-local", approval, expect=3)
        self.assertFalse(marker.exists())
        current = self.ledger("run", proof)["approval"]
        result = self.ledger("run", proof, "--approve-local", current)
        self.assertEqual(result["run"]["verdict"], "pass")
        self.assertTrue(marker.exists())


class Retraction(CliCase):
    """--run on retract once collided with the subcommand dispatch key, so every
    retraction died binding a function object into the run_seq column."""

    def test_a_withdrawn_claim_is_retracted(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        answer = self.ledger(
            "retract", written["claim"],
            "--because", "withdrawn",
            "--reason", "the case it measured was the wrong one",
        )
        self.assertEqual(answer["retraction"], 1)

    def test_a_retraction_can_cite_a_failing_run(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis, command=[sys.executable, "-c", "raise SystemExit(1)"])
        run = self.ledger("run", "--trusted-local", written["proofs"][0]["id"])["run"]
        self.assertEqual(run["verdict"], "fail")
        answer = self.ledger(
            "retract", written["claim"],
            "--because", "failing_run",
            "--run", run["seq"],
            "--reason", "the proof this claim rested on does not pass",
        )
        self.assertEqual(answer["retraction"], 1)

    def test_a_retraction_cannot_cite_a_passing_run(self):
        written = self.record(self.hypothesis())
        run = self.ledger("run", "--trusted-local", written["proofs"][0]["id"])["run"]
        refused = self.ledger(
            "retract", written["claim"], "--because", "failing_run",
            "--run", run["seq"], "--reason", "a purported failure", expect=3,
        )
        self.assertIn("must have failed", refused["error"])
        self.assertEqual(self.ledger("show", written["claim"])["state"], "current")

    def test_a_retraction_citing_a_run_that_is_not_there_is_refused(self):
        hypothesis = self.hypothesis()
        written = self.record(hypothesis)
        answer = self.ledger(
            "retract", written["claim"],
            "--because", "failing_run",
            "--run", "9999",
            "--reason", "points at nothing",
            expect=3,
        )
        self.assertIn("no run", answer["error"])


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
