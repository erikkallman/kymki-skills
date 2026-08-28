# Coordination guide

## Contents

- [Scope](#scope)
- [Repository state](#repository-state)
- [Allowed actions](#allowed-actions)
- [Platform and repository-path boundary](#platform-and-repository-path-boundary)
- [Worker Copies](#worker-copies)
- [Proposed Changes](#proposed-changes)
- [Independent checks](#independent-checks)
- [One writer and recovery](#one-writer-and-recovery)
- [Provisional application](#provisional-application)
- [Storage and cleanup](#storage-and-cleanup)
- [Tool responses and invocation](#tool-responses)
- [Command execution boundary](#command-execution-boundary)
- [Command reference](#command-reference)

## Scope

The coordination rules prevent participating local agents from racing while
they prepare and apply Rust changes. They cover one Local Agent Group using one
repository and one Coordination Tool.

The guarantee does not cover an editor, script, or other process that writes
directly to repository files. The tool detects outside changes through hashes
where possible, but ordinary file locks cannot force unrelated programs to
cooperate.

The Implementation Skills and Coordination Tool never invoke Git, create
branches or worktrees, change `.gitignore`, or create commits.

## Repository state

One repository has one Runtime Directory:

```text
<repository>/.implementation-skills/
```

It holds the SQLite Coordination Database, Writer Lock, recovery data, and
saved originals. It is separate from the reusable `implementation-skills/`
source tree and excluded from every Worker Copy. The repository owner should
exclude runtime state from version control; the tool does not change version
control settings.

SQLite records every Run, Work Slice, proposal, check, review decision, and
recovery operation. SQLite transactions make each state update atomic. See
[SQLite atomic commit](https://sqlite.org/atomiccommit.html) for the underlying
transaction model.

## Allowed actions

The tool validates both the caller's purpose and the current state.

### Coordinator

The Coordinator may:

- create and finish Runs;
- record Work Plans and Work Slices;
- create Worker Copies;
- assign and combine checks;
- obtain the Writer Lock;
- apply, restore, or recover a Proposed Change; and
- run and record final verification.

Only Coordinator actions may modify the Main Working Directory.

### Worker

A Worker may only update its assigned Work Slice, record its test evidence, and
submit a Proposed Change. It cannot obtain the Writer Lock or modify the Main
Working Directory through the tool.

### Checking Agent

A Checking Agent may read its assigned immutable proposal and record exactly
one assigned Check Result with evidence. It cannot modify code, apply a
proposal, or read another agent's result before submitting its own.

These restrictions are workflow checks, not a security boundary between
processes using the same operating-system account.

## Platform and repository-path boundary

Version two is designed and tested for a local Unix-like filesystem and
repository-relative paths that are valid UTF-8. It preserves Unix file modes
and safe symbolic links there. On other platforms, ordinary files and
directories may work, but full permission and symbolic-link reproduction are
not part of the Coordination Guarantee; an unsupported entry must stop the
operation rather than be copied approximately.

The names `.git`, `.implementation-skills`, and every path component named
`target` are reserved from Worker and Verification Copies. A project that uses
one of those names for required source or data must rename it or return
`review`.

## Worker Copies

Create a Worker Copy as an ordinary filesystem copy in a temporary directory.
The Coordination Tool holds the Writer Lock while it recovers unfinished
writes, scans and hashes the repository, copies it, and records the manifest.
Copy file contents; never use hard links or Git.

Exclude:

- `.git`;
- every Rust `target` directory; and
- the Runtime Directory.

A safe relative symbolic link remains relative. An absolute link to an included
repository path is rewritten to the matching path inside the Worker Copy. A
broken link, a link outside the repository, or a link into `.git`, `target`, or
the Runtime Directory produces `review` before work starts. A Worker Copy must
not contain any link that can write back into the Main Working Directory.

Record the content hash and path kind of the starting files. This preserves
uncommitted user files while providing the exact state against which a proposal
will later be checked.

## Proposed Changes

A Proposed Change contains only the paths a Worker adds, changes, or deletes,
together with:

- the starting state and hashes;
- exact new contents;
- file type and required permissions;
- failing and passing test evidence;
- one fresh affected-package test result; and
- one Commit Suggestion.

Once submitted, its contents are immutable and identified by a content hash.
Any repair creates a new proposal and invalidates earlier Check Results.

The failing evidence is historical proof that the original behavior was
missing and may be reused for later repair generations. Each proposal
generation needs a new passing record after the preceding evidence watermark
and a later package record. Those records and the submitted Worker Copy must
have the same canonical Worker Snapshot hash. Editing submitted content after
either record requires fresh passing and package evidence.

Before application:

- a changed or deleted path must match the Worker's starting hash and kind;
- a newly added path must still be absent; and
- any other path-kind or content mismatch produces `review`.

The tool never attempts an automatic text merge. A mismatch invalidates the
proposal and Worker Copy; `continue` cannot reuse them. Create a fresh Worker
Copy from the current state or stop the Run. Workers that target different
files may run concurrently, but accepted proposals are still applied one at a
time.

## Independent checks

Task and Rust checks always run. The Scientific Check runs for every
mathematical, numerical, or statistical Work Slice. The Work Plan records this
need, and the Task Checking Agent returns `review` if actual proposal content
shows that the mark is missing. Checking Agents receive the same proposal hash,
the task and slice, test evidence, documented project rules, and only the guide
needed for their check.

Combine all results as follows:

1. any `review` pauses for the user and shows every finding;
2. otherwise, any `fail` returns the proposal for repair; and
3. application is allowed only after every failure is repaired and every
   review event has a recorded resolution.

A Work Slice gets at most two automatic Repair Attempts across its successive
proposal generations. Another `fail` becomes `review`.

Each proposal and check kind has one logical Check Assignment. `check-assign`
creates a replaceable Check Attempt and a private Checker Workspace containing
an immutable repository plus exact context artifacts. The attempt ID, not the
logical assignment ID or elapsed time, authorizes `proposal-show` and
`check-record`. A Coordinator replaces an outstanding attempt only with
`check-reassign`; promotion atomically revokes the old attempt. Attempt age is
diagnostic information and never proves that an agent is dead.

Checking Agents inspect only their returned workspace. They read task, plan,
slice, manifest, evidence, and environment files below its `context/`
directory, run commands in its `repository/`, and set `CARGO_TARGET_DIR` to the
absolute value in `context/environment.json`. They never share repository or
ordinary scratch paths. A checker that cannot finish records `review` with the
unanswered question; incomplete work is never `pass`.

At `review`, the user may `continue`, `revise`, or `stop`. The decision is
stored against the specific review event, and the original result stays in
history. `continue` resolves a judgment but cannot replace a required compiler
or test result. It is unavailable for a stale starting state, unsafe symbolic
link, or incomplete recovery; those conditions require a fresh copy, a
corrected path, completed recovery, or `stop`.

## One writer and recovery

Use an operating-system Writer Lock and SQLite recovery data for different
purposes:

- the Writer Lock provides exclusive access for repository snapshots,
  validation, file operations, recovery, and final verification;
- SQLite records exactly what must be restored after an interruption.

The lock is held for the complete Worker Copy snapshot, the complete proposal
validation and apply, every recovery, and final verification through the
Run-finish transaction. It has no time-based expiry and another Coordinator
cannot steal it. The operating system releases it when the owning process
exits. A waiting process may report the recorded owner but must keep waiting;
contention is not a workflow `review`.

Rust's file-lock documentation notes that lock behavior is platform-specific
and does not replace application-level coordination:
[`std::fs::File` locking](https://doc.rust-lang.org/stable/std/fs/struct.File.html).

After obtaining the lock, every Coordinator rechecks and claims the current
SQLite state, then checks for an unfinished Recovery Record. It restores and
verifies saved originals before starting another operation. This avoids acting
on state read before another Coordinator finished.

## Provisional application

Applying a proposal is provisional:

1. acquire the Writer Lock, recover unfinished writes, and recheck the current
   proposal generation;
2. confirm every starting hash, path kind, and ancestor path;
3. create an isolated Verification Copy from the current Main Working
   Directory and apply the proposal there;
4. run the stored compiler command, warning-strict Clippy, `cargo test --doc`,
   and the focused test in the Verification Copy;
5. if they pass, save every affected Main Working Directory path and write a
   Recovery Record;
6. apply the checked contents without following symbolic-link ancestors;
7. verify the target hashes and atomically mark the proposal applied; and
8. only then remove recovery contents and the Verification Copy.

The compiler command directly runs `cargo check --all-targets`. Documented
workspace flags may broaden that command but cannot replace or narrow it. A
completed required validation command that reports a problem returns `fail`
with its output. A command that cannot run returns `review`. Neither result
changes the Main Working Directory. An interruption during the short final
write leaves recovery data for the next Coordinator, which restores and
verifies the saved paths before doing more work.

Final verification follows the same isolation rule. `run-finish` holds the
Writer Lock from recovery and state recheck through all standard and
repository-specific commands in a Verification Copy, evidence recording,
cleanup, and the final Run state change. If final verification fails, the Run
remains active so the Coordinator can add a small repair Work Slice.

## Storage and cleanup

SQLite stores exact file bytes only while a proposal or recovery operation is
active. It does not store a full repository copy.

When a Run finishes and no recovery is pending, remove its temporary Worker
Copies, Checker Workspaces, Proposal Snapshots, Run Cargo target cache, and
stored file contents. Retain:

- the Approved Task and Work Plan;
- state changes and user decisions;
- commands, test evidence, and Check Results; and
- proposal and starting-state hashes.

This keeps completed work inspectable without retaining duplicate source
contents indefinitely.

## Tool responses

Agent-facing output is versioned JSON. Human-facing output is short text. A
JSON Tool Result includes:

- schema version;
- current workflow state;
- relevant Run, slice, proposal, and check identifiers;
- evidence references; and
- actions allowed from the current state.

`pass`, `review`, and `fail` are normal workflow data in a successful response.
A nonzero process exit code means the command itself was invalid or could not
complete; it does not represent an ordinary check result.

Version-two JSON uses these top-level fields:

- `schema_version`;
- `outcome`;
- `state`;
- relevant identifiers;
- `evidence_refs`; and
- `allowed_next_actions`.

The complete JSON line, including its newline, is at most 16 KiB. Large exact
values remain in SQLite or cleanup-tracked context artifacts and appear as
size-and-hash references. Preserve `allowed_next_actions` when summarizing a
Tool Result and invoke only an action it advertises.

The default output is JSON. Global `--human` requests the concise text view, and
global `--repo PATH` selects the protected repository.

## Tool invocation

Build `coordinator/Cargo.toml` before using the suite, then make the
`implementation-coordinator` executable available on `PATH` or record its
absolute path. The entry skill passes that same Coordinator Command and the
absolute Main Working Directory to every Worker and Checking Agent.

Every workflow command explicitly supplies `--repo MAIN`, including commands
run while the current directory is a Worker Copy or Checker Workspace. Never
infer the protected repository from an agent's current directory. The
`worker-copy` result identifies the protected repository. `check-assign`
returns the logical assignment ID, active attempt ID, and prepared workspace
descriptor so a focused agent can verify its handoff before recording state.

## Command execution boundary

Version two runs only direct `cargo`, `rustc`, and `rustdoc` commands. It parses
the executable and arguments without a shell and rejects Git, shell programs,
environment wrappers, unknown executables, and arguments that point outside the
Verification Copy. Cargo output is directed to that copy and caller-supplied
compiler executable, compiler-wrapper, and compiler-flag environment variables
are removed. A required repository check outside this boundary produces
`review`; the tool does not silently skip it.

This is command confinement, not an operating-system sandbox. Repository or
user Cargo configuration, Cargo dependencies, build scripts, tests, and other
project programs may themselves start external programs. A configuration or
program that independently chooses an absolute path into the Main Working
Directory is outside the Coordination Guarantee, just like any other
uncoordinated direct writer. The Verification Copy contains ordinary relative
writes and generated files. Tool-run verification sets `CARGO_TARGET_DIR` to
one owned cache outside every disposable copy for the active Run. Checker
commands use that same path only through their `environment.json`; source and
ordinary scratch remain private.

## Command reference

The command set is intentionally small:

| Command | Purpose |
| --- | --- |
| `init` | Create or open repository coordination state. |
| `run-create` | Store an Approved Task and Work Plan in a baseline-gated Run. |
| `run-amend-plan` | Replace the plan before the first slice and append a revision. |
| `run-baseline` | Verify the starting compiler and warning state under the Writer Lock. |
| `slice-add` | Add one planned Work Slice. |
| `slice-approve` | Record approval for a slice that requires it. |
| `worker-copy` | Create the assigned isolated Worker Copy. |
| `evidence-record` | Record test or validation evidence. |
| `proposal-submit` | Submit an immutable Proposed Change. |
| `check-assign` | Assign one independent check. |
| `check-reassign` | Replace one outstanding Check Attempt and revoke it atomically. |
| `proposal-show` | Read the assigned proposal. |
| `check-record` | Record one Check Result and its evidence. |
| `proposal-status` | Combine and show required Check Results. |
| `review-resolve` | Record `continue`, `revise`, or `stop`. |
| `apply` | Provisionally apply and verify an accepted proposal. |
| `recover` | Restore an unfinished file operation. |
| `run-finish` | Verify under the Writer Lock, then finish and clean up safely. |
| `run-show` | Inspect retained Run state and evidence. |

Every workflow command requires an explicit `--actor coordinator`,
`--actor worker`, or `--actor checker`, including read-only inspection
commands. The tool checks that the selected actor is allowed to perform the
requested action. Use the executable's `--help` output for command-specific
arguments; skills must not infer or bypass them.
