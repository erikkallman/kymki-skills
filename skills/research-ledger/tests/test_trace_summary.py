"""Check how a session log becomes labelled steps."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

sys.path.insert(0, str(BENCH.parent))

from ledger.store import Ledger
from trace_summary import (
    command_text, compare, label, ledger_calls, read_evidence, read_python_times, read_run,
    summarize_session,
)


LEDGER = "PYTHONPATH=toolkit python3 -m ledger --db handoff/research.db"


def command(text):
    return {"type": "command_execution", "command": f"/bin/bash -c '{text}'"}


def start(at, name, text="true"):
    return {"type": "item.started", "at_ms": at, "item": {"id": name, **command(text)}}


def finish(at, name, text="true", output="", exit_code=0):
    return {"type": "item.completed", "at_ms": at, "item": {
        "id": name, **command(text), "output": output, "exit_code": exit_code}}


def response(at, tokens=10):
    return {"type": "response.completed", "at_ms": at, "usage": {
        "input_tokens": tokens, "cached_input_tokens": 0, "output_tokens": 1,
        "reasoning_output_tokens": 0}}


OPEN = {"type": "thread.started", "at_ms": 1000}


class Labels(unittest.TestCase):
    def test_label_names_the_work_a_command_does(self):
        cases = {
            "cat toolkit/SKILL.md": "skill",
            "cat toolkit/references/answers.md": "skill",
            f"{LEDGER} overview": "ledger_read",
            f"{LEDGER} observe --help": "help",
            "sed -n 1,90p toolkit/ledger/cli.py": "ledger_source",
            f"{LEDGER} list": "ledger_read",
            f"{LEDGER} --agent a --session s dossier h_1": "ledger_read",
            f"{LEDGER} --agent a --session s search x && {LEDGER} record --from c.json": "ledger_write",
            f"{LEDGER} --trusted-local observe --from handoff/claim.json": "ledger_write",
            "cat handoff/notes.md": "handoff_read",
            "cat >> handoff/notes.md <<EOF": "handoff_write",
            "cp sources/policy.json handoff/policy.json": "evidence_file",
            f'{LEDGER} --agent a --session build "hypothesis" "--statement" x': "ledger_write",
            "cat sources/history.json": "task",
        }
        for text, expected in cases.items():
            with self.subTest(command=text):
                self.assertEqual(label(command(text)), expected)

    def test_label_reads_the_path_of_a_file_change(self):
        for path, expected in (("/work/handoff/notes.md", "handoff_write"),
                               ("/work/handoff/check.py", "evidence_file"),
                               ("/work/answer.json", "task")):
            with self.subTest(path=path):
                self.assertEqual(label({"type": "file_change", "paths": [path]}), expected)

    def test_label_reads_ledger_calls_inside_a_python_script(self):
        text = ("PYTHONPATH=toolkit python3 - <<PY\n"
                'base = ["python3", "-m", "ledger", "--db", "handoff/research.db"]\n'
                'token = ledger("search", "x")["token"]\n'
                'ledger("record", "--from", "c.json")\nprint(row["status"])\nPY')
        for quoted in (text, text.replace('"', '\\"')):
            with self.subTest(command=quoted):
                self.assertEqual(ledger_calls(command_text(command(quoted))), ["search", "record"])
                self.assertEqual(label(command(quoted)), "ledger_write")


class Sessions(unittest.TestCase):
    def summarize(self, events, seconds, python_times=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stdout.log"
            path.write_text("\n".join(map(json.dumps, events)) + "\n{")
            return summarize_session(path, seconds, python_times)

    def test_parts_of_a_session_add_up_to_its_length(self):
        row = self.summarize([
            OPEN,
            response(3000),
            start(3000, "i1", "cat toolkit/SKILL.md"),
            finish(3100, "i1", "cat toolkit/SKILL.md"),
            response(6000),
            start(6000, "i2", f"{LEDGER} list"),
            finish(6500, "i2", f"{LEDGER} list"),
            response(8500),
            {"type": "turn.completed", "at_ms": 8500},
        ], 9.0, [(3000, 3100, "other"), (6000, 6500, "ledger")])
        self.assertEqual(row["labels"]["skill"]["seconds"], 2.1)
        self.assertEqual(row["labels"]["ledger_read"]["seconds"], 3.4)
        self.assertEqual(row["closing_seconds"], 2.0)
        self.assertEqual(row["startup_seconds"], 1.5)
        self.assertEqual(row["command_seconds"], 0.6)
        self.assertEqual(row["model_seconds"], 6.9)
        self.assertEqual(row["responses"], 3)

    def test_overlapping_commands_count_once(self):
        row = self.summarize([
            OPEN, start(2000, "i1"), start(2500, "i2"), finish(3000, "i1"), finish(4000, "i2"),
        ], 3.0, [(2000, 3000, "ledger"), (2500, 4000, "ledger")])
        self.assertEqual(row["command_seconds"], 2.0)
        self.assertEqual(row["labels"]["task"], {
            "steps": 2, "seconds": 3.0, "output_bytes": 0, "reread_bytes": 0})

    def test_commands_sent_together_share_their_time(self):
        row = self.summarize([
            OPEN, response(4000),
            finish(4100, "i1", "cat toolkit/SKILL.md"), finish(5000, "i2", "cat handoff/notes.md"),
            response(7000), finish(8000, "i3", "cat handoff/notes.md"),
        ], 7.0)
        self.assertEqual(row["labels"]["skill"]["seconds"], 2.0)
        self.assertEqual(row["labels"]["handoff_read"]["seconds"], 5.0)

    def test_python_times_fill_in_what_the_events_miss(self):
        row = self.summarize([OPEN, start(2000, "i1"), finish(2000, "i1")], 1.0,
                             [(1900, 1990, "ledger")])
        self.assertEqual(row["command_seconds"], 0.09)
        self.assertEqual((row["ledger_runs"], row["ledger_run_seconds"]), (1, 0.09))

    def test_interrupted_command_falls_in_the_closing_time(self):
        row = self.summarize([OPEN, start(2000, "i1"), finish(3000, "i1"), start(5000, "i2")], 4.0)
        self.assertEqual(row["closing_seconds"], 2.0)
        self.assertEqual(row["steps"], 1)

    def test_later_responses_reread_earlier_output(self):
        row = self.summarize([
            OPEN, finish(2000, "i1", "cat toolkit/SKILL.md", "x" * 50),
            response(3000), response(4000),
        ], 3.0)
        self.assertEqual(row["labels"]["skill"]["output_bytes"], 50)
        self.assertEqual(row["labels"]["skill"]["reread_bytes"], 100)

    def test_counts_help_repeats_failures_and_refusals(self):
        refused = json.dumps({"error": "no proof", "refused": "claim"})
        row = self.summarize([
            OPEN,
            finish(1100, "i1", f"{LEDGER} record --help && {LEDGER} proof --help"),
            finish(1200, "i2", f"{LEDGER} show c_1"),
            finish(1300, "i3", f"{LEDGER} show c_1"),
            finish(1400, "i4", f"{LEDGER} show c_2"),
            finish(1500, "i5", f"{LEDGER} record --from c.json", refused, 1),
            finish(1550, "i8", "cat toolkit/ledger/cli.py", 'json.dumps({"refused": category})'),
            finish(1600, "i6", "cat handoff/notes.md"),
            finish(1700, "i7", "cat handoff/notes.md"),
        ], 1.0)
        self.assertEqual(row["help_requests"], 2)
        self.assertEqual(row["repeated_lookups"], 2)
        self.assertEqual(row["failed_commands"], 1)
        self.assertEqual(row["refusals"], 1)

    def test_log_without_times_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no event times"):
            self.summarize([{"type": "thread.started"}], 1.0)


class Runs(unittest.TestCase):
    def test_read_measures_the_prose_left_in_the_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "solver" / "ledger" / "build"
            handoff = record / "workspace" / "handoff"
            handoff.mkdir(parents=True)
            (record / "workspace" / ".bin").mkdir()
            (handoff / "audit.md").write_text("x" * 30)
            Ledger.create(handoff / "research.db").close()
            (record / "stdout.log").write_text(json.dumps(OPEN))
            (record / "workspace" / ".python-times").write_text("2.5 3.5 other\n")
            (Path(tmp) / "results.json").write_text(json.dumps([{
                "fixture": "solver", "arm": "ledger", "block_outcome": "completed",
                "grade": {"score": 100},
                "stages": {"build": {"outcome": "exited", "seconds": 1, "telemetry": None}},
            }]))
            row, = read_run(Path(tmp))
        self.assertEqual(row["prose_bytes"], 30)
        self.assertEqual(row["command_seconds"], 1.0)
        self.assertEqual(row["evidence"]["claims"], 0)


class Evidence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.work = Path(self.dir.name)
        (self.work / "handoff").mkdir()
        (self.work / "a.json").write_text("9")
        self.ledger = Ledger.create(self.work / "handoff" / "research.db")
        self.addCleanup(self.ledger.close)
        self.question = self.ledger.add_hypothesis(
            statement="nothing is above 10", falsifier="a value above 10", agent="a", session="s")

    def save(self, body, code, *names, expect=9):
        token = self.ledger.search(body, agent="a", session="s")["token"]
        self.ledger.observe(
            form="prose", body=body, falsifier="another value", names=["a"],
            proof={"kind": "execution", "body": {
                "command": [sys.executable, "-c", code, *names],
                "expect": {"value": expect, "tolerance": 0}}},
            relevance={"hypothesis": self.question, "direction": "supports"},
            agent="a", session="s", token=token, cwd=self.work)

    def test_counts_claims_that_a_pinned_passing_run_supports(self):
        self.save("the value is 9", "import sys; print(open(sys.argv[1]).read())", "a.json")
        self.assertEqual(read_evidence(self.work / "handoff"), {
            "claims": 1, "proved": 1, "runs": 1, "missing_watch": 0, "passed": 1,
            "passed_on_source": 0, "unpinned": []})

    def test_counts_runs_that_track_the_source_and_not_a_copy(self):
        for folder in ("sources", "handoff"):
            (self.work / folder).mkdir(exist_ok=True)
            (self.work / folder / "a.json").write_text("9")
        code = "import sys; print(open(sys.argv[1]).read())"
        self.save("the value is 9", code, "sources/a.json")
        self.save("the copied value is 9", code, "handoff/a.json")
        found = read_evidence(self.work / "handoff")
        self.assertEqual((found["passed"], found["passed_on_source"]), (2, 1))

    def test_names_a_source_that_the_run_read_but_did_not_pin(self):
        self.save("the value is 9", "print(open('a.json').read())")
        self.assertEqual(read_evidence(self.work / "handoff")["unpinned"], ["a.json"])

    def test_a_claim_with_a_failing_run_is_not_proved(self):
        self.save("the value is 8", "print(9)", expect=8)
        found = read_evidence(self.work / "handoff")
        self.assertEqual((found["claims"], found["proved"]), (1, 0))

    def test_a_handoff_without_a_ledger_has_no_evidence_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(read_evidence(Path(tmp)))


class PythonTimes(unittest.TestCase):
    def test_session_without_python_runs_has_no_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".bin").mkdir()
            self.assertEqual(read_python_times(Path(tmp)), [])

    def test_session_without_the_wrapper_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "not traced"):
                read_python_times(Path(tmp))


class Comparison(unittest.TestCase):
    def test_compare_finds_where_the_extra_time_goes(self):
        def row(fixture, arm, seconds):
            return {"fixture": fixture, "arm": arm, "stage": "build", "seconds": sum(seconds.values()),
                    "startup_seconds": 0, "closing_seconds": 0, "command_seconds": 1,
                    "steps": 1, "responses": 2, "help_requests": 0, "repeated_lookups": 0,
                    "failed_commands": 0, "refusals": 0,
                    "tokens": {"input_tokens": 5, "output_tokens": 1},
                    "labels": {name: {"seconds": value, "steps": 1, "reread_bytes": 500}
                               for name, value in seconds.items()}}
        result = compare([
            row("a", "notes", {"task": 10}), row("a", "ledger", {"task": 11, "skill": 4}),
            row("b", "notes", {"task": 10}), row("b", "ledger", {"task": 10, "skill": 2, "help": 3}),
        ])
        self.assertEqual(result["extra_seconds"], 10)
        self.assertEqual(result["by_label"], {"skill": 6, "help": 3, "task": 1})
        self.assertEqual(result["by_task"]["b"], {"help": 3, "skill": 2, "task": 0})
        self.assertEqual(result["totals"]["ledger"]["input_tokens"], 10)
        self.assertEqual(result["totals"]["ledger"]["reread_kb"], {"help": 0.5, "skill": 1.0, "task": 1.0})

    def test_compare_takes_any_two_methods(self):
        def row(fixture, stage, arm, seconds, claims=None):
            evidence = claims and {"claims": claims, "proved": claims, "runs": claims,
                                   "missing_watch": 0, "unpinned": []}
            return {"fixture": fixture, "arm": arm, "stage": stage, "seconds": seconds,
                    "startup_seconds": 0, "closing_seconds": 0, "command_seconds": 1,
                    "steps": 1, "responses": 1, "help_requests": 0, "repeated_lookups": 0,
                    "failed_commands": 0, "refusals": 0,
                    "tokens": {"input_tokens": seconds * 10, "output_tokens": 0},
                    "labels": {"ledger_write": {"seconds": seconds, "steps": 1, "reread_bytes": 0}},
                    "evidence": evidence}
        result = compare([
            row("a", "build", "ledger", 10, 1), row("a", "resume", "ledger", 10, 2),
            row("a", "build", "recipe", 6, 2), row("a", "resume", "recipe", 4, 2),
            row("b", "build", "ledger", 10, 1), row("b", "build", "recipe", 8, 4),
            row("a", "build", "notes", 99),
        ], "recipe", "ledger")
        self.assertEqual(result["extra_seconds"], -12)
        self.assertEqual(result["ratios"]["by_task"], {
            "a": {"seconds": 0.5, "tokens": 0.5}, "b": {"seconds": 0.8, "tokens": 0.8}})
        self.assertEqual(result["ratios"]["median"], {"seconds": 0.65, "tokens": 0.65})
        self.assertEqual(result["totals"]["recipe"]["claims"], 6)
        self.assertEqual(result["totals"]["recipe"]["save_seconds_per_claim"], 3.0)
        self.assertNotIn("notes", result["totals"])

    def test_saved_trace_keeps_its_published_numbers(self):
        rows = json.loads((BENCH / "trace_results.json").read_text())
        result = compare(rows)
        self.assertEqual(result["extra_seconds"], 499.9)
        self.assertEqual(list(result["by_label"].items())[0], ("ledger_write", 259.7))

    def test_command_line_compares_a_saved_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.json"
            path.write_text("[]")
            done = subprocess.run([sys.executable, str(BENCH / "trace_summary.py"), "compare", str(path)],
                                  capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("no sessions", done.stderr)


if __name__ == "__main__":
    unittest.main()
