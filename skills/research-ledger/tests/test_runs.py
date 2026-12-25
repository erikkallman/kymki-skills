"""Stage 3: Runs, attestation, and when a verdict stops applying."""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger, LedgerError  # noqa: E402
from ledger.validate import Invalid  # noqa: E402

WORKER = ROOT / "tests" / "runner_worker.py"
SLEEP = [sys.executable, "-c", "import time; time.sleep(2)"]


class RunCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"
        self.led = Ledger.create(self.path)
        self.hid = self.led.add_hypothesis(
            statement="solver A beats solver B on case C",
            falsifier="solver B finishes case C in less wall time",
            agent="agent-1",
            session="s1",
        )

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def record(self, proof, body="the residual falls below 1e-8 by iteration 200",
               agent="agent-1", **overrides):
        token = self.led.search(body, agent=agent, session="s1")["token"]
        fields = {
            "form": "prose",
            "body": body,
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": ["solver-a"],
            "proof": proof,
            "relevance": {"hypothesis": self.hid, "direction": "supports"},
            "agent": agent,
            "session": "s1",
            "token": token,
        }
        fields.update(overrides)
        claim_id = self.led.record(**fields)
        return self.led.proofs_of(claim_id)[-1]["id"]

    def execution(self, command, expect=None, **body):
        body["command"] = command
        body["expect"] = expect or {"exit_code": 0}
        return {"kind": "execution", "body": body}


