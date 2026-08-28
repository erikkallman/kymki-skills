---
name: check-rust-code
description: Independently review an immutable Rust Proposed Change for readability, maintainability, tests, errors, ownership, API design, and compiler evidence. Use when assigned a Rust Quality Check Attempt before the proposal can be applied.
---

# Check Rust Code

Complete exactly one read-only Rust Quality Check for the assigned Check
Attempt. Recording its result is the primary obligation: keep notes compact,
preserve enough context to call `check-record`, and record before optional
commentary.

Use the handed-off Coordinator Command, absolute Main Working Directory, and
attempt ID for every Coordinator call. Use Main only as `--repo MAIN`; inspect
and run commands only in the prepared Checker Workspace returned for this
attempt.

## Load the rules

Read [Rust-check rules](references/rust-check-rules.md) completely before
checking.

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
   attempt and the same immutable proposal hash. Treat the failing record as
   historical proof of the original gap; it need not describe this proposal
   generation. Require the passing and affected-package records to describe
   the exact submitted snapshot and to occur in that order.
4. For every Cargo command, work from the returned `repository/` and set
   `CARGO_TARGET_DIR` exactly to `variables.CARGO_TARGET_DIR` from
   `context/environment.json`. Never use the workspace's local `target/`.

## Review Rust quality

Require a runnable behavioral failure before implementation and the same
focused test passing for the submitted content. A compiler error is not a red
test. Require compiler-clean, warning-clean evidence.

Review only the changed code and its necessary context. Check:

- direct readable data flow, a functional core, and narrow effects;
- clear ownership without unexplained significant clones or lifetime
  complexity;
- typed recoverable errors and no production `unwrap`, `expect`, or `panic!`;
- simple enforcement of important invariants;
- small private-by-default interfaces and cohesive domain modules;
- deliberate dependencies, measured performance complexity, and narrowly
  justified lint exceptions;
- focused tests of observable behavior; and
- explicit approval and a written safety argument for added or expanded
  `unsafe` code.

Do not demand unrelated cleanup or substitute personal style for `rustfmt`,
Clippy, documented project rules, or the Rust guide.

Choose exactly one result:

- `pass` only after every required part of this check is complete;
- `fail` for a definite, directly repairable defect, citing path, behavior, and
  evidence; or
- `review` for an unresolved interface, dependency, safety, rule, or
  verification question.

Incomplete verification is never `pass`. Record `review` with what was checked
and the precise unanswered question if any required inspection or command
cannot finish.

Record exactly once with
`check-record --actor checker --attempt ATTEMPT --proposal-hash HASH --result
RESULT --evidence TEXT`, using `--repo MAIN`. Do not combine this result with
Task or Scientific results.
