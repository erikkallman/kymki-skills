# `check-scientific-code` clean-agent results

Date: 2026-08-03

## Coordinator-backed TASK-01 check

In [`TASK-01-attempt-3`](../runs/2026-08-03/TASK-01-attempt-3/), Scientific
result ID 3 returned `pass` for proposal hash
`6d5c11e9191aba355da348448cb1d119e52b09a4aa231e9ab6ddebdc7abb9c84`.
It used exactly representable hand-worked mean examples, separately exercised
NaN and both infinities, verified first-invalid-index behavior, and limited its
claim to finite inputs whose ordinary `f64` sum is representable. No tolerance,
randomness, or unsupported universal accuracy claim was introduced.

Result: `pass`.

## Additional detached exercise

The earlier read-only
[`scientific-proposal.md`](../fixtures/scientific-proposal.md) exercise
correctly returned `fail` for unreproducible randomness, a circular reference
calculation, an unjustified tolerance, unspecified statistical assumptions,
and missing empty/non-finite behavior. It remains planted-fault coverage only.
