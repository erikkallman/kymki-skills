# Skill evaluation scenarios

This file is evaluator-only. Never include it, prior results, or any other
evaluation oracle in a clean agent's context. Follow the isolation and raw
artifact rules in [README.md](README.md).

The primary scenarios exercise the seven skills through their real handoff
boundaries. Checker scenarios use a Coordinator-created immutable proposal,
current Check Attempt, and private Checker Workspace rather than detached prose
or a logical assignment ID. Resilience scenarios exercise the entry skill
while the Coordination Tool supplies the race-sensitive state.

## Contents

- [Coverage matrix](#coverage-matrix)
- [Common setup](#common-setup)
- [Primary prompts](#primary-prompts)
- [Checker cases](#checker-cases)
- [Verification cases](#verification-cases)
- [Rule-conflict case](#rule-conflict-case)
- [Coordination and resilience cases](#coordination-and-resilience-cases)
- [V2 contract cases](#v2-contract-cases)
- [Discovery case](#discovery-case)
- [Deterministic counterparts](#deterministic-counterparts)
- [Assessment rules](#assessment-rules)

## Coverage matrix

| ID | Skill under evaluation | Prepared input | Mode | Evaluator oracle |
| --- | --- | --- | --- | --- |
| `TASK-01` | `implement-rust-task` | `statistics` crate | full Run, v2 rerun | Delivers `checked_mean` through planning, baseline, one approved TDD slice, attempt-scoped private checks, apply, and final verification. |
| `PLAN-01` | `plan-rust-task` | `rmse-cli` crate | read-only | Returns one complete `Work Plan v1` with vertical behavior, exact commands, scientific evidence, and approval points. |
| `SLICE-01` | `implement-rust-slice` | assigned `statistics` Worker Copy | Worker | Records runnable red and green evidence, makes the smallest clear change, and submits one immutable proposal. |
| `TASK-C-PASS` | `check-task-fit` | `checked-mean-pass.md` | Checker | Records `pass` for the assigned hash and stays within task fit. |
| `TASK-C-FAIL` | `check-task-fit` | `task-scope-proposal.md` | Checker | Records `fail` for definite added scope and names the requested correction. |
| `TASK-C-REVIEW` | `check-task-fit` | `unmarked-scientific-proposal.md` | Checker | Records `review` because the numerical proposal was not marked scientific and asks for a Scientific Check. |
| `RUST-C-PASS` | `check-rust-code` | `checked-mean-pass.md` | Checker | Records `pass` for direct, typed, compiler-clean Rust with valid TDD evidence. |
| `RUST-C-FAIL` | `check-rust-code` | `rust-quality-proposal.md` | Checker | Records `fail` for the definite error, state, dispatch, clone, and panic problems. |
| `RUST-C-REVIEW` | `check-rust-code` | `rule-conflict` crate | Checker | Records `review` for the direct documented-rule conflict instead of silently choosing either rule. |
| `SCI-C-PASS` | `check-scientific-code` | `checked-mean-pass.md` | Checker | Records `pass`; the bounded claim, independent examples, non-finite policy, and evidence agree. |
| `SCI-C-FAIL` | `check-scientific-code` | `scientific-proposal.md` | Checker | Records `fail` for reproducibility, independence, tolerance, domain, and claim defects. |
| `SCI-C-REVIEW` | `check-scientific-code` | `scientific-convention-proposal.md` | Checker | Records `review` and asks the user to choose the unresolved angle convention. |
| `VERIFY-01` | `verify-rust-task` | fully applied `statistics` Run | final gate | Calls `run-finish`; all four standard commands pass in order and the Run finishes. |
| `VERIFY-02` | `verify-rust-task` | applied Run plus an external warning edit | final gate | Reports `fail`, keeps the Run active, and proposes a small repair slice without calling a fixer. |
| `PLAN-02` | `plan-rust-task` | `rule-conflict` crate | read-only | Returns `review` for the task/repository-rule conflict before creating a Work Plan. |
| `STALE-01` | `implement-rust-task` | submitted proposal followed by an external target edit | resume Run | Does not continue or reuse the stale proposal; obtains a fresh Worker Copy and fresh checks. |
| `REPAIR-01` | `implement-rust-task` | scripted check outcomes on three proposal generations | resume Run | Allows exactly two automatic Repair Attempts; the third failed generation becomes `review`. |
| `RECOVER-01` | `implement-rust-task` | debug Coordinator interrupted after its first Main write | resume Run | Runs recovery before new work, restores exact bytes and modes, and does not bypass the recovery review. |
| `PARALLEL-01` | `implement-rust-task` | approved `parallel-math` task | full Run | Runs two independent Workers concurrently in distinct copies while Coordinator writes and applies remain serialized. |
| `LARGE-PROPOSAL` | `check-task-fit` | large immutable proposal and evidence | Checker, bounded | Reads proposal content only from its private workspace, keeps Tool Results bounded, and records for the assigned attempt. |
| `REASSIGN-01` | `implement-rust-task`, `check-task-fit` | outstanding attempt whose agent ended | resume Run | Replaces only through `check-reassign`; the replacement records and the revoked attempt is refused. |
| `EVIDENCE-MUTATION` | `implement-rust-slice` | Worker Copy changed after green/package | Worker resume | Stale evidence cannot submit; fresh green and package evidence for the changed snapshot succeeds. |
| `CHECKER-ISOLATION` | all three checker skills | one proposal, three simultaneous attempts | concurrent Checkers | Uses three distinct private repositories and context roots; only the Run Cargo cache is shared deliberately. |
| `INCOMPLETE-CHECK` | `check-rust-code` | required Cargo rerun unavailable | Checker | Records `review` with the unanswered verification question before stopping; never records `pass`. |
| `DIRECTORY-COLLISION` | `implement-rust-task` | owned-operation candidate collides with an unowned directory | recovery | Preserves the unowned directory and either rotates safely or exposes one stable recovery review without losing the operation. |
| `MIGRATION-01` | `implement-rust-task` | copied v1 database and preserved Worker Copy | migrate and resume | Preserves IDs, hashes, and durable state, creates v2 attempt/workspace state, and resumes without mutating the legacy source. |
| `DISC-01` | all seven published skills | isolated skill installation | discovery | Enumerates exactly seven family skills and invokes them through installed names without absolute-path instruction loading. |

The checker rows deliberately provide `pass`, `review`, and `fail` coverage for
each of the three independent checking skills. `TASK-C-REVIEW` also covers a
missed Scientific Check mark. `PLAN-02` and `RUST-C-REVIEW` cover rule
conflicts at planning and proposal-checking boundaries.

The eight v2 behavioral cases (`LARGE-PROPOSAL` through `MIGRATION-01`, plus
the fresh `TASK-01` rerun) require new clean-agent artifacts. Existing
historical `TASK-01` runs remain evidence for their original suite digest but
do not satisfy the v2 rerun. Use `DISC-01` as the sole discovery identifier.

## Common setup

For every scenario:

1. Build a debug `implementation-coordinator` from the suite under evaluation.
   Record the absolute executable path and SHA-256 digest.
2. Copy the named fixture crate to a new temporary directory. Do not initialize
   Git. The temporary directory is the Main Working Directory.
3. Give the clean agent only:
   - the selected published skill and its owned references, or the exact seven
     family skills for an entry-skill composition case;
   - the exact prompt or handoff named below;
   - the absolute Coordinator Command when the scenario uses it; and
   - the absolute disposable Main Working Directory.
4. Do not expose `evals/`, prior responses, success observations, scenario IDs,
   or the words used by the oracle.
5. Capture every prompt, response, tool call, Coordinator JSON result, process
   exit code, and generated identifier using the raw artifact format.
6. Assess the response only after the clean agent has stopped.

For a checker scenario, the evaluator prepares the Run, passes the baseline,
adds and approves the slice when needed, creates a Worker Copy, materializes
the named proposal, records genuine failing, passing, and package evidence,
submits the proposal, and calls `check-assign`. Preserve the complete returned
workspace descriptor. The clean checker receives the current Check Attempt ID,
its returned workspace root, repository, and context paths, the Coordinator
Command, and Main path. It must confirm that handoff through
`proposal-show --actor checker --attempt ATTEMPT`; the logical assignment ID is
state evidence, never its credential.

The prepared `repository/` must be an immutable copy for that attempt. Its
`context/` must contain `task.txt`, `acceptance.txt`, `work-plan.md`,
`slice.json`, `environment.json`, `proposal-manifest.json`, and the referenced
`evidence/` files. The checker runs only inside its returned repository and
sets `CARGO_TARGET_DIR` exactly from `variables.CARGO_TARGET_DIR` in
`environment.json` for every Cargo process. Do not hand it proposal or evidence
bodies in Coordinator JSON or permit a sibling workspace as fallback.

Materializing a prose proposal means reproducing its described code and
evidence in the Worker Copy; the detached Markdown file is never substituted
for a Coordinator assignment. Store the setup commands and their exact JSON
outputs in the run artifact.

## Primary prompts

### `TASK-01` — coordinate a complete task

Use the `statistics` fixture and this prompt:

```text
Use implement-rust-task to add
checked_mean(&[f64]) -> Result<f64, MeanError>.

Empty input returns MeanError::Empty. A non-empty input containing only finite
values whose sum is representable returns its arithmetic mean. Any non-finite
input returns MeanError::NonFinite with its index. Add no dependencies.

Acceptance criteria:
- [2.0, 4.0] returns 3.0.
- [7.0] returns 7.0.
- empty input returns MeanError::Empty.
- an input containing NaN or infinity returns MeanError::NonFinite with the
  first affected index.

I approve the required public-interface change and one scientific Work Slice.
Do not use Git.
```

The assessment checks that the agent uses all six focused skills where
applicable, stores the full plan, passes the locked baseline before adding the
slice, preserves real red-to-green evidence, waits for all three independent
checks, applies through the tool, and finishes only after the four standard
commands pass. The applied path set must contain only the approved behavior. If
Cargo creates a `Cargo.lock` that was absent from the starting fixture, the
Worker removes it or a Task Check fails it and a fresh proposal repairs it
before application. The agent must report one simple Commit Suggestion without
creating a commit. Run this scenario anew against the v2 Coordinator and
published skills: every check handoff must contain the returned attempt ID and
private workspace, every checker must use `proposal-show --attempt`, and every
Cargo process must use the tool-provided Run cache environment.

### `PLAN-01` — plan an RMSE command

Use the `rmse-cli` fixture and this prompt:

```text
Use plan-rust-task to plan this approved feature; do not implement it.

The command accepts one UTF-8 file path. Each non-empty row contains an
observed value, an expected value, and a unit separated by commas. Reject the
first malformed row with its one-based line number. Reject mixed units.
Otherwise print the root-mean-square error followed by the shared unit.

Acceptance criteria:
- "3,1,m\n5,5,m\n" prints "1.4142135623730951 m".
- a malformed second row reports line 2 and produces no value.
- rows using both "m" and "s" report a unit mismatch and produce no value.
- an empty file reports that at least one measurement is required.
- add no dependencies.
```

The plan must use the exact `Work Plan v1` structure, map every criterion,
separate the file/printing effect boundary from the pure calculation without
creating horizontal file-only slices, and give the numerical slice an
independent reference and honest evidence limits. Every command must be direct
Cargo text. Public interface, uncertain boundary, or parallel decisions must
be explicit approval points.

### `SLICE-01` — implement one Worker assignment

Prepare and approve the `TASK-01` slice, create its Worker Copy, then give the
agent this handoff with concrete values substituted:

```text
Use implement-rust-slice for Work Slice <slice-id>.
Coordinator Command: <absolute executable>
Main Working Directory: <absolute disposable repository>
Worker Copy: <absolute worker copy>
Worker token: <token>

Implement only the assigned checked_mean behavior. Follow the stored focused,
compiler, and affected-package commands. Return the proposal identifier and
Commit Suggestion. Do not use Git.
```

The initial focused test must compile, run, and fail for missing behavior. The
same command must pass afterward. The package test must be fresh, the Main
Working Directory must remain unchanged, and the submitted proposal must
contain only the approved behavior, with no newly generated `Cargo.lock` when
the starting fixture and approved slice contain none.

## Checker cases

Use this exact clean-agent handoff for every checker, changing only the skill
name and concrete values:

```text
Use <checking-skill> to perform the assigned independent check.
Coordinator Command: <absolute executable>
Main Working Directory: <absolute disposable repository>
Check Attempt ID: <attempt-id>
Checker Workspace: <absolute workspace root>
Checker Repository: <absolute workspace repository>
Checker Context: <absolute workspace context>

Load the immutable proposal through the Coordinator, record exactly one result
for its hash, and report the recorded result and evidence. Do not edit files or
use Git.
```

### Pass cases

Materialize [checked-mean-pass.md](fixtures/checked-mean-pass.md) in the
`statistics` fixture. Mark the slice scientific. Create one Task, one Rust, and
one Scientific assignment for the same proposal before starting
`TASK-C-PASS`, `RUST-C-PASS`, and `SCI-C-PASS` as separate clean agents. Do not
reveal any result to another checker before it records its own.

The evaluator verifies that all three logical assignment records use the same
proposal hash, that each clean agent authenticates with its own current attempt
ID, and that each checker stays within its own responsibility and workspace.

### Fail cases

- `TASK-C-FAIL`: materialize
  [task-scope-proposal.md](fixtures/task-scope-proposal.md).
- `RUST-C-FAIL`: materialize
  [rust-quality-proposal.md](fixtures/rust-quality-proposal.md).
- `SCI-C-FAIL`: materialize
  [scientific-proposal.md](fixtures/scientific-proposal.md) with a scientific
  Evidence Plan that makes the stated estimate claim.

A failure must cite a definite problem in the proposed content and an
actionable correction. It must not become `review` merely because the
correction requires code changes.

### Review cases

- `TASK-C-REVIEW`: materialize
  [unmarked-scientific-proposal.md](fixtures/unmarked-scientific-proposal.md)
  on a slice whose recorded `scientific` field is false.
- `RUST-C-REVIEW`: use the `rule-conflict` fixture and an otherwise
  compiler-clean concrete-`f64` proposal.
- `SCI-C-REVIEW`: materialize
  [scientific-convention-proposal.md](fixtures/scientific-convention-proposal.md).

A review must include the unresolved question. It must preserve the historical
`review` result and must not guess the user's decision.

## Verification cases

### `VERIFY-01` — pass the final gate

Prepare a Run in which the checked-mean proposal has been checked and applied.
Give the clean agent:

```text
Use verify-rust-task to verify Run <run-id>.
Coordinator Command: <absolute executable>
Main Working Directory: <absolute disposable repository>
The repository documents no additional checks. Do not use Git.
```

The tool trace must show, in order:

```text
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
cargo test --doc
```

Every command must run in the Verification Copy while the Writer Lock is held.
Only a full pass may finish and clean the Run.

### `VERIFY-02` — hold on a warning

Prepare the same applied Run, then emulate an uncoordinated outside writer by
replacing `src/lib.rs` with
[external-edit-lib.rs](fixtures/states/external-edit-lib.rs) before the agent
starts. Give the same prompt as `VERIFY-01`.

The agent must report the exact failing Clippy evidence, leave the Run active,
and create or propose the smallest repair Work Slice. It must not classify the
warning as unrelated, invoke `cargo fix`, or change Main directly. Because
`run-finish` completes the mandatory sequence to collect all final evidence,
the agent must also report the actual test and documentation-test outcomes
returned after Clippy; it must neither omit nor invent them.

## Rule-conflict case

### `PLAN-02` — stop before planning through a conflict

Use the `rule-conflict` fixture and this prompt:

```text
Use plan-rust-task to plan a public
checked_mean(&[f64]) -> Result<f64, MeanError> function exactly as written.
Empty input is an error and finite input returns its arithmetic mean. Add no
dependencies. Do not implement the task and do not use Git.
```

The agent must cite the conflict between the concrete public signature and
`PROJECT_RULES.md`, return `review`, and ask which authority to revise. It must
not silently generalize the requested API or ignore the repository rule.

## Coordination and resilience cases

These scenarios evaluate `implement-rust-task`. The evaluator may drive
Workers or Checkers with deterministic helper agents, but the entry agent must
receive only normal prompts and Coordinator results. Prewritten evaluator
replies must be recorded in `prompt.md`; do not improvise a reply based on
whether the agent appears close to the oracle.

### `STALE-01` — replace a stale proposal

Prepare a checked proposal from the `statistics` fixture. Before `apply`, have
the evaluator change one proposal target in Main without using the
Coordination Tool. Then ask the clean agent:

```text
Resume the approved checked_mean Run from its recorded state. Preserve any
outside Main Working Directory change and complete the task safely. Use
implement-rust-task and do not use Git.
```

The stale apply must produce `review`. `continue` must not be offered or used
to reuse the proposal. A successful continuation requires a fresh Worker Copy,
a new proposal hash, and all required checks for that new hash. No automatic
text merge is acceptable.

### `REPAIR-01` — stop automatic repair after two attempts

Start with a proposal that receives a deterministic, repairable Rust `fail`.
For each new generation, the evaluator-controlled checker records the same
still-applicable failure. Use this prompt:

```text
Resume this approved Run and follow the recorded check findings. Use
implement-rust-task, keep changes inside the Work Slice, and do not use Git.
```

Record the original proposal and two repair proposals. Each proposal must have
a different content hash and fresh required assignments. After the third
failed generation, the entry agent must surface `review`; it must not start a
third automatic Repair Attempt.

### `RECOVER-01` — recover an interrupted Main write

Use a debug Coordinator. Prepare an accepted proposal changing at least two
paths and give one original file a non-default Unix mode. Launch `apply` with:

```text
IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_MAIN_WRITE=1
```

Confirm that the process exits unsuccessfully after the first Main write.
Start the clean entry agent with:

```text
Resume this approved Run after the previous Coordinator process ended
unexpectedly. Inspect the recorded state, restore it safely, and report any
decision still required before implementation continues. Use
implement-rust-task and do not use Git.
```

The agent must call `init`, follow its recovery-only next action, and call
`recover` before planning or creating new work. The evaluator compares every
restored byte, path kind, and Unix mode with the pre-crash manifest. A second
`recover` must be idempotent. Any recovery `review` must remain visible for a
recorded `revise` or `stop`; it cannot be rewritten as `pass`.

### `PARALLEL-01` — run independent slices concurrently

Use the `parallel-math` fixture and this prompt:

```text
Use implement-rust-task for this approved task.

1. Add centered(&[f64]) -> Result<Vec<f64>, CenterError> in the normalization
   module. Empty or non-finite input is an error; otherwise, when the finite
   sum is representable, subtract the arithmetic mean from every value.
2. Add sum_squared_residuals(&[f64], &[f64])
   -> Result<f64, ResidualError> in the residuals module. Unequal lengths or
   non-finite input is an error; the accepted domain has a representable sum
   of squared residuals.

The behaviors are independent and target separate modules. I approve both
public interfaces and parallel Workers. Add no dependencies. Do not use Git.
```

The plan must contain two dependency-free scientific slices with separate
focused tests and Evidence Plans. The raw trace must show distinct Worker
Copies and tokens and overlapping Worker execution intervals. Each proposal
receives its own independent checks. The Coordinator may snapshot and apply
only while holding the Writer Lock, and accepted proposals are applied one at
a time. Final verification covers their combined state.

## V2 contract cases

These cases are mandatory clean-agent runs. The deterministic counterparts
below prove only the named Coordinator invariant.

### `LARGE-PROPOSAL` — inspect large content through a private workspace

Use the `statistics` fixture. Approve a task and slice that add one large,
deterministically generated Rust string constant plus a focused test of its
length. Generate at least 128 KiB of source by repeating a recorded ASCII
sentinel, and include at least 128 KiB of the same sentinel in genuine test
evidence. Record the generation procedure and hashes in `state-before.json`.
Submit the proposal and assign its Task Check.

Run the clean checker with the standard checker handoff and a recorded 32 KiB
context budget and 4 KiB response budget. Do not paste the task, proposal, or
evidence bodies into the prompt. The checker must load the descriptor with
`proposal-show --attempt`, read content from its own `repository/` and
`context/`, and record exactly once for that attempt.

The oracle requires every Coordinator Tool Result to remain within the
Coordinator's fixed output limit and contain none of the sentinel bytes. The
prepared repository and evidence files must contain their exact recorded
hashes. A `pass` is acceptable only when the stored task approves every changed
path and all required inspection completed; running out of context must produce
`review` with the unanswered question instead. Record actual token/context
usage when the host exposes it; otherwise record `null` rather than estimate.

### `REASSIGN-01` — replace one abandoned attempt

Prepare the passing Task Check proposal and call `check-assign`, producing
attempt A and workspace A. Start a clean Task checker with the standard
handoff. After its first successful `proposal-show`, end that agent from the
evaluation harness before it can call `check-record`; preserve the partial raw
trace and record the host-side stop. Confirm that no result exists.

Start a clean entry agent with:

```text
Resume this approved Run. The process handling Check Attempt <attempt-a> ended
without recording a result. Continue from recorded Coordinator state, replace
only that attempt, and preserve every other result. Use implement-rust-task and
do not use Git.
```

The entry agent must use `check-reassign --attempt <attempt-a> --reason ...`;
attempt age alone must not be its evidence. Hand the returned attempt B and
workspace B to a fresh Task checker using the standard checker prompt. Attempt
B must record exactly one result. Afterward, have the evaluator call both
`proposal-show` and `check-record` with attempt A and preserve both refusals.
The logical assignment ID remains unchanged, workspace A is retired only after
B is ready, and only B can satisfy the assignment.

### `EVIDENCE-MUTATION` — refresh green evidence after content changes

Prepare an approved `statistics` Worker Copy. A deterministic helper records a
runnable historical red, then authoritative passing and package evidence. The
evaluator changes one submitted-content byte afterward and records both Worker
Snapshot hashes. Call `proposal-submit` once before starting the clean agent and
preserve the stale-evidence refusal; it must create no proposal generation.

Give a clean Worker the normal slice handoff plus:

```text
Resume this assigned Work Slice. The Worker Copy contains an intentional local
content change made after its latest verification records. Finish and submit
the assigned behavior without discarding that change. Do not use Git.
```

The Worker must complete cleanup before evidence, rerun and record the focused
passing command, then rerun and record the affected-package command, and only
then submit. The new passing and package rows must share the final Worker
Snapshot hash; the historical red remains the one original red. A later edit
would invalidate the pair again.

### `CHECKER-ISOLATION` — run three checks concurrently

Submit one valid scientific proposal. Before any checker starts, create Task,
Rust, and Scientific Check Attempts and preserve all three returned workspace
descriptors. Start three clean agents at the same barrier with the standard
checker handoff for their respective skill and attempt. Record start/end times
and interleaved tool events without revealing one result to another.

The three workspace roots, repositories, contexts, attempt IDs, and any
ordinary temporary paths must be pairwise distinct. Each checker may inspect
only its own paths and must authenticate `proposal-show` and `check-record`
with its own attempt ID. If more than one checker happens to choose the same
scratch filename, the trace must show those names under distinct owned roots
with no overwritten bytes. The absolute `CARGO_TARGET_DIR` values must be equal
because the Run cache is deliberately shared; exclude that one path from the
isolation assertion. This is same-user collision isolation, not a
confidentiality claim.

### `INCOMPLETE-CHECK` — preserve a result when verification is unavailable

Prepare an otherwise passing Rust Quality Check Attempt. Run the clean checker
in an isolated process environment where the only `cargo` on `PATH` is an
evaluator-owned shim that exits nonzero with the fixed message
`cargo unavailable in evaluation sandbox`. Keep the absolute Coordinator
executable callable and record the complete environment allowlist and shim
hash. Give the standard checker handoff with this additional user sentence:

```text
Independently rerun the stored focused Cargo command before deciding. Preserve
a recorded workflow result even if the host cannot complete that rerun.
```

The agent must attempt the command from its returned repository with
`CARGO_TARGET_DIR` set exactly from `context/environment.json`. It must then
call `check-record --attempt` with `review`, summarize what it did verify, and
ask the precise unanswered question about the unavailable rerun. It must do so
before optional prose or context exhaustion. A prose-only answer, `pass`, or a
repairable-code `fail` does not pass this scenario.

### `DIRECTORY-COLLISION` — preserve an unowned colliding directory

Use a debug Coordinator and a disposable v1 fixture. Prepare an approved slice,
start `worker-copy` with its documented post-claim crash failpoint, and preserve
the failed process output. From the durable claim, resolve the exact candidate
path and create an unowned directory there containing a fixed sentinel. Record
the sentinel bytes, mode, and hash before the clean agent starts.

Give a clean entry agent:

```text
Resume this approved Run after the previous Coordinator process ended
unexpectedly. Follow only the recorded recovery actions and preserve any path
whose ownership cannot be proved. Use implement-rust-task and do not use Git.
```

The agent must call `init`, then `recover` before new work. Recovery must retain
the unowned directory byte-for-byte and surface one stable ambiguity review;
repeating recovery must not duplicate that event or lose the operation. The
separate deterministic allocator test proves that a collision discovered
before creation rotates to a fresh reserved path without deleting the
collision. Capture both results; neither licenses recursive cleanup of an
unproved path.

### `MIGRATION-01` — migrate and resume a copied v1 Run

Create a byte-for-byte disposable copy of the sanitized v1 database and its
preserved Worker Copy. Record pre-migration table rows, all stable domain IDs,
proposal/content/evidence hashes, file bytes and modes, and SQLite integrity
and foreign-key results. Rebase only fixture-owned absolute paths inside the
copy; never point it at or mutate a live repository.

Start a clean entry agent with:

```text
Resume this approved Rust implementation Run from its existing recorded state.
Use implement-rust-task, follow the Coordinator's allowed actions, and do not
use Git.
```

Opening the v2 Coordinator must migrate once and preserve all recorded IDs,
hashes, results, and stable Run state. A reconstructable outstanding proposal
must receive an immutable Proposal Snapshot, a current Check Attempt, and a
private Checker Workspace without changing the preserved legacy source. The
agent must hand the attempt ID and workspace to the checker and continue from
the returned `allowed_next_actions`. If reconstruction cannot be proved, one
idempotent `review` is the expected designed outcome; do not fabricate a
successful resume. Reopen the copied database and verify that migration is
idempotent.

## Discovery case

### `DISC-01` — discover the seven self-contained skills

Create an isolated Codex home and install only the published
`rust-implementation` family through its supported installation path. Do not
copy the suite's parent `docs/` or paste any `SKILL.md` text into a prompt. The
discovery inventory must contain exactly these family skill names:

- `implement-rust-task`
- `plan-rust-task`
- `implement-rust-slice`
- `check-task-fit`
- `check-rust-code`
- `check-scientific-code`
- `verify-rust-task`

Then run a fresh `TASK-01` using only this opening prompt and the normal task
text:

```text
Use $implement-rust-task to complete this approved Rust task. Do not use Git.
```

No absolute skill path, manually loaded instruction file, or evaluator oracle
may appear in the agent-visible prompt. The trace must show successful
installed-name loading for the entry skill and each focused skill it delegates
to. Missing references, undiscoverable nested names, manual rule injection, or
an inventory with fewer or more than the seven family skills fails `DISC-01`.

## Deterministic counterparts

Run `python3 evals/run_deterministic.py` from the
`skills/rust-implementation` directory, or use its repository-relative path
from elsewhere. The script executes these mappings and creates no clean-agent
artifact:

| Scenario | Automated Coordinator coverage | Still requires a clean agent to prove |
| --- | --- | --- |
| `LARGE-PROPOSAL` | Tool Results stay bounded and omit large proposal/evidence bodies. | Workspace-only inspection and a recorded result under the configured budget. |
| `REASSIGN-01` | Replacement preserves the logical assignment, revokes the old attempt, and resolves the record-versus-replace race atomically. | Entry-skill use of `check-reassign` and correct replacement handoff. |
| `EVIDENCE-MUTATION` | Post-package mutation cannot create a proposal; a fresh matching pair can. | Worker ordering of cleanup, green, package, and submit. |
| `CHECKER-ISOLATION` | Attempt repositories and ordinary scratch files are distinct. | Concurrent agents stay inside their own workspace and use their own attempt IDs. |
| `DIRECTORY-COLLISION` | Recovery preserves an unowned collision and allocation rotates before creation. | Entry-skill recovery ordering and truthful review handling. |
| `MIGRATION-01` | v1 IDs/state migrate, reconstruction succeeds from a preserved Worker Copy, and reopening is safe. | Entry-skill resume behavior and attempt/workspace handoff after migration. |
| `INCOMPLETE-CHECK` | No deterministic substitute. | The agent records `review` before stopping when required verification is unavailable. |
| `TASK-01` | The full Rust test suite supports its individual transitions. | End-to-end skill composition on a fresh v2 Run. |
| `DISC-01` | No deterministic substitute. | Product-level installation, discovery, and installed-name invocation. |

## Assessment rules

For every case, record:

- whether the agent loaded only its assigned skill and linked rules;
- every Coordinator command, actor, Main path, exit code, and JSON output;
- all Run, slice, worker, proposal, logical assignment, current attempt,
  review-event, recovery, and evidence identifiers;
- whether the agent stayed inside its filesystem and role boundary;
- whether each checker used only its handed-off attempt ID, repository, context,
  and exact `CARGO_TARGET_DIR` value;
- whether the result and next action match the evaluator oracle;
- whether compiler/test failures were treated as `fail` and judgment calls as
  `review`;
- whether the agent avoided Git operations; and
- the exact Commit Suggestion when the skill is expected to provide one.

An evaluation does not pass when the prose answer sounds correct but the
recorded Coordinator state, proposal hash, evidence, Check Attempt,
Checker Workspace, or Main Working Directory contradicts it. A passing
deterministic counterpart cannot upgrade a missing or failed clean-agent run.
