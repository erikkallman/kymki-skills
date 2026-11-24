"""Opt-in integration tests for Bubblewrap and the isolated ledger CLI."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger import isolation
from ledger.store import Ledger
from ledger.validate import Invalid


class UnsupportedRuntime(unittest.TestCase):
    def test_isolation_never_falls_back_to_local_execution(self):
        with patch.object(isolation, "BWRAP", Path("/not-installed/bwrap")):
            with self.assertRaisesRegex(Invalid, "requires Linux"):
                isolation.plan({"command": ["/usr/bin/true"]}, 5)


class RunnerContract(unittest.TestCase):
    def test_planned_inputs_are_checked_and_mounted_read_only(self):
        digest = "sha256:" + hashlib.sha256(b"allowed").hexdigest()
        plan = {"inputs": [digest], "command": ["/usr/bin/true"], "timeout_seconds": 5}

        def execute(argv, *, timeout, pass_fds, env):
            mounted = next(
                Path(argv[index + 1])
                for index in range(len(argv) - 2)
                if argv[index] == "--ro-bind" and argv[index + 2] == "/inputs"
            )
            self.assertEqual((mounted / digest).read_bytes(), b"allowed")
            self.assertIn("--unshare-all", argv)
            self.assertIn("--disable-userns", argv)
            self.assertIn("--clearenv", argv)
            self.assertEqual(timeout, 5)
            self.assertEqual(set(env), {"PATH", "LANG"})
            os.write(pass_fds[0], b'{"child-pid": 123}')
            return {"error": None, "exit_code": 0, "stderr": ""}

        with patch.object(isolation, "execute", side_effect=execute) as launch:
            with self.assertRaisesRegex(Invalid, "does not match its digest"):
                isolation.run(plan, lambda name, remaining: b"changed")
            launch.assert_not_called()
            result = isolation.run(plan, lambda name, remaining: b"allowed")
        self.assertIsNone(result["error"])


@unittest.skipUnless(os.environ.get("LEDGER_TEST_ISOLATION") == "1", "needs a Bubblewrap host")
class IsolatedProofs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "research.db"
        self.led = Ledger.create(self.path)
        self.addCleanup(self.led.close)
        self.hypothesis = self.led.add_hypothesis("the proof is isolated", "it reads host data", "a", "s")

    def proof(self, body):
        claim = self.led.record(
            "prose", "the isolated check passes", "the check exits nonzero", ["sample"],
            {"kind": "execution", "body": body},
            {"hypothesis": self.hypothesis, "direction": "supports"},
            "a", "s", self.led.search("sample", "a", "s")["token"],
        )
        return self.led.proofs_of(claim)[0]["id"]

    def cli(self, *args, expect=0, env=None):
        result = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", str(self.path), "--agent", "a",
             "--session", "s", *args], cwd=ROOT, env=env, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_reviewed_run_hides_host_files_and_env_but_reads_permitted_bytes(self):
        marker = self.path.parent / "host-only"
        marker.write_text("outside")
        artifact = self.led.add_bytes(b"fixture", "a", "s")
        script = "\n".join((
            "import os, socket",
            "from pathlib import Path",
            f"assert not Path({str(marker)!r}).exists()",
            "assert 'LEDGER_TEST_SECRET' not in os.environ",
            "assert {name for _, name in socket.if_nameindex()} == {'lo'}",
            f"source = Path('/inputs/{artifact}')",
            "assert source.read_bytes() == b'fixture'",
            "try:",
            "    source.write_bytes(b'changed')",
            "except OSError:",
            "    pass",
            "else:",
            "    raise AssertionError('input mount is writable')",
            "Path('/work/result').write_text('scratch')",
            "print('isolated')",
        ))
        proof = self.proof({
            "command": ["python3", "-c", script], "inputs": [artifact],
            "expect": {"exit_code": 0, "stdout_contains": "isolated"},
        })
        review = self.cli("run", proof, "--isolated")
        self.assertEqual(self.led.runs(proof), [])
        self.cli("run", proof, "--approve-local", review["approval"], expect=3)
        env = dict(os.environ, LEDGER_TEST_SECRET="host")
        run = self.cli("run", proof, "--approve-isolated", review["approval"], env=env)["run"]
        self.assertEqual(run["verdict"], "pass", run)
        details = self.cli("show", str(run["seq"]))
        self.assertEqual(details["execution"]["mode"], "bubblewrap")
        self.assertEqual(details["state"], "fresh")
        self.assertEqual(self.led.read_artifact(artifact), b"fixture")

    def test_runtime_failure_cannot_satisfy_an_exit_code_expectation(self):
        proof = self.proof({"command": ["/usr/bin/true"], "expect": {"exit_code": 1}})
        with patch.object(isolation, "BWRAP", Path("/usr/bin/false")):
            run = self.led.run(proof, "a", "s", isolated=True)
        self.assertEqual(run["verdict"], "error")
        self.assertIn("isolated runtime", run["note"])
