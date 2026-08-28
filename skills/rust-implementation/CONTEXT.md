# LLM Implementation Skills

This context names the concepts used to coordinate LLM coding agents that
implement approved work as small, testable changes.

## Language

**Implementation Skills**:
A composable set of skills that guides LLM coding agents from an approved Rust
task to verified code changes.
_Avoid_: code-style guide, autonomous developer

**Approved Task**:
A task whose intended behavior and observable acceptance criteria are explicit
enough that implementation does not require unresolved product decisions.
_Avoid_: vague request, idea

**Implementation Starting Point**:
The point at which an Approved Task enters the Implementation Skills. Discovery
and specification happen before this point.
_Avoid_: project lifecycle

**Coordinator**:
The sole agent allowed to apply changes to the Main Working Directory. It owns
the work graph, change order, final verification, and the Coordination Tool
commands that create, apply, restore, or finish work.
_Avoid_: manager, lead agent

**Worker**:
An agent that operates on an isolated Worker Copy and returns a Proposed Change
with test results. Coordination Tool commands let it update only its assigned
Work Slice and never the Main Working Directory.
_Avoid_: subagent, coder

**Checking Agent**:
An agent that reads one assigned Proposed Change and records one Task Check,
Rust Quality Check, or Scientific Check with evidence. It cannot change code or
apply a Proposed Change, and it cannot see another Checking Agent's result
before submitting its own.
_Avoid_: Worker, general reviewer

**Check Assignment**:
The durable obligation to perform one check kind for one Proposed Change. Each
proposal has at most one Check Assignment for each required kind.
_Avoid_: checker credential, retry

**Check Attempt**:
One replaceable authorization to satisfy a Check Assignment. An attempt has its
own identity and lifecycle, so replacing it can invalidate the old Checking
Agent without creating a second logical obligation.
_Avoid_: Check Assignment, heartbeat, lease

**Checker Workspace**:
A private `0700` repository copy created from one immutable Proposal Snapshot
for one Check Attempt, plus exact task, plan, slice, manifest, evidence, and
environment context artifacts. The Coordination Tool chooses and owns its
path. It prevents accidental shared scratch state between local agents but is
not an operating-system security boundary.
_Avoid_: Worker Copy, shared review directory

**Main Working Directory**:
The repository directory where the Coordinator applies accepted changes.
_Avoid_: main branch, shared working tree

**Worker Copy**:
An isolated filesystem copy of the relevant repository state, created in a
temporary directory without Git while the Writer Lock is held. It excludes
`.git`, Rust `target` directories, and Coordination Tool state. Safe relative
symbolic links remain relative; an absolute link to a repository path is
rewritten to the matching Worker Copy path. Broken links and links outside the
repository or into excluded paths require `review`. File hashes record the
exact state from which the Worker started.
_Avoid_: branch, worktree

**Worker Snapshot**:
A canonical manifest of the Worker Copy when evidence is recorded. It covers
sorted relative paths, entry kinds, modes, file-content hashes, and logical
symbolic-link targets while excluding the same reserved paths as repository
copying. Passing and package evidence for one proposal must name the same
Worker Snapshot.
_Avoid_: command output, proposal hash

**Proposal Snapshot**:
The immutable, complete repository captured from the Worker Copy when a
Proposed Change is submitted. Its manifest must equal the passing and package
Worker Snapshot used by that proposal. Every Checking Agent for the proposal
starts from an independent copy of this snapshot; it is removed only after the
proposal and every dependent Check Attempt are terminal.
_Avoid_: changed-file list, Main Working Directory

**Proposed Change**:
The files a Worker wants the Coordinator to apply, together with the starting
file hashes and test results. Before applying it, the Coordinator confirms that
every added, changed, or deleted target still matches the state seen by the
Worker. A mismatch produces `review`; the Coordination Tool never attempts an
automatic text merge. Its content is immutable once submitted and identified
by a content hash. SQLite stores exact bytes and required file metadata only
while the proposal is active.
_Avoid_: commit, pull request

**One-Writer Rule**:
The rule that only the Coordinator may modify the Main Working Directory.
Workers can run at the same time, but their Proposed Changes are checked and
applied one at a time.
_Avoid_: file locking, concurrent editing

**Work Slice**:
The smallest schedulable unit of implementation: one observable behavior,
tested through an agreed Test Boundary, implemented minimally, and returned as
one Proposed Change with test results and a suggested commit message.
_Avoid_: file task, horizontal layer

**Test Boundary**:
The observable interface through which a Work Slice is driven and verified
without depending on its private implementation.
_Avoid_: private function, test hook

