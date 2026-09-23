"""Stage 3: executing a command and reading a verdict off the result.

No database here. A verdict is a function of the expectation and the result,
so it is tested as one.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.runner import execute, verdict_for  # noqa: E402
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


def result(exit_code=0, stdout="", stderr="", timed_out=False):
    return {"exit_code": exit_code, "stdout": stdout, "stderr": stderr, "timed_out": timed_out}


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
        self.assertEqual(set(EXPECTATIONS), {"exit_code", "stdout_contains", "value"})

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
