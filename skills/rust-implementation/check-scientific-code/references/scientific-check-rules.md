# Scientific Check rules

## Attempt and evidence integrity

Use the active attempt ID for `proposal-show` and `check-record`. Inspect only
the returned private `repository/` and `context/` artifacts. Confirm that the
attempt, manifest, and proposal hash agree. Never edit, invoke Git, read another
checker's result, or enter another workspace.

Treat failing evidence as historical proof of the original behavioral gap.
Require focused passing and later affected-package evidence for the exact
submitted Worker Snapshot. Run Cargo only in `repository/` with
`CARGO_TARGET_DIR` set exactly from `context/environment.json`.

## Match evidence to the claim

State the exact mathematical, numerical, statistical, or scientific claim,
its assumptions, valid input domain, and limits. Accept evidence appropriate
to that claim: exact or exhaustive finite checks, a hand-worked example,
invariants, an independent trusted calculation, an alternative formulation,
a brute-force model, or a statistical test with a stated model and rule. Do
not accept sampled or floating-point evidence as universal proof.

Check:

- concrete numeric types match the task and speculative scalar genericity is
  absent;
- units, dimensions, shapes, indexing, ordering, bases, valid inputs,
  approximations, and typed errors are explicit;
- floating-point comparisons name an error measure and justify absolute or
  relative tolerances, including near-zero, `NaN`, and infinity behavior;
- expected values are independent of the implementation rather than a copy of
  its algorithm;
- required random tests use explicit fixed seeds and report them on failure;
- statistical tests state population/generator, sample count, statistic,
  acceptance rule, and false-rejection risk;
- a validator or law checker has one clear Negative Example when rejection is
  the behavior; and
- public scientific APIs document interpretation, limits, conventions,
  reproducibility, stability, and sources for published methods.

Record `pass` only when claim, implementation, and completed evidence agree
within the stated limits. Record `fail` for a definite repairable scientific or
numerical defect. Record `review` for an unresolved claim, convention,
tolerance, independent reference, dependency, tradeoff, or command that cannot
finish. State what was checked and the precise unanswered question; incomplete
verification is never `pass`, and recording the result is the primary
obligation.