**Cleanup Step**:
A short pass after a Work Slice's new test passes that improves the changed
code's names, clarity, or duplication without adding behavior or widening the
slice. It also removes unapproved generated paths. The Worker completes this
step before recording the passing and package evidence for submitted content.
_Avoid_: unrelated cleanup, broad rewrite

**Entry Skill**:
The user-started skill that receives an Approved Task and coordinates the full
implementation process.
_Avoid_: master agent, workflow engine

**Focused Skill**:
A reusable skill that performs one part of implementation, such as splitting
work, implementing a Work Slice, checking scientific correctness, or reviewing
a Proposed Change.
_Avoid_: agent role, phase document

**Version-Two Skill Set**:
The seven published skills: `implement-rust-task`, `plan-rust-task`,
`implement-rust-slice`, `check-task-fit`, `check-rust-code`,
`check-scientific-code`, and `verify-rust-task`. Coordination and shared-state
changes remain commands in the Coordination Tool rather than reasoning-based
skills.
_Avoid_: one skill per tool command, single all-purpose skill

**Suite Layout**:
The portable `rust-implementation/` family containing seven directly
discoverable, self-contained skill directories, family documentation, one Rust
`coordinator` crate, and evaluation scenarios. Each skill owns the one-level
references it requires at execution time.
_Avoid_: nested undiscoverable skills, runtime links outside a skill

**Reference Guide**:
Detailed rules that a Focused Skill loads from its own one-level
`references/` directory when the current work needs them. Family documents may
remain broader design sources but are not runtime dependencies.
_Avoid_: deep reference chain, always-loaded prompt

**Coordination Tool**:
The deterministic Rust program that manages the SQLite database, Worker Copies,
file hashes, an operating-system file lock, and safe application of Proposed
Changes. Skills decide what work to do; the Coordination Tool enforces
shared-state rules. Skills consume its versioned JSON output, while people may
request concise text output.
_Avoid_: coordination skill, shell convention

**Coordinator Command**:
The resolved `implementation-coordinator` executable used by the Entry Skill
and handed to each focused agent together with the absolute Main Working
Directory. Every invocation explicitly supplies `--repo MAIN`; an agent never
uses its current directory to guess which Coordination Database to update.
_Avoid_: unqualified subcommand, Worker Copy database

**Tool Result**:
The versioned response from a Coordination Tool command. It contains the
current workflow state, relevant identifiers, evidence references, and allowed
next actions. `pass`, `review`, and `fail` are Tool Result data; a nonzero
process exit code means the command itself failed or was invalid. Version-two
JSON, including its trailing newline, is at most 16 KiB; exact large values stay
in SQLite or a cleanup-tracked tool-owned context artifact.
_Avoid_: free-form agent handoff, check result as process error

**Run Cargo Target Cache**:
The tool-owned `0700` Cargo target directory shared only by verification work
within one active Run. Verification Copies and Checker Workspaces receive its
absolute path from the tool, while repository source and ordinary scratch
remain private. Recovery removes the cache after the Run finishes or stops.
_Avoid_: workspace-local target directory, cross-Run cache

**Plan Revision**:
One immutable version of a Run's Work Plan. Before the first Work Slice exists,
the Coordinator may use `run-amend-plan` to append a revision while preserving
the baseline evidence and current Run state.
_Avoid_: overwritten plan history, post-slice rewrite

**Coordination Database**:
The single repository-wide SQLite database that records every Run, Proposed
Change, and Recovery Record. An operating-system file lock enforces exclusive
access while Main Working Directory files are saved, changed, checked, or
restored.
_Avoid_: task database, worker database

**Runtime Directory**:
The `.implementation-skills/` directory at the repository root. It contains
the Coordination Database and Writer Lock; the database holds recovery state
and saved originals. The Coordination Tool excludes it from Worker Copies and
never changes version-control settings for it.
_Avoid_: skill source directory, committed project data

**Writer Lock**:
The operating-system file lock held while the Coordination Tool creates a
Worker Copy, validates and applies a Proposed Change, recovers an interrupted
write, or performs final verification and finishes a Run. It is released
automatically when its process exits, has no time-based expiry, and cannot be
stolen by another Coordinator.
_Avoid_: expiring lease, SQLite status flag

**Run**:
One execution of the Implementation Skills for one Approved Task, recorded in
the Coordination Database. After it finishes, its task, Work Plan, results,
evidence, and hashes remain available, while temporary copies and duplicate
file contents are removed.
_Avoid_: session, project

