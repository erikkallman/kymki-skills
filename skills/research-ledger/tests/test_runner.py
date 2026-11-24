"""Stage 3: executing a command and reading a verdict off the result.

No database here. A verdict is a function of the expectation and the result,
so it is tested as one.
"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.runner import execute, read_number, verdict_for  # noqa: E402
from ledger.validate import EXPECTATIONS  # noqa: E402


class Execute(unittest.TestCase):
    def test_a_command_that_works_reports_its_exit_code(self):
        result = execute([sys.executable, "-c", "print('hello')"], cwd=None, timeout=30)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["stdout"].strip(), "hello")

    def test_a_command_that_fails_reports_its_exit_code(self):
        result = execute([sys.executable, "-c", "raise SystemExit(3)"], cwd=None, timeout=30)
        self.assertEqual(result["exit_code"], 3)

    def test_standard_error_is_kept(self):
        result = execute(
            [sys.executable, "-c", "import sys; sys.stderr.write('bad')"], cwd=None, timeout=30
        )
        self.assertIn("bad", result["stderr"])

    def test_a_command_that_hangs_times_out(self):
        result = execute([sys.executable, "-c", "import time; time.sleep(30)"], cwd=None, timeout=1)
        self.assertTrue(result["timed_out"])

    def test_a_string_command_is_split(self):
        result = execute("%s -c \"print('hi')\"" % sys.executable, cwd=None, timeout=30)
        self.assertEqual(result["stdout"].strip(), "hi")

    def test_a_command_that_does_not_exist_is_reported(self):
        result = execute(["no-such-command-anywhere"], cwd=None, timeout=30)
        self.assertIsNone(result["exit_code"])
        self.assertIn("no-such-command-anywhere", result["stderr"])

    def test_excess_output_is_bounded_and_cannot_pass(self):
        ran = execute([sys.executable, "-c", "print('x' * 100000)"], limit=256)
        self.assertEqual(len(ran["stdout"]), 256)
        verdict, note = verdict_for({"stdout_contains": "x"}, ran)
        self.assertEqual(verdict, "error")
        self.assertIn("output limit", note)

    def test_a_timeout_cleans_up_descendants_in_the_process_group(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "child-escaped"
            child = "import time; from pathlib import Path; time.sleep(2); Path(%r).touch()" % str(marker)
            parent = (
                "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', %r]); "
                "print('started', flush=True); time.sleep(10)"
            ) % child
            ran = execute([sys.executable, "-c", parent], timeout=1)
            self.assertTrue(ran["timed_out"])
            self.assertIn("started", ran["stdout"])
            time.sleep(1.25)
            self.assertFalse(marker.exists())


def result(exit_code=0, stdout="", stderr="", timed_out=False):
    return {"exit_code": exit_code, "stdout": stdout, "stderr": stderr, "timed_out": timed_out}


class ReadingTheNumber(unittest.TestCase):
    """Real output is labelled, not bare.

    A real check prints `entries across three phrasings: 0` and then compares
    with `[ "$total" -eq 0 ]`, so the store held the exit code and not the
    number. The backward scan could not have read that line either.
    """

    def test_no_instruction_falls_back_to_the_backward_scan(self):
        self.assertEqual(read_number("warming up\n4.11\n", None), 4.11)

    def test_a_named_json_field(self):
        self.assertEqual(read_number('{"speedup": 6.72, "runs": 5}', {"json": "speedup"}), 6.72)

    def test_a_nested_json_field(self):
        found = read_number('{"median": {"seconds": 0.33}}', {"json": "median.seconds"})
        self.assertEqual(found, 0.33)

    def test_a_json_field_that_is_not_there_reads_nothing(self):
        self.assertIsNone(read_number('{"speedup": 6.72}', {"json": "ratio"}))

    def test_output_that_is_not_json_reads_nothing(self):
        self.assertIsNone(read_number("not json at all", {"json": "speedup"}))

    def test_a_json_field_holding_text_reads_nothing(self):
        self.assertIsNone(read_number('{"speedup": "fast"}', {"json": "speedup"}))

    def test_a_number_after_a_label(self):
        found = read_number(
            "entries across three phrasings: 0\n",
            {"after": "entries across three phrasings:"},
        )
        self.assertEqual(found, 0.0)

    def test_a_negative_number_after_a_label(self):
        self.assertEqual(read_number("drift: -1.5 s\n", {"after": "drift:"}), -1.5)

    def test_a_number_in_scientific_notation_after_a_label(self):
        self.assertEqual(read_number("residual: 1.69e-10\n", {"after": "residual:"}), 1.69e-10)

    def test_a_label_that_is_not_there_reads_nothing(self):
        self.assertIsNone(read_number("nothing like it\n", {"after": "residual:"}))

    def test_a_label_with_no_number_after_it_reads_nothing(self):
        self.assertIsNone(read_number("residual: none found\n", {"after": "residual:"}))

    def test_the_first_matching_label_wins(self):
        found = read_number("residual: 1.0\nresidual: 2.0\n", {"after": "residual:"})
        self.assertEqual(found, 1.0)

    def test_a_named_field_beats_the_number_the_scan_would_take(self):
        """The case the scan gets wrong: a summary that ends in another number."""
        printed = '{"speedup": 6.72}\n800\n'
        self.assertEqual(read_number(printed, None), 800.0)
        printed = '{"speedup": 6.72, "claims": 800}'
        self.assertEqual(read_number(printed, {"json": "speedup"}), 6.72)


class Thresholds(unittest.TestCase):
    def test_at_least_passes_above_the_bar(self):
        verdict, note = verdict_for({"at_least": 5}, result(stdout="6.72"))
        self.assertEqual(verdict, "pass")
        self.assertIn("6.72", note)

    def test_at_least_passes_on_the_bar(self):
        verdict, _ = verdict_for({"at_least": 5}, result(stdout="5"))
        self.assertEqual(verdict, "pass")

    def test_at_least_fails_below_the_bar(self):
        verdict, note = verdict_for({"at_least": 5}, result(stdout="1.02"))
        self.assertEqual(verdict, "fail")
        self.assertIn("1.02", note)

    def test_at_most_passes_below_the_bar(self):
        verdict, _ = verdict_for({"at_most": 0}, result(stdout="0"))
        self.assertEqual(verdict, "pass")

    def test_at_most_fails_above_the_bar(self):
        verdict, _ = verdict_for({"at_most": 0}, result(stdout="3"))
        self.assertEqual(verdict, "fail")

    def test_the_real_check_can_hold_its_own_comparison(self):
        """What the arXiv check smuggled into a shell test."""
        printed = "entries across three phrasings: 0\n"
        verdict, note = verdict_for(
            {"at_most": 0}, result(stdout=printed),
            read={"after": "entries across three phrasings:"},
        )
        self.assertEqual(verdict, "pass")
        self.assertIn("at most 0", note)

    def test_the_same_check_fails_when_the_count_rises(self):
        printed = "entries across three phrasings: 4\n"
        verdict, _ = verdict_for(
            {"at_most": 0}, result(stdout=printed),
            read={"after": "entries across three phrasings:"},
        )
        self.assertEqual(verdict, "fail")

    def test_a_missing_number_is_inconclusive_and_not_a_pass(self):
        verdict, note = verdict_for(
            {"at_most": 0}, result(stdout="the search broke"),
            read={"after": "entries across three phrasings:"},
        )
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("entries across three phrasings:", note)

    def test_a_threshold_and_an_exit_code_must_both_hold(self):
        verdict, _ = verdict_for({"exit_code": 0, "at_least": 5}, result(exit_code=1, stdout="9"))
        self.assertEqual(verdict, "fail")

    def test_nan_does_not_clear_a_threshold(self):
        verdict, _ = verdict_for({"at_least": 5}, result(stdout="nan"))
        self.assertEqual(verdict, "inconclusive")


class Verdicts(unittest.TestCase):
    def test_a_matching_exit_code_passes(self):
        verdict, _ = verdict_for({"exit_code": 0}, result(exit_code=0))
        self.assertEqual(verdict, "pass")

    def test_a_different_exit_code_fails(self):
        verdict, note = verdict_for({"exit_code": 0}, result(exit_code=1))
        self.assertEqual(verdict, "fail")
        self.assertIn("1", note)

    def test_a_timeout_is_an_error_not_a_failure(self):
        verdict, note = verdict_for({"exit_code": 0}, result(exit_code=None, timed_out=True))
        self.assertEqual(verdict, "error")
        self.assertIn("time", note.lower())

    def test_a_missing_command_is_an_error(self):
        verdict, _ = verdict_for({"exit_code": 0}, result(exit_code=None, stderr="not found"))
        self.assertEqual(verdict, "error")

    def test_expected_output_passes(self):
        verdict, _ = verdict_for({"stdout_contains": "1e-8"}, result(stdout="residual 1e-8 ok"))
        self.assertEqual(verdict, "pass")

    def test_missing_output_fails(self):
        verdict, _ = verdict_for({"stdout_contains": "1e-8"}, result(stdout="residual 1e-3"))
        self.assertEqual(verdict, "fail")

    def test_a_value_inside_the_tolerance_passes(self):
        verdict, _ = verdict_for({"value": 3.2, "tolerance": 0.1}, result(stdout="3.25\n"))
        self.assertEqual(verdict, "pass")

    def test_a_value_outside_the_tolerance_fails(self):
        verdict, note = verdict_for({"value": 3.2, "tolerance": 0.1}, result(stdout="3.4\n"))
        self.assertEqual(verdict, "fail")
        self.assertIn("3.4", note)

    def test_a_value_at_the_edge_of_the_tolerance_passes(self):
        verdict, _ = verdict_for({"value": 3.2, "tolerance": 0.1}, result(stdout="3.3"))
        self.assertEqual(verdict, "pass")

    def test_the_last_line_carries_the_value(self):
        verdict, _ = verdict_for(
            {"value": 3.2, "tolerance": 0.1}, result(stdout="running\nwarming up\n3.2\n")
        )
        self.assertEqual(verdict, "pass")

    def test_output_that_is_not_a_number_is_inconclusive(self):
        verdict, note = verdict_for({"value": 3.2, "tolerance": 0.1}, result(stdout="quite fast"))
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("number", note)

    def test_an_unknown_expectation_is_an_error_here_too(self):
        """`check_proof` refuses these at write time. The runner refuses them
        again, so a proof built by hand cannot pass on a check nobody ran."""
        verdict, note = verdict_for(
            {"exit_code": 0, "stdout_contain": "MUST APPEAR"},
            result(exit_code=0, stdout="nothing like it"),
        )
        self.assertEqual(verdict, "error")
        self.assertIn("stdout_contain", note)

    def test_the_known_expectations_are_one_list(self):
        """The validator and the runner read the same list, or a proof passes a
        check the other one refuses."""
        self.assertEqual(
            set(EXPECTATIONS),
            {"exit_code", "stdout_contains", "value", "at_least", "at_most"},
        )

    def test_a_result_of_nan_is_not_a_pass(self):
        """NaN compares false against everything, so `distance > tolerance`
        was false and the claim passed on a number that is not one."""
        verdict, note = verdict_for({"value": 4.1, "tolerance": 0.05}, result(stdout="nan"))
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("finite", note)

    def test_a_result_of_infinity_is_not_a_pass(self):
        verdict, _ = verdict_for({"value": 4.1, "tolerance": 0.05}, result(stdout="inf"))
        self.assertEqual(verdict, "inconclusive")

    def test_negative_infinity_is_not_a_pass(self):
        verdict, _ = verdict_for({"value": 4.1, "tolerance": 0.05}, result(stdout="-inf"))
        self.assertEqual(verdict, "inconclusive")

    def test_a_real_number_still_passes(self):
        verdict, _ = verdict_for({"value": 4.1, "tolerance": 0.05}, result(stdout="4.12"))
        self.assertEqual(verdict, "pass")

    def test_every_stated_expectation_has_to_hold(self):
        verdict, _ = verdict_for(
            {"exit_code": 0, "stdout_contains": "done"}, result(exit_code=0, stdout="failed")
        )
        self.assertEqual(verdict, "fail")


if __name__ == "__main__":
    unittest.main()
