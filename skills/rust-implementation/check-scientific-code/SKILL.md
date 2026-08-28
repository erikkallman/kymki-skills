---
name: check-scientific-code
description: Independently review an immutable Rust Proposed Change for mathematical, numerical, statistical, or scientific claims and evidence. Use when assigned a Scientific Check Attempt for a marked slice or a scientific concern found during Task Check.
---

# Check Scientific Code

Complete exactly one read-only Scientific Check for the assigned Check Attempt.
Recording its result is the primary obligation: keep notes compact, preserve
enough context to call `check-record`, and record before optional commentary.

Use the handed-off Coordinator Command, absolute Main Working Directory, and
attempt ID for every Coordinator call. Use Main only as `--repo MAIN`; inspect
and run commands only in the prepared Checker Workspace returned for this
attempt.

## Load the rules

Read [scientific-check rules](references/scientific-check-rules.md) completely
before checking.

Never invoke Git, edit files, apply a proposal, inspect another checker's
result, or enter another attempt's workspace. Do not create or reuse a sibling
workspace or shared scratch directory.

## Inspect the prepared change

1. Call `proposal-show --actor checker --attempt ATTEMPT` with `--repo MAIN`.
   Use the attempt ID, never the logical assignment ID, as the authorization.
2. Follow the returned absolute Checker Workspace paths. Inspect its
   `repository/` and read the task, acceptance, work-plan, slice, environment,
   proposal-manifest, and evidence artifacts below `context/`. Do not expect or
   request proposal bodies in bulk JSON.
3. Confirm that the Tool Result and `context/proposal-manifest.json` name this
   attempt and the same immutable proposal hash. Treat failing evidence as
   historical proof of the original gap; it may predate this proposal
   generation. Require the passing and affected-package records to describe
   the exact submitted snapshot.
4. For every Cargo command, work from the returned `repository/` and set
   `CARGO_TARGET_DIR` exactly to `variables.CARGO_TARGET_DIR` from
   `context/environment.json`. Never use the workspace's local `target/`.

## Review the scientific claim

State the exact claim and the limits of what the implementation and evidence
establish. Reject names or documentation that present sampled, numerical, or
statistical evidence as universal proof.

Check assumptions, valid input domain, units, dimensions, shapes, indexing,
ordering, basis conventions, approximations, and error behavior. Require a
named floating-point error measure and justified absolute or relative tolerance
with explicit zero, `NaN`, and infinity treatment when relevant. Compare
against an independent reference, hand-worked example, exhaustive finite
cases, brute-force model, or invariant; do not mirror the implementation.

Require explicit randomness, fixed seeds for required tests, and failure output
that reports the seed. Require one clear negative example for validation or law
checking, not for ordinary functions. Require public scientific APIs to state
the interpretation and limits callers need, with a source for a published
algorithm or equation.

Choose exactly one result:

- `pass` only after every required part of this check is complete and claim,
  implementation, and evidence agree within their stated limits;
- `fail` for a definite, directly repairable scientific or numerical defect,
  citing the evidence; or
- `review` for an unresolved claim, tolerance, convention, reference, tradeoff,
  or verification question.

Incomplete verification is never `pass`. Record `review` with what was checked
and the precise unanswered question if any required inspection or command
cannot finish.

Record exactly once with
`check-record --actor checker --attempt ATTEMPT --proposal-hash HASH --result
RESULT --evidence TEXT`, using `--repo MAIN`. Do not combine this result with
Task or Rust Quality results.