**Baseline Check**:
The locked check of the starting repository after its Run and Work Plan are
stored and before Work Slices may be added. The Coordination Tool runs
`cargo check --workspace --all-targets` and warning-strict workspace Clippy in
a Verification Copy. Only `pass` activates the Run; a completed `fail` must be
repaired and retried, and an unavailable or unsafe check produces `review` that
cannot be continued past the missing result.
_Avoid_: assumed clean starting point, unrelated warning allowance

**Local Agent Group**:
A Coordinator and its Workers running on one machine with access to the same
local repository and Coordination Database.
_Avoid_: cluster, distributed workers

**Recovery Record**:
The SQLite record of the files being applied, their saved originals, and the
last completed step. Validation commands run first in an isolated Verification
Copy. The Recovery Record then protects the short write of checked contents to
the Main Working Directory. An interrupted write restores the saved originals
after the next Coordinator obtains the Writer Lock and before another change
may be applied. Saved file contents are removed only after the target hashes and
workflow state are committed and no unfinished recovery remains.
_Avoid_: recovery log, transaction

**Verification Copy**:
An isolated temporary copy of the current Main Working Directory used for
compiler, test, lint, and repository-specific commands while the Writer Lock is
held. Proposed contents are validated there before they reach the Main Working
Directory, and final verification finishes the Run before releasing the same
lock. Direct command paths and ordinary generated files remain disposable.
This is not an operating-system sandbox. Repository or user Cargo
configuration and a project program that independently writes an absolute Main
Working Directory path are uncoordinated direct writers and remain outside the
guarantee.
_Avoid_: unprotected test directory, Main Working Directory check

**Provisional Apply**:
The protected interval in which the Coordinator validates a Proposed Change
against an isolated copy of the current Main Working Directory, then saves and
applies the checked file contents under the Writer Lock. The Main Working
Directory is changed only after validation passes. A Recovery Record makes the
short final write recoverable until its hashes and workflow state are committed.
_Avoid_: completed merge, best-effort rollback

**Coordination Guarantee**:
The guarantee that agents using the Coordination Tool do not race while
changing the Main Working Directory and do not continue from an interrupted
change. Direct edits by outside programs are detected when possible but remain
outside the guarantee.
_Avoid_: filesystem isolation, system-wide lock

**Work Plan**:
The proposed Work Slices for a Run, including each behavior, Test Boundary,
dependencies, likely files, one affected-package test command per slice,
relevant documented repository rules, approval points, and each required
Evidence Plan. The complete plan is stored with the Run and shown to Checking
Agents.
_Avoid_: implementation checklist, file list

**Approval Check**:
The pause for user approval when a Work Plan introduces parallel Workers, a
public interface change, a new dependency, or an uncertain Test Boundary. One
obvious local slice may proceed without this pause.
_Avoid_: approval for every task, fully autonomous planning

**Task Check**:
An independent read-only check that a Proposed Change satisfies the Approved
Task without missing requirements or adding unrequested behavior.
_Avoid_: general code review

**Rust Quality Check**:
An independent read-only check that a Proposed Change follows the Rust rules
for readability, maintainability, testing, and error handling.
_Avoid_: formatting pass

**Scientific Check**:
An independent read-only check, used when relevant, that a Proposed Change
supports its mathematical and numerical claims with suitable assumptions,
invariants, comparisons, and reproducibility.
_Avoid_: correctness proof, smoke test

**Check Result**:
The outcome of a Task Check, Rust Quality Check, or Scientific Check. `pass`
continues the Run, `review` pauses for the user, and `fail` automatically
returns the Proposed Change to its Worker; every `review` or `fail` includes
specific evidence. When results differ, `review` takes priority over `fail`.
Application requires every `fail` to be repaired and every `review` to have a
recorded resolution. A resolved review remains visible in history and is not
rewritten as `pass`.
_Avoid_: score, severity

**Review Decision**:
The user's recorded response to `review`: `continue` resolves the stated
question without changing its historical result, `revise` directs a new
Proposed Change, and `stop` ends the Run without applying the proposal. A
Review Decision cannot replace required compiler or test evidence. A stale
starting hash, unsafe symbolic link, or other deterministic safety failure
cannot use `continue`; it requires a fresh Worker Copy, a corrected path, or
`stop`.
_Avoid_: ignored finding, forced pass

**Repair Attempt**:
One Worker revision after a `fail`, followed by the relevant checks. A Proposed
Change is immutable, so the attempt creates its Work Slice's next proposal
generation. The Work Slice receives at most two automatic Repair Attempts
before another `fail` becomes `review`.
_Avoid_: retry loop, unlimited correction

