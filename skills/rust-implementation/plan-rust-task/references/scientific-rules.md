# Scientific planning rules

Mark a slice scientific when it makes or changes a mathematical, numerical,
statistical, stochastic, or domain-science claim. State its Evidence Plan in
terms another agent can independently check:

1. Name the exact claim, assumptions, valid input domain, and conventions.
2. Choose evidence that matches the claim: exact or exhaustive finite checks,
   a hand-worked example, invariant, independent trusted calculation,
   alternative formulation, brute-force model, or a specified statistical
   test.
3. State what the evidence does not establish. Never present sampled or
   floating-point evidence as universal proof.
4. For floating point, name the error measure, justify absolute or relative
   tolerances, and cover behavior near zero, `NaN`, and infinity.
5. Keep expected values independent of the implementation. A retained simple
   reference may check an optimized implementation.
6. Pass randomness explicitly. Give required tests fixed seeds and require
   failure output to report the seed. Specify population, sample count,
   statistic, acceptance rule, and false-rejection risk for statistical tests.
7. Add one clear Negative Example when rejection is the behavior of a
   validator or law checker; do not add artificial invalid cases to ordinary
   functions.
8. Require public scientific APIs to document meaning, units, dimensions,
   shapes, indexing, ordering, bases, approximations, error behavior,
   tolerances, reproducibility, stability limits, and algorithm sources where
   applicable.

Prefer the concrete numeric type required by the task, usually `f64`. Do not
plan speculative scalar generics. Treat a new numeric crate like any other new
direct dependency: justify and request approval.
