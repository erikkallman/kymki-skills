"""Stage 2: what the store refuses.

The validator checks structure and nothing else. There is no word list here and
no test asks for one: see docs/adr/0011.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.validate import Invalid, check_claim, check_proof  # noqa: E402


def prose(**overrides):
    claim = {
        "form": "prose",
        "body": "the residual falls below 1e-8 by iteration 200",
        "falsifier": "the residual is above 1e-8 at iteration 200",
        "names": ["solver-a", "case-c"],
        "restatement": None,
    }
    claim.update(overrides)
    return claim


def quantity(**overrides):
    claim = {
        "form": "quantity",
        "body": {"value": 3.2, "unit": "s", "tolerance": 0.1},
        "falsifier": "the run takes longer than 3.3 s",
        "names": ["solver-a"],
        "restatement": "Solver A finishes case C in 3.2 s, give or take 0.1 s.",
    }
    claim.update(overrides)
    return claim


def relation(**overrides):
    claim = {
        "form": "relation",
        "body": {"expression": "E_bind = -13.6 eV / n^2", "symbols": ["E_bind", "n"]},
        "falsifier": "a measured binding energy outside the stated tolerance",
        "names": ["E_bind"],
        "restatement": "Binding energy falls off as one over n squared.",
    }
    claim.update(overrides)
    return claim


class ClaimStructure(unittest.TestCase):
    def test_a_good_prose_claim_passes(self):
        check_claim(**prose())

    def test_a_good_quantity_claim_passes(self):
        check_claim(**quantity())

    def test_a_good_relation_claim_passes(self):
        check_claim(**relation())

    def test_an_unknown_form_is_refused(self):
        with self.assertRaisesRegex(Invalid, "form"):
            check_claim(**prose(form="sonnet"))

    def test_an_empty_body_is_refused(self):
        with self.assertRaisesRegex(Invalid, "body"):
            check_claim(**prose(body="   "))

    def test_a_missing_falsifier_is_refused(self):
        with self.assertRaisesRegex(Invalid, "falsifier"):
            check_claim(**prose(falsifier=""))

    def test_a_falsifier_repeating_the_body_is_refused(self):
        body = "the residual falls below 1e-8 by iteration 200"
        with self.assertRaisesRegex(Invalid, "falsifier"):
            check_claim(**prose(body=body, falsifier=body.upper()))

    def test_a_claim_with_no_canonical_name_is_refused(self):
        with self.assertRaisesRegex(Invalid, "name"):
            check_claim(**prose(names=[]))

    def test_a_blank_canonical_name_is_refused(self):
        with self.assertRaisesRegex(Invalid, "name"):
            check_claim(**prose(names=["solver-a", "  "]))


class BodyByForm(unittest.TestCase):
    def test_a_quantity_without_a_tolerance_is_refused(self):
        with self.assertRaisesRegex(Invalid, "tolerance"):
            check_claim(**quantity(body={"value": 3.2, "unit": "s"}))

    def test_a_quantity_without_a_unit_is_refused(self):
        with self.assertRaisesRegex(Invalid, "unit"):
            check_claim(**quantity(body={"value": 3.2, "tolerance": 0.1}))

    def test_a_quantity_whose_value_is_not_a_number_is_refused(self):
        with self.assertRaisesRegex(Invalid, "value"):
            check_claim(**quantity(body={"value": "fast", "unit": "s", "tolerance": 0.1}))

    def test_a_negative_tolerance_is_refused(self):
        with self.assertRaisesRegex(Invalid, "tolerance"):
            check_claim(**quantity(body={"value": 3.2, "unit": "s", "tolerance": -0.1}))

    def test_a_relation_without_symbols_is_refused(self):
        with self.assertRaisesRegex(Invalid, "symbols"):
            check_claim(**relation(body={"expression": "a = b"}))

    def test_a_relation_without_an_expression_is_refused(self):
        with self.assertRaisesRegex(Invalid, "expression"):
            check_claim(**relation(body={"symbols": ["a"]}))

    def test_a_non_prose_claim_needs_a_restatement(self):
        with self.assertRaisesRegex(Invalid, "restatement"):
            check_claim(**quantity(restatement=None))

    def test_a_prose_claim_needs_no_restatement(self):
        check_claim(**prose(restatement=None))


class NoWordingRules(unittest.TestCase):
    """ADR 0011. The store judges structure; readers judge wording."""

    def test_a_hedged_first_person_rambling_claim_still_passes(self):
        check_claim(
            **prose(
                body=(
                    "I think it seems like the solver might possibly be somewhat "
                    "faster in most cases, although we did not really check this "
                    "very carefully and it could just be noise on this machine"
                )
            )
        )

    def test_a_very_short_claim_passes(self):
        check_claim(**prose(body="it converges"))


class ProofStructure(unittest.TestCase):
    def test_an_unknown_kind_is_refused(self):
        with self.assertRaisesRegex(Invalid, "kind"):
            check_proof("hunch", {"note": "felt right"}, None)

    def test_an_execution_proof_needs_a_command(self):
        with self.assertRaisesRegex(Invalid, "command"):
            check_proof("execution", {"expect": {"exit_code": 0}}, None)

    def test_an_execution_proof_needs_an_expectation(self):
        with self.assertRaisesRegex(Invalid, "expect"):
            check_proof("execution", {"command": ["pytest", "-q"]}, None)

    def test_an_execution_proof_needs_a_known_expectation(self):
        with self.assertRaisesRegex(Invalid, "expect"):
            check_proof("execution", {"command": ["pytest"], "expect": {"vibes": "good"}}, None)

    def test_a_good_execution_proof_passes(self):
        check_proof("execution", {"command": ["pytest", "-q"], "expect": {"exit_code": 0}}, None)

    def test_an_execution_proof_may_expect_a_value(self):
        check_proof(
            "execution",
            {
                "command": ["python", "extract.py"],
                "inputs": ["sha256:" + "a" * 64],
                "expect": {"value": 3.2, "tolerance": 0.1},
            },
            None,
        )

    def test_an_unknown_expectation_key_is_refused(self):
        """A key the runner ignores is a check nobody performs."""
        with self.assertRaisesRegex(Invalid, "stdout_contain"):
            check_proof("execution",
                        {"command": ["pytest"], "expect": {"stdout_contain": "ok"}}, None)

    def test_an_unknown_key_beside_a_known_one_is_still_refused(self):
        with self.assertRaisesRegex(Invalid, "stdout_contain"):
            check_proof("execution",
                        {"command": ["pytest"],
                         "expect": {"exit_code": 0, "stdout_contain": "ok"}}, None)

    def test_a_tolerance_beside_a_value_is_allowed(self):
        check_proof("execution",
                    {"command": ["pytest"], "expect": {"value": 3.2, "tolerance": 0.1}}, None)

    def test_an_expected_value_that_is_not_finite_is_refused(self):
        with self.assertRaisesRegex(Invalid, "finite"):
            check_proof("execution",
                        {"command": ["pytest"],
                         "expect": {"value": float("nan"), "tolerance": 0.1}}, None)

    def test_a_tolerance_that_is_not_finite_is_refused(self):
        with self.assertRaisesRegex(Invalid, "finite"):
            check_proof("execution",
                        {"command": ["pytest"],
                         "expect": {"value": 3.2, "tolerance": float("inf")}}, None)

    def test_a_threshold_is_an_expectation(self):
        check_proof("execution", {"command": ["./check.sh"], "expect": {"at_least": 5}}, None)
        check_proof("execution", {"command": ["./check.sh"], "expect": {"at_most": 0}}, None)

    def test_a_threshold_must_be_a_finite_number(self):
        with self.assertRaisesRegex(Invalid, "finite"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"at_least": "five"}}, None)
        with self.assertRaisesRegex(Invalid, "finite"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"at_most": float("inf")}}, None)

    def test_an_unknown_body_key_is_refused(self):
        """`input` for `inputs` meant the artifacts were never pinned, silently."""
        with self.assertRaisesRegex(Invalid, "input"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"exit_code": 0},
                         "input": ["sha256:" + "a" * 64]}, None)

    def test_the_body_keys_the_runner_reads_are_allowed(self):
        check_proof(
            "execution",
            {"command": ["./check.sh"], "expect": {"at_most": 0},
             "inputs": ["sha256:" + "a" * 64], "tools": ["python3"],
             "timeout_seconds": 60, "read": {"after": "total:"}},
            None,
        )

    def test_a_read_instruction_needs_a_known_kind(self):
        with self.assertRaisesRegex(Invalid, "json"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"at_most": 0},
                         "read": {"grep": "total"}}, None)

    def test_a_read_instruction_names_one_place(self):
        with self.assertRaisesRegex(Invalid, "one"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"at_most": 0},
                         "read": {"json": "a", "after": "b"}}, None)

    def test_a_read_instruction_needs_a_non_empty_name(self):
        with self.assertRaisesRegex(Invalid, "read"):
            check_proof("execution",
                        {"command": ["./check.sh"], "expect": {"at_most": 0},
                         "read": {"json": "  "}}, None)

    def test_a_citation_proof_needs_a_quote(self):
        with self.assertRaisesRegex(Invalid, "quote"):
            check_proof("citation", {"source": "https://example.org", "read_on": "2026-08-17"}, 90)

    def test_a_citation_proof_needs_a_horizon(self):
        with self.assertRaisesRegex(Invalid, "horizon"):
            check_proof(
                "citation",
                {"source": "https://example.org", "quote": "the rate is 4 per cent",
                 "read_on": "2026-08-17"},
                None,
            )

    def test_a_good_citation_proof_passes(self):
        check_proof(
            "citation",
            {"source": "https://example.org", "quote": "the rate is 4 per cent",
             "read_on": "2026-08-17"},
            90,
        )

    def test_a_citation_horizon_of_zero_is_allowed(self):
        check_proof(
            "citation",
            {"source": "https://example.org", "quote": "the rate is 4 per cent",
             "read_on": "2026-08-17"},
            0,
        )

    def test_a_negative_citation_horizon_is_refused(self):
        with self.assertRaisesRegex(Invalid, "horizon"):
            check_proof(
                "citation",
                {"source": "https://example.org", "quote": "the rate is 4 per cent",
                 "read_on": "2026-08-17"},
                -5,
            )

    def test_a_derivation_proof_needs_premises(self):
        with self.assertRaisesRegex(Invalid, "premises"):
            check_proof("derivation", {"steps": "substitute and simplify"}, None)

    def test_a_derivation_proof_takes_its_premises_as_a_list(self):
        with self.assertRaisesRegex(Invalid, "list of claim ids"):
            check_proof("derivation", {"premises": "c_abc123", "steps": "simplify"}, None)

    def test_a_derivation_proof_needs_steps(self):
        with self.assertRaisesRegex(Invalid, "steps"):
            check_proof("derivation", {"premises": ["c_abc123"]}, None)

    def test_a_good_derivation_proof_passes(self):
        check_proof(
            "derivation",
            {"premises": ["c_abc123"], "steps": "substitute the condition number and simplify"},
            None,
        )

    def test_a_measurement_proof_needs_a_procedure(self):
        with self.assertRaisesRegex(Invalid, "procedure"):
            check_proof("measurement", {"observed_at": "2026-08-17T09:00:00Z"}, None)

    def test_a_measurement_proof_needs_the_time_it_was_observed(self):
        with self.assertRaisesRegex(Invalid, "observed_at"):
            check_proof("measurement", {"procedure": "read the gauge at the inlet"}, None)

    def test_a_good_measurement_proof_passes(self):
        check_proof(
            "measurement",
            {"procedure": "read the gauge at the inlet", "observed_at": "2026-08-17T09:00:00Z"},
            None,
        )


if __name__ == "__main__":
    unittest.main()
