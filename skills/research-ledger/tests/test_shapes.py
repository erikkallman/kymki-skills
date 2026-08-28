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
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.db"
        self.ledger("init")

    def tearDown(self):
        self.dir.cleanup()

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

        seen.append(("run", self.ledger("run", proof)))
        seen.append(("grade", self.ledger("grade", claim)))
        seen.append(("dossier", self.ledger("dossier", hid)))
        seen.append(("wake", self.ledger("wake")))
        seen.append(("readback", self.ledger("readback", claim, "--note", "clear")))

        state = self.ledger("status", hid)["status"]["seq"]
        seen.append(("status write", self.ledger(
            "status", hid, "--set", "supported", "--parent", state,
            "--reason", "the run passed",
        )))
        return seen

    # -- the rule ----------------------------------------------------------

    def test_no_key_carries_two_kinds_of_value(self):
        kinds = defaultdict(set)
        where = defaultdict(set)
        for command, output in self.walk():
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
        for command, output in self.walk():
            if "hypothesis" in output:
                self.assertIsInstance(
                    output["hypothesis"], str,
                    "%s put something other than an id under hypothesis" % command,
                )

    def test_status_is_always_a_row(self):
        for command, output in self.walk():
            if "status" in output:
                self.assertIsInstance(
                    output["status"], dict,
                    "%s put something other than a status row under status" % command,
                )
                self.assertIn("seq", output["status"])

    def test_a_state_is_always_a_bare_word(self):
        # `state` is the word for a lifecycle position, so it never holds a row.
        for command, output in self.walk():
            for key, value in output.items():
                if key.endswith("_state") or key == "state":
                    self.assertIsInstance(
                        value, str,
                        "%s put a %s under %s" % (command, kind_of(value), key),
                    )

    def test_nothing_is_returned_bare(self):
        for command, output in self.walk():
            self.assertIsInstance(
                output, dict,
                "%s returned a bare value; a caller would have to know which "
                "command it ran to read it" % command,
            )


if __name__ == "__main__":
    unittest.main()
