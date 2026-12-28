"""Finding your way in, writing without pain, and not running strangers' code.

Three problems found by using the store for a real session.

A returning agent could not learn a hypothesis id. `dossier` needs one, `wake`
shows only deferred hypotheses whose check passes, and nothing listed the rest.
So a session could not see what had already been refuted, and would ask it
again.

`record` took nine required flags. One typo refused all nine and you retyped
them. The skill asks for a claim every time you make one, and that friction was
working against its own instruction.

`wake` executed the shell command of every deferred hypothesis, automatically.
The store is built for several agents writing to one file, so those strings are
written by somebody else.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger  # noqa: E402


class EntryCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db = self.root / "ledger.db"
        self.cli("init")

    def tearDown(self):
        self.dir.cleanup()

    def cli(self, *args, expect: int = 0):
        finished = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db),
             "--agent", "agent-1", "--session", "s1"] + [str(p) for p in args],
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


class Listing(EntryCase):
    def test_a_cold_agent_can_find_every_hypothesis(self):
        first = self.hypothesis("the first question")
        second = self.hypothesis("the second question")

        listed = self.cli("list")
        self.assertEqual(listed["total"], 2)
        self.assertEqual(
            {row["hypothesis"] for row in listed["hypotheses"]}, {first, second}
        )

    def test_a_settled_hypothesis_is_still_listed(self):
        # This is the point. `queue` shows only the unsettled, so without this
        # a later session cannot see what was refuted and asks it again.
        hid = self.hypothesis("this one gets refuted")
        seq = self.cli("status", hid)["status"]["seq"]
        refused = self.cli("status", hid, "--set", "refuted", "--parent", seq,
                           "--reason", "the search found a counterexample", expect=3)
        self.assertIn("qualifying evidence reads open", refused["error"])
        token = self.cli("search", "the counterexample finishes first")["token"]
        written = self.cli(
            "record", "--form", "prose", "--body", "solver B finishes first",
            "--falsifier", "solver A finishes first", "--name", "solver-b",
            "--hypothesis", hid, "--direction", "refutes", "--token", token,
            "--proof-kind", "execution", "--proof-body",
            json.dumps({"command": [sys.executable, "-c", "pass"], "expect": {"exit_code": 0}}),
        )
        self.cli("run", "--trusted-local", written["proofs"][0]["id"])
        self.cli("status", hid, "--set", "refuted", "--parent", seq,
                 "--reason", "the search found a counterexample")

        rows = self.cli("list")["hypotheses"]
        self.assertEqual([row["state"] for row in rows], ["refuted"])

    def test_the_listing_says_how_much_bears_on_each(self):
        hid = self.hypothesis()
        token = self.cli("search", "the residual falls below 1e-8")["token"]
        self.cli(
            "record", "--form", "prose",
            "--body", "the residual falls below 1e-8 by iteration 200",
            "--falsifier", "the residual is above 1e-8 at iteration 200",
            "--name", "solver-a", "--hypothesis", hid, "--direction", "supports",
            "--proof-kind", "citation",
            "--proof-body", json.dumps(
                {"source": "a paper", "quote": "a line", "read_on": "2026-08-29"}),
            "--horizon-days", "90",
            "--token", token,
        )
        row = self.cli("list")["hypotheses"][0]
        self.assertEqual(row["supports"], 1)
        self.assertEqual(row["refutes"], 0)


class ListTellsTheTruth(EntryCase):
    """`list` returned 50 rows and called 50 the total, holding 61.

    An agent that trusts the total believes it has seen the whole store, which
    is the one thing this command exists to give it.
    """

    def many(self, count):
        """Written through the store, because 61 CLI calls is a slow test."""
        sys.path.insert(0, str(ROOT))
        from ledger.store import Ledger

        led = Ledger.open(self.db)
        try:
            for index in range(count):
                led.add_hypothesis(
                    "hypothesis number %d is under test" % index,
                    "it fails on the stated case", "agent-1", "s1",
                )
        finally:
            led.close()

    def test_the_total_counts_the_store_and_not_the_page(self):
        self.many(61)
        answer = self.cli("list")
        self.assertEqual(answer["total"], 61)
        self.assertEqual(len(answer["hypotheses"]), 50)

    def test_an_offset_returns_the_rest(self):
        self.many(61)
        answer = self.cli("list", "--offset", "50")
        self.assertEqual(len(answer["hypotheses"]), 11)
        self.assertEqual(answer["total"], 61)

    def test_the_pages_do_not_overlap(self):
        self.many(61)
        first = [row["hypothesis"] for row in self.cli("list")["hypotheses"]]
        second = [row["hypothesis"] for row in self.cli("list", "--offset", "50")["hypotheses"]]
        self.assertEqual(len(set(first) & set(second)), 0)
        self.assertEqual(len(set(first) | set(second)), 61)

    def test_an_offset_past_the_end_still_reports_the_truth(self):
        self.many(61)
        answer = self.cli("list", "--offset", "500")
        self.assertEqual(answer["hypotheses"], [])
        self.assertEqual(answer["total"], 61)

    def test_a_small_store_reports_its_own_size(self):
        self.hypothesis()
        answer = self.cli("list")
        self.assertEqual(answer["total"], 1)
        self.assertEqual(len(answer["hypotheses"]), 1)

    def test_a_cap_below_one_is_refused(self):
        self.hypothesis()
        self.cli("list", "--cap", "0", expect=3)

    def test_a_negative_offset_is_refused(self):
        self.hypothesis()
        self.cli("list", "--offset", "-1", expect=3)


class RecordFromFile(EntryCase):
    def claim_file(self, token, **overrides):
        fields = {
            "form": "prose",
            "body": "the residual falls below 1e-8 by iteration 200",
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": ["solver-a"],
            "hypothesis": self.hid,
            "direction": "supports",
            "proof_kind": "citation",
            "proof_body": {"source": "a paper", "quote": "a line",
                           "read_on": "2026-08-29"},
            "horizon_days": 90,
            "token": token,
        }
        fields.update(overrides)
        path = self.root / "claim.json"
        path.write_text(json.dumps(fields))
        return path

    def setUp(self):
        super().setUp()
        self.hid = self.hypothesis()

    def test_a_claim_can_be_written_from_a_file(self):
        token = self.cli("search", "the residual falls below 1e-8")["token"]
        written = self.cli("record", "--from", str(self.claim_file(token)))
        self.assertTrue(written["claim"].startswith("c_"))
        self.assertEqual(len(written["proofs"]), 1)

    def test_a_file_missing_a_field_is_refused_by_name(self):
        token = self.cli("search", "the residual falls below 1e-8")["token"]
        path = self.claim_file(token)
        fields = json.loads(path.read_text())
        del fields["falsifier"]
        path.write_text(json.dumps(fields))

        refused = self.cli("record", "--from", str(path), expect=2)
        self.assertIn("falsifier", refused["error"])

    def test_a_field_the_command_does_not_know_is_refused(self):
        # A typo in a key would otherwise be dropped in silence, and the claim
        # would be written without the thing you meant to say.
        token = self.cli("search", "the residual falls below 1e-8")["token"]
        path = self.claim_file(token, falisfier="typed the key wrong")
        refused = self.cli("record", "--from", str(path), expect=2)
        self.assertIn("falisfier", refused["error"])


class WakeExecution(EntryCase):
    def defer(self, check):
        hid = self.hypothesis("this one waits")
        seq = self.cli("status", hid)["status"]["seq"]
        self.cli("status", hid, "--set", "deferred", "--parent", seq,
                 "--reason", "waiting", "--wake-when", "the file appears",
                 "--wake-check", check)
        return hid

    def test_wake_does_not_run_the_check_unless_asked(self):
        stamp = self.root / "it-ran"
        self.defer("touch %s" % stamp)

        shown = self.cli("wake")
        self.assertFalse(shown["ran_checks"])
        self.assertFalse(stamp.exists(), "wake executed a check nobody asked it to run")
        self.assertEqual(len(shown["wake"]), 1)

    def test_wake_shows_the_command_and_who_wrote_it(self):
        self.defer("test -f /nowhere")
        entry = self.cli("wake")["wake"][0]
        self.assertEqual(entry["wake_check"], "test -f /nowhere")
        self.assertEqual(entry["deferred_by"], "agent-1")

    def test_wake_run_executes_and_filters(self):
        stamp = self.root / "it-ran"
        self.defer("touch %s" % stamp)

        woken = self.cli("wake", "--run", "--trusted-local")
        self.assertTrue(woken["ran_checks"])
        self.assertTrue(stamp.exists())
        self.assertEqual(len(woken["wake"]), 1)

    def test_wake_run_hides_the_ones_still_asleep(self):
        self.defer("test -f /nowhere")
        self.assertEqual(self.cli("wake", "--run", "--trusted-local")["wake"], [])

    def test_wake_approval_runs_only_the_reviewed_check(self):
        first = self.root / "first"
        second = self.root / "second"
        def command(marker):
            return "%s -c %s" % (
                shlex.quote(sys.executable),
                shlex.quote("from pathlib import Path; Path(%r).touch()" % str(marker)),
            )
        self.defer(command(first))
        self.cli("status", self.hypothesis("a second condition"), "--set", "deferred",
                 "--reason", "waiting", "--wake-when", "second marker",
                 "--wake-check", command(second))
        entries = self.cli("wake")["wake"]
        self.assertFalse(first.exists() or second.exists())
        self.cli("wake", "--run", expect=2)
        self.cli("wake", "--run", "--approve-local", "unmatched", expect=3)
        self.assertFalse(first.exists() or second.exists())
        self.cli("wake", "--run", "--approve-local", entries[0]["approval"])
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())

    def refuse(self, check):
        hid = self.hypothesis("this one waits for %s" % check)
        return self.cli("status", hid, "--set", "deferred", "--reason", "waiting",
                        "--wake-when", "later", "--wake-check", check, expect=2)["error"]

    def test_a_check_that_names_no_program_is_refused(self):
        for check in ("Ask-somebody when the data arrives", "scripts/nowhere --fast"):
            with self.subTest(check=check):
                error = self.refuse(check)
                self.assertIn(check.split()[0], error)
                self.assertIn("test -f", error)

    def test_a_check_with_shell_signs_is_refused(self):
        # The store starts one program. It would hand these signs over as words.
        for check in ("test -f a && test -f b", "test -f a; test -f b", "ls | grep x", "ls > out"):
            with self.subTest(check=check):
                self.assertIn("sh -c", self.refuse(check))

    def test_quoted_shell_signs_are_plain_text(self):
        self.defer("sh -c 'test -f a && test -f b'")
        self.defer("expr 5 '>' 3")

    def test_a_check_is_looked_up_from_the_ledger_folder(self):
        script = self.root / "ready.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        self.defer("./ready.sh")

    def test_wake_marks_a_stored_check_that_cannot_start(self):
        # Older ledgers hold these. One of them must not hide the others.
        good = self.defer("test -f /nowhere")
        bad = [self.hypothesis("waits %d" % n) for n in range(2)]
        led = Ledger.open(self.db)
        try:
            for hid, check in zip(bad, ("Ask-somebody now", "Ask the user's mother")):
                led.connection.execute(
                    "INSERT INTO hypothesis_status(hypothesis_id, parent_seq, status, reason,"
                    " wake_when, wake_check, declared_at, declared_by, session_id) "
                    "VALUES (?, ?, 'deferred', 'r', 'w', ?, '2026-01-01', 'a', 's')",
                    (hid, led.status(hid)["seq"], check))
        finally:
            led.close()
        shown = {row["hypothesis"]: row for row in self.cli("wake")["wake"]}
        self.assertNotIn("cannot_start", shown[good])
        for hid in bad:
            self.assertTrue(shown[hid]["cannot_start"])
        self.assertEqual(self.cli("wake", "--run", "--trusted-local")["wake"], [])


class ListCountsWhatStands(EntryCase):
    def test_withdrawn_and_replaced_claims_are_counted_apart(self):
        hid = self.hypothesis()
        claims = []
        for value in ("one", "two", "three"):
            token = self.cli("search", value)["token"]
            claims.append(self.cli(
                "record", "--form", "prose", "--body", "the count is %s" % value,
                "--falsifier", "another count", "--name", "count", "--hypothesis", hid,
                "--direction", "supports", "--proof-kind", "citation", "--horizon-days", "90",
                "--proof-body", json.dumps(
                    {"source": "a paper", "quote": value, "read_on": "2026-08-29"}),
                "--token", token)["claim"])
        self.cli("retract", claims[0], "--because", "withdrawn", "--reason", "misread")
        self.cli("supersede", "--claim", claims[2], "--replaces", claims[1], "--reason", "newer")
        row = self.cli("list")["hypotheses"][0]
        self.assertEqual((row["supports"], row["inactive"]), (1, 2))


class ReadFromAnotherFolder(EntryCase):
    """`--cwd .` stored paths that only made sense in the folder of the run."""

    def at(self, folder, *args):
        done = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.db), "--agent", "a", "--session", "s"]
            + [str(part) for part in args], cwd=str(folder), env=dict(os.environ, PYTHONPATH=str(ROOT)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_a_run_keeps_its_state_wherever_it_is_read(self):
        work, other = self.root / "work", self.root / "other"
        (work / "src").mkdir(parents=True)
        other.mkdir()
        (work / "data.txt").write_text("9")
        (work / "src" / "code.txt").write_text("one")
        (work / "claim.json").write_text(json.dumps({
            "form": "prose", "body": "it is 9", "falsifier": "not 9", "names": ["it"],
            "hypothesis": self.hypothesis(), "direction": "supports", "proof_kind": "execution",
            "proof_body": {"command": ["cat", "data.txt"], "watch": ["src"],
                           "expect": {"value": 9, "tolerance": 0}}}))
        run = self.at(work, "record", "--from", "claim.json", "--trusted-local", "--cwd", ".")["run"]
        for folder in (work, other):
            self.assertEqual(self.at(folder, "show", run["seq"])["state"], "fresh")
        (work / "data.txt").write_text("8")
        self.assertEqual(self.at(other, "show", run["seq"])["state"], "stale")
        (work / "data.txt").unlink()
        self.assertEqual(self.at(other, "show", run["seq"])["state"], "stale")

    def find(self, name, **execution):
        led = Ledger.open(self.db)
        self.addCleanup(led.close)
        return led._code_file(name, {"execution": execution} if execution else {})

    def test_an_older_run_from_a_subfolder_still_finds_its_files(self):
        """`--cwd sub` once stored `sub/data.txt`, with no word on where `sub` is."""
        sub = self.root / "work" / "sub"
        sub.mkdir(parents=True)
        (sub / "data.txt").write_text("9")
        self.assertEqual(self.find("sub/data.txt", cwd=str(sub)), sub / "data.txt")

    def test_a_run_that_names_no_folder_looks_beside_the_ledger(self):
        """The oldest Runs do not say where they ran."""
        (self.db.parent / "beside.txt").write_text("9")
        self.assertEqual(self.find("beside.txt"), self.db.parent / "beside.txt")
        self.assertIsNone(self.find("nowhere.txt"))


class UnrunProofs(EntryCase):
    def test_a_grade_of_zero_says_whether_a_proof_is_merely_unrun(self):
        # An execution proof nobody ran establishes nothing, so the grade is
        # zero. That reads exactly like failure. This is the difference.
        hid = self.hypothesis()
        token = self.cli("search", "the residual falls below 1e-8")["token"]
        written = self.cli(
            "record", "--form", "prose",
            "--body", "the residual falls below 1e-8 by iteration 200",
            "--falsifier", "the residual is above 1e-8 at iteration 200",
            "--name", "solver-a", "--hypothesis", hid, "--direction", "supports",
            "--proof-kind", "execution",
            "--proof-body", json.dumps(
                {"command": [sys.executable, "-c", "print('ok')"],
                 "expect": {"exit_code": 0}}),
            "--token", token,
        )
        claim = written["claim"]

        before = self.cli("grade", claim)
        self.assertEqual(before["grade"]["kinds"], 0)
        self.assertEqual(len(before["unrun_proofs"]), 1)

        self.cli("run", "--trusted-local", before["unrun_proofs"][0])

        after = self.cli("grade", claim)
        self.assertEqual(after["grade"]["strongest"], "execution")
        self.assertEqual(after["unrun_proofs"], [])


if __name__ == "__main__":
    unittest.main()
