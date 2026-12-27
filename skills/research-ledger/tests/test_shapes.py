"""One key holds one kind of thing, across every command.

An agent reads this output with a parser, not with its eyes. A key that means
an id under one command and a row under another is a parser written wrong, and
it fails quietly: the caller gets a value, it is the wrong shape, and nothing
says so.

That happened. `hypothesis` was an id in most commands and a row inside the
dossier. `status` was a row from `hypothesis` and a bare word from `status
--set` and from the dossier. Three parsers were written wrong in one session
before anybody noticed.

These tests hold the rule. They walk the commands an agent actually uses,
collect every key and the kind of value under it, and refuse the combination
where one key carries two kinds.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def kind_of(value) -> str:
    """The kind a parser has to handle, not the Python type."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    if value is None:
        return "null"
    return type(value).__name__


class ShapeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One walk serves every test. They only read what it collected.
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.db = Path(cls.dir.name) / "ledger.db"
        walker = cls("walk")
        walker.ledger("init")
        cls.seen = walker.walk()

    def ledger(self, *args, expect: int = 0):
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

    def walk(self):
        """Every command an agent runs in an ordinary session, and its output.

        Top level only. A key nested inside a row belongs to that row's own
        vocabulary, and holding the whole tree to one vocabulary would forbid
        useful words rather than ambiguous ones.
        """
        seen = []

        hypothesis = self.ledger(
            "hypothesis",
            "--statement", "solver A beats solver B on case C",
            "--falsifier", "solver B finishes case C in less wall time",
        )
        seen.append(("hypothesis", hypothesis))
        hid = hypothesis["hypothesis"]

        seen.append(("status read", self.ledger("status", hid)))

        seen.append(("triage", self.ledger(
            "triage", hid, "--cost", "cheap", "--consequence", "decisive",
            "--reason", "one search settles it",
        )))
        seen.append(("queue", self.ledger("queue")))
        seen.append(("overview", self.ledger("overview")))

        body = "the residual falls below 1e-8 by iteration 200"
        search = self.ledger("search", body)
        seen.append(("search", search))

        written = self.ledger(
            "record",
            "--form", "prose", "--body", body,
            "--falsifier", "the residual is above 1e-8 at iteration 200",
            "--name", "solver-a", "--hypothesis", hid, "--direction", "supports",
            "--proof-kind", "execution",
            "--proof-body", json.dumps(
                {"command": [sys.executable, "-c", "print('ok')"],
                 "expect": {"exit_code": 0}}),
            "--token", search["token"],
        )
        seen.append(("record", written))
        claim = written["claim"]
        proof = written["proofs"][0]["id"]

        seen.append(("run", self.ledger("run", "--trusted-local", proof)))
        seen.append(("grade", self.ledger("grade", claim)))
        seen.append(("dossier", self.ledger("dossier", hid)))
        seen.append(("wake", self.ledger("wake")))
        seen.append(("readback", self.ledger("readback", claim, "--note", "clear")))

        seen.append(("show claim", self.ledger("show", claim)))
        seen.append(("show proof", self.ledger("show", proof)))
        seen.append(("show hypothesis", self.ledger("show", hid)))
        seen.append(("show run", self.ledger("show", str(
            self.ledger("run", "--trusted-local", proof)["run"]["seq"]))))
        seen.append(("leases", self.ledger("leases")))

        second = self.ledger(
            "hypothesis",
            "--statement", "the failure is numerical rather than algorithmic",
            "--falsifier", "the residual falls with a better preconditioner",
        )["hypothesis"]
        seen.append(("bears", self.ledger(
            "bears", "--claim", claim, "--hypothesis", second, "--direction", "refutes",
        )))
        seen.append(("rephrase", self.ledger(
            "rephrase", "--claim", claim, "--reason", "clearer",
            "--body", "the residual drops under 1e-8 within 200 iterations",
        )))

        other = self.ledger("search", "the residual stays above 1e-8")
        later = self.ledger(
            "record",
            "--form", "prose", "--body", "the residual stays above 1e-8 at iteration 400",
            "--falsifier", "the residual falls below 1e-8 by iteration 400",
            "--name", "solver-a", "--hypothesis", hid, "--direction", "refutes",
            "--proof-kind", "execution",
            "--proof-body", json.dumps(
                {"command": [sys.executable, "-c", "print('ok')"],
                 "expect": {"exit_code": 0}}),
            "--token", other["token"],
        )["claim"]
        seen.append(("contradict", self.ledger(
            "contradict", "--claim", claim, "--with", later,
            "--reason", "both cannot hold at iteration 400",
        )))
        seen.append(("supersede", self.ledger(
            "supersede", "--claim", later, "--replaces", claim,
            "--reason", "the longer run settles it",
        )))

        merged = self.ledger("merge", "solverA", "solver-a", "--reason", "one spelling")
        seen.append(("merge", merged))
        seen.append(("merge retract", self.ledger(
            "merge", "--retract", str(merged["merge"]), "--reason", "different solvers",
        )))

        stored = self.ledger("artifact", str(self.data_file()))
        seen.append(("artifact", stored))
        seen.append(("show artifact", self.ledger("show", stored["artifact"])))
        cited = self.ledger("search", "the rate is 4")
        self.ledger(
            "record",
            "--form", "prose", "--body", "the rate is 4", "--falsifier", "another rate",
            "--name", "rate", "--hypothesis", hid, "--direction", "neutral",
            "--proof-kind", "citation", "--horizon-days", "90",
            "--proof-body", json.dumps(
                {"source": "rates-2026", "quote": "4", "read_on": "2026-12-25"}),
            "--token", cited["token"],
        )
        seen.append(("show source", self.ledger("show", "rates-2026")))

        state = self.ledger("status", hid)["status"]["seq"]
        seen.append(("status write", self.ledger(
            "status", hid, "--set", "withdrawn", "--parent", state,
            "--reason", "the project scope changed",
        )))
        return seen

    def data_file(self):
        path = Path(self.dir.name) / "run7.csv"
        path.write_text("iteration,seconds\n200,4.11\n")
        return path

    # -- the rule ----------------------------------------------------------

    def test_no_key_carries_two_kinds_of_value(self):
        kinds = defaultdict(set)
        where = defaultdict(set)
        for command, output in self.seen:
            self.assertIsInstance(
                output, dict, "%s returned a bare value, not an object" % command
            )
            for key, value in output.items():
                kinds[key].add(kind_of(value))
                where[key].add(command)

        ambiguous = {k: sorted(v) for k, v in kinds.items() if len(v) > 1}
        self.assertEqual(
            ambiguous, {},
            "these keys carry more than one kind of value: %s" % "; ".join(
                "%s is %s across %s" % (k, " and ".join(v), ", ".join(sorted(where[k])))
                for k, v in ambiguous.items()
            ),
        )

    # -- the two that actually broke --------------------------------------

    def test_hypothesis_is_always_an_id(self):
        for command, output in self.seen:
            if "hypothesis" in output:
                self.assertIsInstance(
                    output["hypothesis"], str,
                    "%s put something other than an id under hypothesis" % command,
                )

    def test_status_is_always_a_row(self):
        for command, output in self.seen:
            if "status" in output:
                self.assertIsInstance(
                    output["status"], dict,
                    "%s put something other than a status row under status" % command,
                )
                self.assertIn("seq", output["status"])

    def test_a_state_is_always_a_bare_word(self):
        # `state` is the word for a lifecycle position, so it never holds a row.
        for command, output in self.seen:
            for key, value in output.items():
                if key.endswith("_state") or key == "state":
                    self.assertIsInstance(
                        value, str,
                        "%s put a %s under %s" % (command, kind_of(value), key),
                    )

    def test_nothing_is_returned_bare(self):
        for command, output in self.seen:
            self.assertIsInstance(
                output, dict,
                "%s returned a bare value; a caller would have to know which "
                "command it ran to read it" % command,
            )


if __name__ == "__main__":
    unittest.main()
