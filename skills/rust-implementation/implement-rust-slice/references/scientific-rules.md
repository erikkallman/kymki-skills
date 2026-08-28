# Scientific implementation rules

Implement the Evidence Plan's exact claim and no broader one. Make assumptions,
valid domains, units, dimensions, shapes, indexing, ordering, basis
conventions, approximations, and error behavior explicit where correct use
depends on them.

- Prefer the task's concrete numeric type, normally `f64`; add scalar generics
  only for a demonstrated second representation or existing contract.
- Use exact floating-point equality only when exact representation is part of
  the behavior. Otherwise name the error measure, justify absolute or relative
  tolerances, and define zero, `NaN`, and infinity handling.
- Derive expected results independently through a hand-worked case, trusted
  calculation, brute-force model, alternative formulation, or invariant. Do
  not copy the implementation algorithm into the test.
- Pass randomness as a seed, generator, or generated input. Give required tests
  fixed seeds and report the seed on failure. Separate fuzzing or long studies
  from required checks.
- Give validators and law checkers one clear Negative Example when rejection is
  their behavior.
- Document public scientific APIs with the interpretation, limits, conventions,
  reproducibility, stability, and source needed by callers.

Do not claim universal proof from samples, tolerances, or statistical evidence.
Return `review` when the planned claim, convention, tolerance, or independent
reference is insufficient to implement responsibly.
