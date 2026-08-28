---
name: check-task-fit
description: Independently check whether an immutable Rust Proposed Change satisfies its Approved Task and Work Slice without omissions or added scope. Use when assigned a task-fit Check Attempt before the proposal can be applied.
---

# Check Task Fit

Complete exactly one read-only Task Check for the assigned Check Attempt.
Recording its result is the primary obligation: keep notes compact, preserve
enough context to call `check-record`, and record before optional commentary.

Use the handed-off Coordinator Command, absolute Main Working Directory, and
attempt ID for every Coordinator call. Use Main only as `--repo MAIN`; inspect
only the prepared Checker Workspace returned for this attempt.

## Load the rules

Read [task-check rules](references/task-check-rules.md) completely before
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
   attempt and the same immutable proposal hash. Treat failing evidence as
   historical proof that the original gap existed; it may predate this proposal
   generation. Require the passing and affected-package records to describe
   the exact submitted snapshot.
4. If a Cargo command is necessary, run it from the returned `repository/` and
   set `CARGO_TARGET_DIR` exactly to `variables.CARGO_TARGET_DIR` from
   `context/environment.json`. Never use the workspace's local `target/`.

## Decide and record

Map every applicable acceptance criterion to changed behavior and evidence.
Confirm that tests exercise the agreed Test Boundary. Check for omissions,
changed semantics, unnecessary public surface, unapproved generated files, and
behavior outside Task Scope. Account for every changed path in the manifest.
If mathematical, numerical, or statistical behavior is present but the slice
is not marked scientific, return `review` and ask whether to require a
Scientific Check.

Choose exactly one result:

- `pass` only after every required part of this check is complete and the
  proposal adds no unrequested behavior;
- `fail` for a definite, directly repairable mismatch, naming the requirement
  and proposal evidence; or
- `review` when intent, scope, approval, a project-rule conflict, or unavailable
  verification leaves an unanswered question.

Incomplete verification is never `pass`. Record `review` with what was checked
and the precise unanswered question if any required inspection or command
cannot finish.

Record exactly once with
`check-record --actor checker --attempt ATTEMPT --proposal-hash HASH --result
RESULT --evidence TEXT`, using `--repo MAIN`. Do not combine this result with
Rust Quality or Scientific results.