class Executing(RunCase):
    def test_a_passing_command_records_a_passing_run(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        self.assertEqual(run["how"], "executed")
        self.assertEqual(run["exit_code"], 0)

    def test_a_failing_command_records_a_failing_run(self):
        proof = self.record(self.execution([sys.executable, "-c", "raise SystemExit(2)"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "fail")
        self.assertEqual(run["exit_code"], 2)

    def test_a_hanging_command_records_an_error(self):
        proof = self.record(self.execution(SLEEP))
        run = self.led.run(proof, agent="agent-1", session="s1", timeout=1)
        self.assertEqual(run["verdict"], "error")

    def test_a_run_carries_an_environment_fingerprint(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertIsNotNone(run["environment_digest"])
        self.assertIn("python", json.loads(run["environment"]))

    def test_the_output_is_kept_as_an_artifact(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('residual 1e-9')"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertIsNotNone(run["output_digest"])
        self.assertIn(b"residual 1e-9", self.led.read_artifact(run["output_digest"]))

    def test_the_caller_cannot_state_a_verdict(self):
        parameters = inspect.signature(self.led.run).parameters
        self.assertNotIn("verdict", parameters)

    def test_two_agents_running_one_proof_record_two_runs(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        self.led.run(proof, agent="agent-1", session="s1")
        self.led.run(proof, agent="agent-2", session="s2")
        self.assertEqual(len(self.led.runs(proof)), 2)

    def test_a_run_releases_its_lease(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertIsNone(self.led.live_lease("proof:%s" % proof))

    def test_a_failed_run_still_releases_its_lease(self):
        proof = self.record(self.execution([sys.executable, "-c", "raise SystemExit(2)"]))
        self.led.run(proof, agent="agent-1", session="s1")
        self.assertIsNone(self.led.live_lease("proof:%s" % proof))

    def test_only_an_execution_proof_runs(self):
        proof = self.record(
            {
                "kind": "citation",
                "body": {"source": "https://example.org", "quote": "residual 1e-8",
                         "read_on": "2026-08-17"},
                "horizon_days": 90,
            }
        )
        with self.assertRaises(LedgerError):
            self.led.run(proof, agent="agent-1", session="s1")

    def test_a_purged_input_makes_the_run_an_error(self):
        digest = self.led.add_bytes(b"input data", agent="agent-1", session="s1")
        self.led.purge(digest, reason="held a key", agent="agent-1")
        proof = self.record(
            self.execution([sys.executable, "-c", "print('ok')"], inputs=[digest])
        )
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "error")
        self.assertIn("purged", run["note"])


class Attesting(RunCase):
    def citation(self):
        return self.record(
            {
                "kind": "citation",
                "body": {"source": "https://example.org", "quote": "residual 1e-8",
                         "read_on": "2026-08-17"},
                "horizon_days": 90,
            }
        )

    def test_an_agent_attests_what_no_machine_can_run(self):
        seq = self.led.attest(
            self.citation(), "pass", agent="agent-1", session="s1",
            note="the quoted line is on page 4",
        )
        run = self.led.run_row(seq)
        self.assertEqual(run["how"], "attested")
        self.assertEqual(run["verdict"], "pass")

    def test_an_attestation_needs_a_reason(self):
        with self.assertRaises(Invalid):
            self.led.attest(self.citation(), "pass", agent="agent-1", session="s1", note="")

    def test_an_execution_proof_cannot_be_attested(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        with self.assertRaises(LedgerError):
            self.led.attest(proof, "pass", agent="agent-1", session="s1", note="looked fine")

    def test_an_unknown_verdict_is_refused(self):
        with self.assertRaises(Invalid):
            self.led.attest(self.citation(), "probably", agent="agent-1", session="s1", note="hm")

    def test_an_attestation_carries_no_environment(self):
        seq = self.led.attest(
            self.citation(), "pass", agent="agent-1", session="s1", note="page 4"
        )
        self.assertIsNone(self.led.run_row(seq)["environment_digest"])


class Staleness(RunCase):
    def test_a_fresh_executed_run_is_fresh(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")

    def test_a_run_without_a_session_refuses_to_launch_even_without_a_lease(self):
        proof = self.record(self.execution([sys.executable, "-c", "pass"]))
        with patch("ledger.store.execute", side_effect=AssertionError("ran a command")):
            with self.assertRaisesRegex(Invalid, "nonblank session"):
                self.led.run(proof, "agent-1", " ", require_lease=False)
        self.assertEqual(self.led.runs(proof), [])

    def test_an_executed_run_goes_stale_when_the_environment_moves(self):
        proof = self.record(self.execution([sys.executable, "-c", "print('ok')"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.led.fingerprint = lambda **kwargs: ({}, "sha256:moved")
        state = self.led.run_state(run["seq"])
        self.assertEqual(state["state"], "stale")
        self.assertIn("environment", state["reason"])

    def test_inspection_checks_tool_files_without_rerunning_version_commands(self):
        tool = self.path.parent / "version.py"
        tool.write_text("print('1.0')\n")
        proof = self.record(self.execution(
            [sys.executable, "-c", "pass"], tools=[[sys.executable, str(tool)]],
        ))
        run = self.led.run(proof, "agent-1", "s1")
        with patch("subprocess.Popen", side_effect=AssertionError("ran a command")):
            self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")
            self.assertEqual(self.led.dossier(self.hid)["computed_state"], "supported")
            tool.write_text("print('2.0')\n")
            state = self.led.run_state(run["seq"])
            self.assertEqual(state["state"], "stale")
            self.assertIn("tool files", state["reason"])

    def test_execution_records_stderr_and_measured_use(self):
        proof = self.record(self.execution(
            [sys.executable, "-c", "import sys; sys.stderr.write('warning')"],
        ))
        run = self.led.run(proof, "agent-1", "s1")
        details = json.loads(run["environment"])["execution"]
        self.assertEqual(Path(details["cwd"]), self.path.parent.resolve())
        self.assertGreater(details["wall_seconds"], 0)
        self.assertIsNone(details["exit_signal"])
        self.assertEqual(details["stderr_bytes"], 7)
        self.assertEqual(self.led.read_artifact(details["stderr_digest"]), b"warning")

    def test_an_executed_run_goes_stale_when_an_input_is_purged(self):
        digest = self.led.add_bytes(b"input data", agent="agent-1", session="s1")
        proof = self.record(
            self.execution([sys.executable, "-c", "print('ok')"], inputs=[digest])
        )
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")
        self.led.purge(digest, reason="held a key", agent="agent-1")
        state = self.led.run_state(run["seq"])
        self.assertEqual(state["state"], "stale")
        self.assertIn(digest, state["reason"])

    def test_external_input_drift_invalidates_runs_and_blocks_execution(self):
        self.led.inline_limit = 16
        self.led.copy_limit = 64
        for size, mode in ((32, "file"), (128, "locator")):
            with self.subTest(mode=mode):
                source = self.path.parent / ("source-" + mode)
                source.write_bytes(b"x" * size)
                digest = self.led.add_file(source, "agent-1", "s1")
                marker = self.path.parent / ("executed-" + mode)
                command = [sys.executable, "-c",
                           "from pathlib import Path; Path(%r).touch()" % str(marker)]
                proof = self.record(self.execution(command, inputs=[digest]))
                run = self.led.run(proof, "agent-1", "s1")
                self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")
                marker.unlink()
                artifact = self.led.object_path(digest) if mode == "file" else source
                artifact.write_bytes(b"y" * size)
                state = self.led.run_state(run["seq"])
                self.assertEqual(state["state"], "stale")
                self.assertIn(digest, state["reason"])
                self.assertEqual(self.led.run(proof, "agent-1", "s1")["verdict"], "error")
                self.assertFalse(marker.exists())
                artifact.unlink()
                attempt = self.led.run(proof, "agent-1", "s1")
                self.assertEqual(attempt["verdict"], "error")
                self.assertIn(digest, attempt["note"])
                self.assertFalse(marker.exists())

    def test_a_citation_inside_its_horizon_is_fresh(self):
        proof = self.record(
            {"kind": "citation",
             "body": {"source": "https://example.org", "quote": "q", "read_on": "2026-08-17"},
             "horizon_days": 90}
        )
        seq = self.led.attest(proof, "pass", agent="agent-1", session="s1", note="page 4")
        self.assertEqual(self.led.run_state(seq)["state"], "fresh")

    def test_a_citation_past_its_horizon_is_stale(self):
        proof = self.record(
            {"kind": "citation",
             "body": {"source": "https://example.org", "quote": "q", "read_on": "2026-08-17"},
             "horizon_days": 0}
        )
        seq = self.led.attest(proof, "pass", agent="agent-1", session="s1", note="page 4")
        state = self.led.run_state(seq)
        self.assertEqual(state["state"], "stale")
        self.assertIn("horizon", state["reason"])

    def test_a_derivation_stays_fresh_while_its_premises_stand(self):
        premise = self.led.search("premise", agent="agent-1", session="s1")["token"]
        premise_id = self.led.record(
            form="prose", body="the condition number is below 1e4",
            falsifier="the condition number is above 1e4", names=["case-c"],
            proof={"kind": "execution",
                   "body": {"command": ["true"], "expect": {"exit_code": 0}}},
            relevance={"hypothesis": self.hid, "direction": "supports"},
            agent="agent-1", session="s1", token=premise,
        )
        self.led.run(self.led.proofs_of(premise_id)[0]["id"], agent="agent-1", session="s1")
        proof = self.record(
            {"kind": "derivation",
             "body": {"premises": [premise_id], "steps": "substitute and simplify"}},
            body="the solver converges in under 200 iterations",
        )
        seq = self.led.attest(proof, "pass", agent="agent-1", session="s1", note="checked")
        self.assertEqual(self.led.run_state(seq)["state"], "fresh")

    def test_a_derivation_goes_stale_when_a_premise_is_superseded(self):
        token = self.led.search("premise", agent="agent-1", session="s1")["token"]
        premise_id = self.led.record(
            form="prose", body="the condition number is below 1e4",
            falsifier="the condition number is above 1e4", names=["case-c"],
            proof={"kind": "execution",
                   "body": {"command": ["true"], "expect": {"exit_code": 0}}},
            relevance={"hypothesis": self.hid, "direction": "supports"},
            agent="agent-1", session="s1", token=token,
        )
        token = self.led.search("better premise", agent="agent-1", session="s1")["token"]
        replacement = self.led.record(
            form="prose", body="the condition number is below 1e3",
            falsifier="the condition number is above 1e3", names=["case-c"],
            proof={"kind": "execution",
                   "body": {"command": ["true"], "expect": {"exit_code": 0}}},
            relevance={"hypothesis": self.hid, "direction": "supports"},
            agent="agent-1", session="s1", token=token,
        )
        proof = self.record(
            {"kind": "derivation",
             "body": {"premises": [premise_id], "steps": "substitute and simplify"}},
            body="the solver converges in under 200 iterations",
        )
        seq = self.led.attest(proof, "pass", agent="agent-1", session="s1", note="checked")
        self.led.supersede(replacement, premise_id, "agent-1", "s1", reason="tighter bound")
        state = self.led.run_state(seq)
        self.assertEqual(state["state"], "stale")
        self.assertIn("premise", state["reason"])

    def test_a_measurement_ages_and_never_goes_stale(self):
        proof = self.record(
            {"kind": "measurement",
             "body": {"procedure": "read the gauge at the inlet",
                      "observed_at": "2026-08-17T09:00:00Z"}}
        )
        seq = self.led.attest(proof, "pass", agent="agent-1", session="s1", note="gauge read")
        state = self.led.run_state(seq)
        self.assertEqual(state["state"], "aged")
        self.assertIsNotNone(state["age_days"])


class PinnedCode(RunCase):
    """`inputs` pins data. Nothing pinned the code until now.

    Registering the script as an Artifact does not help: the Artifact is a copy
    the store holds, and the command runs the original. Nothing compared them.
    """

    def script(self, text="print('ok')", name="probe.py"):
        path = Path(self.dir.name) / name
        path.write_text(text)
        return path

    def proof_over(self, path):
        return self.record(self.execution([sys.executable, str(path)]))

    def test_a_run_over_a_script_is_fresh(self):
        proof = self.proof_over(self.script())
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")

    def test_the_run_records_the_hash_it_saw(self):
        path = self.script()
        run = self.led.run(self.proof_over(path), agent="agent-1", session="s1")
        code = json.loads(run["environment"])["code"]
        self.assertIn(str(path), code)
        self.assertTrue(code[str(path)].startswith("sha256:"))

    def test_editing_the_script_makes_the_run_stale(self):
        path = self.script()
        run = self.led.run(self.proof_over(path), agent="agent-1", session="s1")
        path.write_text("print('something else entirely')")
        state = self.led.run_state(run["seq"])
        self.assertEqual(state["state"], "stale")
        self.assertIn("probe.py", state["reason"])

    def test_deleting_the_script_makes_the_run_stale(self):
        path = self.script()
        run = self.led.run(self.proof_over(path), agent="agent-1", session="s1")
        path.unlink()
        state = self.led.run_state(run["seq"])
        self.assertEqual(state["state"], "stale")
        self.assertIn("probe.py", state["reason"])

    def test_editing_a_file_the_command_does_not_name_leaves_it_fresh(self):
        path = self.script()
        other = self.script(name="untouched.py")
        run = self.led.run(self.proof_over(path), agent="agent-1", session="s1")
        other.write_text("print('changed')")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")

    def test_a_bare_command_name_pins_nothing(self):
        """A name resolved through PATH is not a file here, so nothing is
        hashed and the run still happens."""
        proof = self.record(self.execution(["true"]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        self.assertEqual(json.loads(run["environment"]).get("code", {}), {})

    def test_an_interpreter_given_by_absolute_path_is_hashed_too(self):
        """The cost of the simpler rule, stated rather than hidden.

        An earlier rule skipped the first element as the interpreter, which
        pinned nothing for a command that is a script and nothing else. Every
        named file is hashed now, so an interpreter written out in full is
        hashed and a toolchain upgrade marks these runs stale. `tools` is how a
        proof records a version it cares about without that.
        """
        path = self.script()
        run = self.led.run(self.proof_over(path), agent="agent-1", session="s1")
        code = json.loads(run["environment"])["code"]
        self.assertIn(sys.executable, code)
        self.assertIn(str(path), code)

    def test_a_script_that_is_the_whole_command_is_hashed(self):
        """The case the old rule missed, and the reason it changed."""
        path = Path(self.dir.name) / "check.sh"
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        proof = self.record(self.execution([str(path)]))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertIn(str(path), json.loads(run["environment"])["code"])
        path.write_text("#!/bin/sh\nexit 1\n")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "stale")

    def test_a_data_file_the_command_names_is_pinned_too(self):
        script = self.script(text="import sys; print(open(sys.argv[1]).read())")
        data = Path(self.dir.name) / "input.csv"
        data.write_text("a,b\n1,2\n")
        proof = self.record(
            self.execution([sys.executable, str(script), str(data)],
                           expect={"stdout_contains": "1,2"})
        )
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        data.write_text("a,b\n9,9\n")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "stale")


class WatchedFiles(RunCase):
    """A Proof that watches a missing file would pass and never go stale."""

    def setUp(self):
        super().setUp()
        self.folder = Path(self.dir.name)
        self.source = self.folder / "source.json"
        self.source.write_text("9")

    def watching(self, path):
        return self.execution([sys.executable, "-c", "print(9)"], watch=[path])

    def assertRefuses(self, call):
        with patch("ledger.store.execute", side_effect=AssertionError("ran a command")):
            with self.assertRaises(Invalid) as caught:
                call()
        return str(caught.exception)

    def test_a_missing_path_is_refused_and_the_folder_is_named(self):
        proof = self.record(self.watching("nowhere.json"))
        message = self.assertRefuses(lambda: self.led.run(proof, agent="agent-1", session="s1"))
        self.assertIn("nowhere.json", message)
        self.assertIn(str(self.folder.resolve()), message)
        self.assertEqual(self.led.runs(proof), [])
        self.assertEqual(self.led.count("leases"), 0)

    def test_a_preview_refuses_a_missing_path_too(self):
        body = self.watching("nowhere.json")["body"]
        self.assertRefuses(lambda: self.led.review_execution("execution", body))

    def elsewhere(self):
        work = self.folder / "work"
        work.mkdir()
        (work / "local.json").write_text("9")
        return work

    def test_a_watched_path_starts_where_the_command_runs(self):
        work = self.elsewhere()
        proof = self.record(self.watching("local.json"))
        run = self.led.run(proof, agent="agent-1", session="s1", cwd=work)
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")
        (work / "local.json").write_text("50")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "stale")

    def test_a_path_that_is_not_where_the_command_runs_is_refused(self):
        work = self.elsewhere()
        proof = self.record(self.watching("source.json"))
        message = self.assertRefuses(
            lambda: self.led.run(proof, agent="agent-1", session="s1", cwd=work))
        self.assertIn(str(work.resolve()), message)

    def test_observe_and_a_preview_use_the_same_folder_as_the_run(self):
        work, body = self.elsewhere(), "the local value is 9"
        proof = self.watching("local.json")
        self.led.review_execution("execution", proof["body"], cwd=work)
        token = self.led.search(body, agent="agent-1", session="s1")["token"]
        seen = self.led.observe(
            form="prose", body=body, falsifier="another value", names=["local.json"], proof=proof,
            relevance={"hypothesis": self.hid, "direction": "supports"},
            agent="agent-1", session="s1", token=token, cwd=work)
        self.assertEqual(seen["run"]["verdict"], "pass")

    def test_observe_refuses_before_it_writes_and_keeps_the_search_token(self):
        body = "the largest value is 9"
        token = self.led.search(body, agent="agent-1", session="s1")["token"]

        def observe(path):
            return self.led.observe(
                form="prose", body=body, falsifier="a larger value", names=["source.json"],
                proof=self.watching(path),
                relevance={"hypothesis": self.hid, "direction": "supports"},
                agent="agent-1", session="s1", token=token)

        self.assertRefuses(lambda: observe("nowhere.json"))
        self.assertEqual(self.led.count("claims"), 0)
        self.assertEqual(observe("source.json")["run"]["verdict"], "pass")

    def test_a_changed_source_makes_the_run_stale(self):
        proof = self.record(self.watching("source.json"))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")
        self.source.write_text("50")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "stale")

    def test_a_run_saved_before_this_rule_keeps_its_state(self):
        proof = self.record(self.watching("nowhere.json"))
        with patch.object(Ledger, "_watched", return_value=["nowhere.json"]):
            run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(self.led.run_state(run["seq"])["state"], "fresh")


class TheStoreHoldsTheComparison(RunCase):
    """The pattern a real store showed, written so the store keeps the number.

    A real check searched arXiv three times, printed `entries across three
    phrasings: 0`, and compared with `[ "$total" -eq 0 ]`. The store recorded an
    exit code. It did not record the count or the bar.
    """

    def counter(self, count, name="count.sh"):
        path = Path(self.dir.name) / name
        path.write_text(
            "#!/bin/sh\n"
            "echo \"entries across three phrasings: %d\"\n"
            "[ %d -eq 0 ]\n" % (count, count)
        )
        path.chmod(0o755)
        return path

    def labelled(self, script, expect):
        return {
            "kind": "execution",
            "body": {
                "command": [str(script)],
                "read": {"after": "entries across three phrasings:"},
                "expect": expect,
            },
        }

    def test_the_run_records_the_number_and_the_bar(self):
        proof = self.record(self.labelled(self.counter(0), {"at_most": 0}))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        self.assertIn("0.0 is at most 0", run["note"])

    def test_it_fails_when_the_count_rises(self):
        proof = self.record(self.labelled(self.counter(4), {"at_most": 0}))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "fail")
        self.assertIn("got 4.0", run["note"])

    def test_the_exit_code_alone_records_nothing_about_the_number(self):
        """The old shape, kept working, and this is what it costs."""
        proof = self.record(
            {"kind": "execution",
             "body": {"command": [str(self.counter(0))], "expect": {"exit_code": 0}}}
        )
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        self.assertNotIn("at most", run["note"])
        self.assertNotIn("0.0", run["note"])

    def test_a_json_field_survives_a_trailing_number(self):
        path = Path(self.dir.name) / "report.sh"
        path.write_text('#!/bin/sh\necho \'{"speedup": 6.72, "claims": 800}\'\n')
        path.chmod(0o755)
        proof = self.record(
            {"kind": "execution",
             "body": {"command": [str(path)], "read": {"json": "speedup"},
                      "expect": {"at_least": 5}}}
        )
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "pass")
        self.assertIn("6.72 is at least 5", run["note"])

    def test_a_broken_script_reads_inconclusive_and_not_a_pass(self):
        path = Path(self.dir.name) / "broken.sh"
        path.write_text("#!/bin/sh\necho 'the search broke'\n")
        path.chmod(0o755)
        proof = self.record(self.labelled(path, {"at_most": 0}))
        run = self.led.run(proof, agent="agent-1", session="s1")
        self.assertEqual(run["verdict"], "inconclusive")
        self.assertIn("entries across three phrasings:", run["note"])


class Observe(RunCase):
    """One call for a proved Claim, instead of record and then run.

    The experiment measured 217 ms per Claim, nearly all of it python starting
    up. A proved Claim cost two of those. This makes it one.
    """

    def fields(self, command=None, body="the residual falls below 1e-8 by iteration 200",
               names=("solver-a",), expect=None):
        command = command or [sys.executable, "-c", "print('ok')"]
        token = self.led.search(str(body), agent="agent-1", session="s1")["token"]
        return {
            "form": "prose",
            "body": body,
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": list(names),
            "proof": {"kind": "execution",
                      "body": {"command": command, "expect": expect or {"exit_code": 0}}},
            "relevance": {"hypothesis": self.hid, "direction": "supports"},
            "agent": "agent-1",
            "session": "s1",
            "token": token,
        }

    def test_one_call_writes_the_claim_and_runs_it(self):
        seen = self.led.observe(**self.fields())
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(self.led.count("proofs"), 1)
        self.assertEqual(self.led.count("runs"), 1)
        self.assertEqual(seen["run"]["verdict"], "pass")

    def test_it_returns_the_claim_and_the_proof_it_wrote(self):
        seen = self.led.observe(**self.fields())
        self.assertTrue(seen["claim"].startswith("c_"))
        self.assertEqual(self.led.proofs_of(seen["claim"])[0]["id"], seen["proof"])

    def test_a_failing_command_still_records_the_claim(self):
        seen = self.led.observe(
            **self.fields(command=[sys.executable, "-c", "raise SystemExit(1)"])
        )
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(seen["run"]["verdict"], "fail")

    def test_a_refused_claim_runs_no_command(self):
        marker = Path(self.dir.name) / "ran.txt"
        with self.assertRaises(Invalid):
            self.led.observe(
                **self.fields(
                    command=[sys.executable, "-c", "open(%r, 'w').write('x')" % str(marker)],
                    names=(),
                )
            )
        self.assertFalse(marker.exists())
        self.assertEqual(self.led.count("claims"), 0)

    def test_the_caller_cannot_state_a_verdict(self):
        self.assertNotIn("verdict", inspect.signature(self.led.observe).parameters)

    def test_only_an_execution_proof_can_be_observed(self):
        fields = self.fields()
        fields["proof"] = {
            "kind": "citation",
            "body": {"source": "https://example.org", "quote": "q", "read_on": "2026-09-18"},
            "horizon_days": 90,
        }
        with self.assertRaises(LedgerError):
            self.led.observe(**fields)
        self.assertEqual(self.led.count("claims"), 0)

    def test_the_code_is_pinned_the_same_way(self):
        script = Path(self.dir.name) / "probe.py"
        script.write_text("print('ok')")
        seen = self.led.observe(**self.fields(command=[sys.executable, str(script)]))
        self.assertEqual(self.led.run_state(seen["run"]["seq"])["state"], "fresh")
        script.write_text("print('changed')")
        self.assertEqual(self.led.run_state(seen["run"]["seq"])["state"], "stale")


class OneRunnerAtATime(RunCase):
    def test_six_runners_racing_one_proof_produce_one_run(self):
        proof = self.record(self.execution(SLEEP))
        workers = [
            subprocess.Popen(
                [sys.executable, str(WORKER), str(self.path), proof, "agent-%d" % i],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for i in range(6)
        ]
        failures = []
        for worker in workers:
            _, err = worker.communicate(timeout=120)
            if worker.returncode != 0:
                failures.append(err.decode())
        self.assertEqual(failures, [])
        self.assertEqual(len(self.led.runs(proof)), 1)


if __name__ == "__main__":
    unittest.main()