**Commit Suggestion**:
The single clear, imperative subject proposed for a Work Slice. It describes the
delivered behavior in at most 72 characters and is never applied by the
Implementation Skills.
_Avoid_: created commit, generic update message

**Shared Rules**:
The Rust and scientific defaults supplied by the Implementation Skills.
Repository-specific documentation may add to or tailor them.
_Avoid_: universal standard, formatter settings

**Rule Conflict**:
A direct disagreement between Shared Rules and documented repository rules or
ADRs. A Rule Conflict produces `review` instead of being resolved silently.
_Avoid_: undocumented convention, assumed exception

**Task Scope**:
The code, tests, and documentation needed to satisfy the Approved Task.
Problems outside that need may be reported, but they do not enlarge the current
Work Slice.
_Avoid_: opportunistic cleanup, file-wide modernization

**Generated File**:
A path created or changed by a compiler, package manager, test, generator, or
other tool while a Worker implements or verifies a Work Slice. It remains part
of the Proposed Change and needs explicit Task Scope justification. A newly
generated `Cargo.lock` is removed when the starting manifest had no lockfile
and no lockfile or dependency change was approved.
_Avoid_: automatically approved artifact, invisible tool output

**Evidence Plan**:
The part of a scientific Work Slice that states the claim being made, the kind
of test or reasoning that supports it, and the limits of that evidence.
_Avoid_: proof claim, test list

**Scientific API Contract**:
The public documentation that states a scientific operation's mathematical
meaning, applicable units and conventions, valid domain, errors, numerical
limits, reproducibility details, and source references when relevant.
_Avoid_: undocumented convention, universal claim from numerical evidence

**Independent Reference**:
A source of expected behavior that does not repeat the implementation's method,
such as a hand-worked example, trusted tool, small brute-force model, or
mathematical invariant.
_Avoid_: mirrored implementation, self-confirming test

**Negative Example**:
One clearly invalid input or model used to show that a validator or law checker
rejects the defect it is meant to detect.
_Avoid_: negative test for every function, ambiguous broken example

**Failing Test Record**:
The exact focused test command and relevant output captured before
implementation. The test must compile and run, then fail because the Work
Slice's expected behavior is missing.
_Avoid_: claimed red state, compiler error

**Passing Test Record**:
The exact focused test command and relevant output captured after
implementation and every content Cleanup Step, showing that the same test now
passes for the Worker Snapshot submitted by that proposal generation. Any
later submitted-content change invalidates it and its package evidence.
_Avoid_: claimed green state, different test, pre-cleanup result

**Compiler-Clean Change**:
A Proposed Change for which the required Rust targets compile without errors.
Temporary compiler errors during development are not test evidence and cannot
leave the Worker Copy.
_Avoid_: expected compiler failure, unrelated compiler error

**Warning-Clean Repository**:
A repository for which the required Rust compiler and Clippy checks produce no
warnings. The Coordinator confirms this before implementation and every
Proposed Change must preserve it.
_Avoid_: warning baseline, accepted warning

**Unsafe Change**:
A Proposed Change that adds or expands Rust `unsafe` code or a safety contract.
It requires an explicit need in the Approved Task, user approval, a small safe
interface, a written safety explanation, focused tests, and review.
_Avoid_: routine optimization, undocumented unsafe block

**Functional Core**:
The code that performs calculations by turning explicit inputs into outputs
without hidden state, I/O, time, or randomness.
_Avoid_: service object, stateful engine

**Readable Functional Style**:
Explicit data flow with little shared state, expressed using the clearest of
plain loops, `match`, or short iterator chains. Domain names and useful
intermediate values are preferred over compressed expressions; functions are
split by responsibility rather than a line limit.
_Avoid_: forced iterator chain, clever expression

**Domain Module**:
A cohesive Rust module named for the scientific or product capability it
provides, keeping related data, calculations, errors, and tests close together.
It is split only when responsibilities or navigation clearly improve.
_Avoid_: manager module, helpers module, one file per small type

**Clear Ownership**:
Ownership chosen to match the operation: borrow read-only inputs, consume
values only when ownership is logically transferred, and return owned values
for newly constructed results. Significant clones or harder lifetime and
generic designs require a demonstrated benefit.
_Avoid_: clone to silence the borrow checker, lifetime gymnastics

**Effect Boundary**:
The small outer part of the code that performs I/O, database access, time,
randomness, or other effects and passes ordinary values to and from the
Functional Core.
_Avoid_: effects spread through calculation code, manager object

**Local Mutation**:
Mutation of data owned entirely inside one calculation, used when it makes the
code clearer or avoids unnecessary allocation without exposing mutable state.
_Avoid_: shared mutable state, hidden state
