---
name: implement-rust-task
description: Coordinate an approved Rust implementation through environment preflight, planning, isolated test-driven slices, independent attempt-scoped checks, safe application, and final verification. Use when an explicit Rust task with observable acceptance criteria is ready for end-to-end implementation with the implementation-coordinator workflow.
---

# Implement Rust Task

Coordinate the Run as its sole Coordinator. Keep judgment in the focused
skills and use the Coordination Tool for every shared-state transition.

## Load the workflow

Read [workflow and coordination rules](references/workflow.md) completely
before starting.

Never invoke Git or change version-control settings.

## Preserve the tool protocol

Resolve the `implementation-coordinator` executable from `PATH` or the suite's
recorded absolute path. Record the absolute Main Working Directory and use both
for every call:

```text
implementation-coordinator --repo MAIN --actor ROLE COMMAND OPTIONS
```

Treat JSON schema version 2 as a bounded control response. Read referenced
large values from their private, cleanup-tracked context artifacts; do not copy
their bodies into prompts or summaries. Preserve each complete
`allowed_next_actions` field when relaying or summarizing a result, and invoke
only an action it advertises. `pass`, `review`, and `fail` are workflow data; a
nonzero exit is a tool failure.

## Preflight the environment

Before `run-create`:

1. Confirm that Main is the intended crate or workspace root.
2. Honor its `rust-toolchain.toml` or `rust-toolchain` pin. Confirm that exact
   toolchain and its `rustfmt` and `clippy` components are installed.
3. In Main, run `cargo fmt --all -- --check` and
   `cargo clippy --workspace --all-targets -- -D warnings` with that toolchain.
4. Stop and report an unavailable component, malformed pin, or pre-existing
   failure; do not create a Run in an environment that cannot perform the
   workflow.

This preflight does not replace `run-baseline`; the Coordinator Tool still
owns and records the isolated baseline after Run creation.

## Coordinate the Run

1. Confirm that the request is an Approved Task: require explicit intended
   behavior and observable acceptance criteria. Return unresolved product
   decisions to discovery instead of deciding them during implementation.
2. Read the repository's documented rules and ADRs. Produce `review` for a
   direct conflict with the shared rules.
3. Pass the same Coordinator Command and Main path to every focused agent. Use
   `init --actor coordinator`, then `recover --actor coordinator` when
   advertised or required.
4. Invoke `plan-rust-task`. Keep its complete structured Work Plan, including
   the repository rules consulted, likely files, affected-package test
   commands, and every scientific Evidence Plan.
5. Obtain the user's approval before starting parallel Workers, changing a
   public interface, adding a dependency, or using an uncertain Test Boundary.
   Allow one obvious local slice to proceed without another approval.
6. Establish the Run with
   `run-create --actor coordinator --task TASK --acceptance ACCEPTANCE --plan PLAN`,
   passing the complete Approved Task, observable acceptance criteria, and
   approved Work Plan. The new Run remains in `baseline` state.
7. If the plan must change before any Work Slice exists, call
   `run-amend-plan --actor coordinator --run RUN --plan PLAN` only when it is
   advertised. A legal amendment preserves a passing baseline and revision
   history; after the first slice, use the review path instead.
8. Call `run-baseline --actor coordinator --run RUN`. Let the tool hold the
   Writer Lock and run `cargo check --workspace --all-targets` and
   `cargo clippy --workspace --all-targets -- -D warnings` in a Verification
   Copy. Do not create slices unless it returns `pass`. Report exact evidence
   for `fail`; for `review`, ask for `revise` or `stop` because `continue`
   cannot bypass a required baseline command.
9. Record the planned Work Slices and dependencies with
   `slice-add --actor coordinator`. Only after an approval required by step 6
   has been given, record it with `slice-approve --actor coordinator`.
10. Create each ready Worker Copy with `worker-copy --actor coordinator` and
    invoke `implement-rust-slice` there. Start independent slices in parallel
    only after the plan is approved. Require the Worker to account for every
    proposed path against the starting manifest; tool-generated files remain
    subject to Task Scope.
11. For every immutable Proposed Change, start `check-task-fit` and
    `check-rust-code` as separate Checking Agents. Also start
    `check-scientific-code` for mathematical, numerical, or statistical
    behavior. If Task Check finds that the Work Plan missed this mark, record
    `review` and add the Scientific Check before application. Create each
    logical assignment with
    `check-assign --actor coordinator --proposal PROPOSAL --kind KIND`.
    Hand that checker the returned active attempt ID and its private Checker
    Workspace descriptor, plus the Coordinator Command and Main path. Never
    give it a shared scratch directory or another checker's result. The logical
    assignment survives retries; `proposal-show` and `check-record` authenticate
    the specific attempt with `--attempt ATTEMPT`.
12. Read the combined outcome with
    `proposal-status --actor coordinator`. If any result is `review`, show all
    findings and ask the user to `continue`, `revise`, or `stop`, then record
    the decision for its review event with
    `review-resolve --actor coordinator`. `continue` retains the historical
    result and cannot bypass a required command, stale starting state, unsafe
    symbolic link, or incomplete recovery. Otherwise, if any result is `fail`,
    return all findings to the Worker. Permit at most two automatic Repair
    Attempts; turn another failure into `review`. Apply only after every
    failure is repaired and every review event is resolved.
    Treat an outstanding attempt's reported age only as elapsed time, never as
    proof that its agent is dead. If a current checker is known unable to
    finish, replace that attempt only with
    `check-reassign --actor coordinator --attempt ATTEMPT --reason REASON` and
    hand off the returned new attempt ID and private workspace. Never replace
    it with another `check-assign`, a direct database edit, or workspace reuse;
    the revoked attempt must remain historical and cannot record a result.
13. Apply one accepted proposal at a time with `apply --actor coordinator`.
    Let the tool hold the Writer Lock, recheck state and hashes, validate the
    proposal in an isolated Verification Copy, then save and apply only the
    checked file contents with crash recovery. A hash conflict requires a fresh
    Worker Copy; never reuse the stale proposal. Never edit the Main Working
    Directory around this command.
14. Follow the Tool Result after application: send a failed application check
    for repair, present `review` to the user, and schedule newly ready slices
    only after `pass`.
15. Invoke `verify-rust-task` after every Work Slice is applied. Let that skill
    call `run-finish --actor coordinator --status finished`, which holds the
    Writer Lock across final verification, evidence recording, cleanup, and the
    final Run state change.

## Report the outcome

Report the acceptance criteria delivered, applied Work Slices, exact
verification commands and results, unresolved findings, and one Commit
Suggestion per Work Slice. Keep every suggestion imperative, descriptive, at
most 72 characters, and without a trailing period. Suggest messages only;
never create commits.
