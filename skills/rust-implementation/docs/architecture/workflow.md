# Implementation workflow

This is the end-to-end version-two workflow. The
[coordination guide](../guides/coordination.md) is authoritative for shared
state, file safety, and recovery. The [testing guide](../guides/testing.md) is
authoritative for test evidence and validation commands.

## Contents

- [Confirm the task and recover](#1-confirm-the-task-and-recover)
- [Create the Work Plan](#2-create-the-work-plan)
- [Create the Run and verify the baseline](#3-create-the-run-and-verify-the-baseline)
- [Implement one Work Slice](#4-implement-one-work-slice)
- [Check the Proposed Change](#5-check-the-proposed-change)
- [Resolve review](#6-resolve-review-when-needed)
- [Apply one checked proposal](#7-apply-one-checked-proposal)
- [Verify the complete task](#8-verify-the-complete-task)

## 1. Confirm the task and recover

The Coordinator confirms that:

- the request is an Approved Task;
- repository rules and relevant decisions have been read;
- acceptance criteria are observable;
- no unfinished file operation needs recovery.

Unclear behavior or conflicting rules produce `review` before implementation
starts. The Coordination Tool restores an unfinished operation before planning
against the Main Working Directory.

## 2. Create the Work Plan

The planner returns a versioned document using the
[Work Plan format](../guides/work-plan.md) and divides the task into the
smallest useful vertical Work Slices. Each slice names:

- one observable behavior;
- its Test Boundary;
- dependencies on other slices;
- likely files;
- the exact focused and affected-package test commands;
- whether it contains mathematical, numerical, or statistical behavior and
  therefore requires a Scientific Check; and
- an Evidence Plan when it makes a scientific claim.

A slice may cross modules or layers. It must not be reduced to an isolated file
task that cannot demonstrate behavior.

One obvious local slice may proceed directly. The Coordinator presents the
plan and waits for approval before starting parallel Workers, changing a public
interface, adding a dependency, or using an uncertain Test Boundary.

## 3. Create the Run and verify the baseline

`run-create` stores the complete approved Work Plan and creates the Run in
`baseline` state. Before any Work Slice can be added, `run-baseline` holds the
Writer Lock, creates a Verification Copy, and runs:

```text
cargo check --workspace --all-targets
cargo clippy --workspace --all-targets -- -D warnings
```

A pass moves the Run to `active`. A completed failure records `fail` and leaves
the Run in `baseline-fail`, where the exact check can be retried after the
starting repository is repaired. A command that cannot start or a repository
that cannot be copied safely records `review`; `continue` cannot bypass this
gate. No baseline result changes the Main Working Directory.

Before the first Work Slice is recorded, `run-amend-plan --run ID --plan TEXT`
may replace the current nonempty Work Plan while preserving the Run state and
baseline evidence. Each amendment appends a numbered Plan Revision. Amendment
is unavailable once a slice exists, while an operation is pending, or while a
review is open; a concurrent first `slice-add` and amendment take one atomic
order.

## 4. Implement one Work Slice

The Coordination Tool acquires the Writer Lock, recovers unfinished writes,
and creates and records a consistent Worker Copy from the current repository
state before releasing the lock. The Worker then:

1. adds the smallest test that expresses the missing behavior;
2. runs it and records a runnable failure;
3. writes only enough code to make that test pass;
4. improves names, clarity, or duplication without adding behavior;
5. removes every unapproved generated path;
6. records the focused test passing and then the affected-package test against
   the exact unchanged Worker Snapshot it will submit; and
7. submits an immutable Proposed Change with one Commit Suggestion.

The Commit Suggestion is an imperative subject of at most 72 characters with
no trailing period, unless the repository documents another convention. The
suite suggests it but never runs Git.

## 5. Check the Proposed Change

Task and Rust Checking Agents always run. A Scientific Checking Agent also runs
for mathematical, numerical, or statistical behavior. If actual proposal
content shows that the Work Plan missed this mark, the Task Checking Agent
returns `review` and the Scientific Check is added.

The checks run independently and in parallel against separate private copies of
the same immutable Proposal Snapshot. `check-assign` returns a logical
assignment ID, an active attempt ID, and a Checker Workspace descriptor. A
checker reads the exact task, plan, slice, manifest, evidence, and environment
artifacts from that workspace, runs only inside its `repository/`, and uses the
provided `CARGO_TARGET_DIR`. It records `pass`, `review`, or `fail` with
specific evidence using the attempt ID. If it cannot finish, it records
`review` with the unanswered question; incomplete verification is not `pass`.

Attempt age is informational. If a checker must be replaced, the Coordinator
uses `check-reassign --attempt ID --reason TEXT`; the replacement becomes
current and the old attempt is revoked atomically. A changed proposal receives
a new hash and all required checks run again.

The Coordinator waits for every result and combines them in this order:

1. any `review` pauses for the user and shows all findings;
2. otherwise, any `fail` returns the proposal to the Worker; and
3. application waits until every failure is repaired and every review event
   has a recorded resolution.

The Work Slice gets at most two automatic Repair Attempts across new proposal
generations. A later `fail` becomes `review`.

## 6. Resolve review when needed

The user chooses one recorded response:

- `continue` resolves the stated judgment without rewriting its historical
  result as `pass`;
- `revise` gives direction for a new proposal and fresh checks; or
- `stop` ends the Run without applying the proposal.

`continue` cannot replace missing compiler or test evidence and cannot make a
failed required command pass. It also cannot reuse a stale proposal or bypass
an unsafe symbolic link or incomplete recovery. Those conditions require a
fresh Worker Copy, a corrected path, completed recovery, or `stop`.

## 7. Apply one checked proposal

Only the Coordinator applies a proposal, and proposals are applied one at a
time. Before writing, the tool confirms that every target path still matches
the state seen by the Worker. A mismatch returns `review`; the tool never
attempts an automatic text merge. The stale proposal and Worker Copy are
invalidated, so the next attempt starts from a fresh Worker Copy.

While holding the Writer Lock, the tool first applies the proposal to an
isolated Verification Copy of the current Main Working Directory. It runs the
stored compiler command,
`cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --doc`,
and the focused test there. The compiler command directly runs
`cargo check --all-targets`; documented workspace flags may broaden that
command but cannot replace or narrow it.

All tool-run Cargo verification uses the active Run's owned target cache
outside the disposable Verification Copy. The copy still owns its source and
ordinary scratch files.

- All pass: save the affected Main Working Directory paths, write a Recovery
  Record, apply the checked contents, verify their hashes, and atomically keep
  the change.
- A completed check fails: leave the Main Working Directory unchanged and
  return `fail`.
- A check cannot run: leave the Main Working Directory unchanged and return
  `review`.
- The process stops during the final write: the next Coordinator restores the
  unfinished operation before doing new work.

## 8. Verify the complete task

After all accepted proposals are applied, `run-finish` acquires the Writer
Lock, recovers unfinished writes, rechecks that the Run is current, and creates
an isolated Verification Copy. It runs:

```text
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
cargo test --doc
```

It also runs documented repository checks. The lock remains held while the
tool records all evidence, cleans temporary contents, and atomically marks the
Run finished. Another Run cannot apply a change between verification and that
state change. Direct command paths and Cargo output remain inside the
Verification Copy except for the explicit Run Cargo target cache. This is not
an operating-system sandbox: repository or user
Cargo configuration and a project program that independently writes an
absolute Main Working Directory path remain outside the Coordination
Guarantee.

If a final command fails, the Run remains active and the Coordinator creates a
small repair Work Slice. The final report connects each acceptance criterion to
evidence, lists the suggested commit messages, and states any limits or
unresolved review decisions. It does not create commits.
