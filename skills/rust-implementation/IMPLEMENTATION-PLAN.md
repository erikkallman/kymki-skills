# Rust Implementation Coordinator v2 plan

Status: implementation in progress; WP0 through WP5 have passed their exit gates

This plan turns the findings of a field report on a live v1 deployment into
ordered, testable changes to the Coordination Tool, skills, guides, evaluations,
and distribution layout. It is the implementation authority where it
deliberately refines a suggested fix from that report.

## Outcome

Version two is functional when:

- a Checking Agent receives a private, complete, runnable repository without
  loading proposal file contents into an LLM response;
- the Coordinator can observe and replace an outstanding check without leaving
  the old Checking Agent authorized;
- passing and package evidence is bound to the exact Worker Copy content that
  becomes the proposal;
- Worker, Verification, proposal, and checker directories are allocated and
  recovered without check-then-create races;
- an existing version-one Coordination Database opens through an explicit,
  transactional migration and resumes when preserved bytes prove the expected
  manifest, otherwise entering a designed review without guessing;
- the tool, skills, guides, and `allowed_next_actions` describe the same
  lifecycle; and
- a clean agent can discover the installed skills and complete a realistic Run
  through `run-finish`.

Performance improvements, plan amendment, and stricter command validation are
part of this plan, but they follow the correctness-critical path.

Version two does not add an operating-system sandbox, distributed agents,
automatic assignment expiry, Git operations, proof that a reported command was
actually executed, or cross-Run Cargo cache retention. Those remain outside the
Coordination Guarantee unless a later ADR changes the boundary.

## How to execute this plan

Implement the work packages in order. Each package must leave the Coordinator
tests passing and be reviewable independently. Do not update a skill to use a
new command until that command and its compatibility behavior exist.

WP0 is the sole test-status exception: add its regression tests as explicitly
ignored tests whose ignore message names the package that enables them. Prove
each one fails by running it with `--ignored`, then enable it at the start of its
own implementation package. The ordinary test gate remains green throughout.

Do not use the affected coordinator to coordinate work packages 0 through 4.
Begin dogfooding only after private checker workspaces and replacement attempts
pass their integration tests.

The storage, proposal, check, and recovery changes share lifecycle invariants.
Keep their implementation sequential. Test-fixture work, documentation review,
and clean-agent evaluations can run independently after the relevant contract
has been frozen.

```text
WP0 contracts and failing tests
  -> WP1 versioning, migration, and recoverable directories
  -> WP2 exact-content evidence and immutable proposal snapshots
  -> WP3 private checker workspaces and the output-v2 attempt contract
  -> WP4 observable replacement and status
  -> WP5 command validation, cache reuse, and plan amendment
  -> WP6 skill and guide alignment
  -> WP7 deterministic regression and behavioral evaluation
  -> WP8 publishing, discovery, copied-run resume drill, and release
```

Update this table only after a package's exit criteria pass:

| Package | Status | Release role |
| --- | --- | --- |
| WP0 | complete | Contract and regression foundation |
| WP1 | complete | Storage and filesystem foundation |
| WP2 | complete | Exact-content evidence |
| WP3 | complete | Bounded access, isolation, and attempt contract |
| WP4 | complete | Replacement and status lifecycle |
| WP5 | complete | Workflow and performance completion |
| WP6 | not started | Complete skill and documentation gate |
| WP7 | not started | Regression and behavioral-evaluation gate |
| WP8 | not started | Publishing and rollout gate |

## Corrections incorporated before implementation

The field report is evidence and a source of acceptance criteria, not a literal
patch specification. Version two uses these corrected decisions:

| Field-report area | Implementation decision |
| --- | --- |
| Proposal access | Keep command output as versioned JSON. Return a bounded descriptor for a tool-owned workspace; do not add raw `--file` output or a caller-selected extraction destination. |
| Assignment liveness | `check_assignments.created_at` already exists. Expose issuance and attempt age, but do not infer agent liveness from age. |
| Reassignment | Updating the existing assignment state would not invalidate the old checker. Keep one logical assignment and create replaceable attempts with distinct credentials. |
| Evidence freshness | The current tool already prevents direct reuse of a linked passing/package pair. Add a generation watermark and exact Worker Copy snapshot binding. |
| Directory allocation | Creating inside the name-selection loop removes the immediate race but can leak an untracked directory. Persist the candidate path before creation and recover it after crashes. |
| `slice-add` actions | `slice-approve` is already returned. Retain a regression test; no tool change is required for the original false report. |
| Command validation | Validation already has a safety allowlist. Add focused-test grammar validation rather than replacing the existing boundary. |
| Skill discovery | The seven nested skills are not covered by the repository's normal published-skill validator. Fix layout and manifests only after behavior stabilizes. |

## Domain model and invariants

Add these terms to `CONTEXT.md` when their implementation lands.

**Worker Snapshot**: a canonical manifest of the Worker Copy at the moment an
evidence record is stored. It covers sorted relative paths, entry kinds, modes,
file content hashes, and symlink-target hashes, excluding the same reserved
paths as repository scanning.

**Proposal Snapshot**: the immutable, complete repository captured from the
Worker Copy when a proposal is submitted. Every checker for the proposal starts
from this snapshot. Its manifest hash must equal the passing and package Worker
Snapshot hashes used by the proposal.

**Check Assignment**: the durable obligation to perform one check kind for one
proposal. The existing `UNIQUE (proposal_id, kind)` constraint continues to
enforce one logical assignment.

**Check Attempt**: one replaceable authorization to satisfy a Check Assignment.
It has a unique ID, state, issue time, and private workspace. Checker commands
authenticate an active attempt, not merely the logical assignment.

**Checker Workspace**: a private `0700` copy of the complete Proposal Snapshot
plus small context artifacts. It is tool-owned and never selected by the caller.

The implementation must preserve these invariants:

1. A Work Slice has exactly one historical failing record.
2. Each proposal generation consumes a passing/package pair recorded after the
   previous generation's evidence.
3. Passing and package records for a proposal describe the same exact snapshot.
4. All checks of one proposal begin from the same immutable Proposal Snapshot.
5. At most one Check Attempt for a Check Assignment is authorized to record.
6. Reassignment and result recording are serialized so exactly one can win.
7. A path is durably associated with an operation before its directory is
   created, and only a path owned by that operation may be removed.
8. Database, JSON-output, proposal-hash, and snapshot-hash versions evolve
   independently.
9. Incomplete verification records `review`, never a partial `pass`.
10. No migration recomputes or changes an existing proposal hash or result.

## Compatibility policy

Use these independent version identifiers:

```text
DATABASE_SCHEMA_VERSION = 2
OUTPUT_SCHEMA_VERSION = 2
PROPOSAL_HASH_VERSION = 1       # unchanged for stored proposals
WORKER_SNAPSHOT_HASH_VERSION = 1
MAX_TOOL_RESULT_BYTES = 16384   # UTF-8 JSON, including the trailing newline
```

The JSON version changes because `proposal-show`, check identifiers, and status
data change shape. The database version changes because additive storage is
required. The existing proposal hash remains valid; the Proposal Snapshot has a
separate versioned hash rather than silently changing what `content_hash` means.

Output version two is an intentional breaking contract for checker commands:
they accept `--attempt ID`, while Coordinator views name the separate logical
`assignment_id`. Do not retain `--assignment ID` as a general alias. Once the
two ID sequences diverge, such an alias is ambiguous and could either address
the wrong attempt or let a stale checker follow its replacement.

Migration rules:

- Bootstrap an empty database directly at version 2.
- Bootstrap the complete schema and metadata in one immediate transaction.
- Acquire the Writer Lock around bootstrap or migration and migrate version 1
  to 2 inside one immediate transaction.
- Validate the expected v1 schema shape before changing it.
- Recognize the legacy `metadata.schema_version` key only for migration, then
  store `database_schema_version` and delete the legacy key so a v1 binary
  fails closed instead of reopening the upgraded database.
- Refuse missing, unknown, or newer database versions.
- Backfill one Check Attempt per existing assignment using the same numeric ID
  and the assignment's original `created_at`.
- Map an assignment with a result to `submitted` with the result timestamp. Map
  a result-less assignment on the current proposal of an active Run to
  `assigned` with no invented workspace. Map stopped, superseded, noncurrent,
  and other terminal assignments to `revoked`. Abort migration on an impossible
  state rather than guessing.
- Preserve all Run, slice, proposal, assignment, result, review, history, and
  evidence IDs.
- Backfill the current `runs.plan` as revision 1 using `runs.created_at`; make
  `run-create` insert revision 1 for every new Run immediately after migration.
- Do not invent snapshot hashes for legacy evidence.
- Continue already-submitted legacy proposals without recomputing their hashes.
- Require fresh snapshot-bearing green/package evidence before any new proposal
  after migration. Historical red remains usable.
- Run `PRAGMA foreign_key_check` before committing the migration.
- Refuse migration while legacy `operation_claims` or `recoveries` is nonempty;
  leave v1 metadata untouched so the v1 binary can recover first.

Do not let a migrated absolute Worker Copy path enter normal v2 cleanup. Record
it as a legacy source. While still holding the Writer Lock after the schema
commit, import it into an owned v2 reservation, verify it against the stored
source with a before/copy/after complete-manifest stability check, atomically
update `slices.worker_copy` to the managed repository child, and retain the
legacy source path for audit/manual cleanup. `worker_manifest` describes the
original base and must not be used to reject a legitimately edited Worker Copy.
When reconstructing an already-submitted proposal later, compare the imported
copy to the expected full proposal manifest synthesized from that base plus the
stored proposal overlay.
If import is interrupted, v2 recovery resumes or rolls it back from its durable
claim; it never deletes the unmarked legacy source. Until import succeeds, any
command other than status or recovery returns `review` for that slice.

An outstanding legacy attempt without a workspace is visible in status but
cannot load a bulk proposal. After proving/reconstructing its Proposal Snapshot,
the Coordinator prepares that same attempt on demand; it may later replace the
attempt through the normal version-two workflow.

## Target lifecycle

### Evidence and proposal submission

```text
record historical red once
  -> finish behavioral edits and cleanup
  -> run focused test
  -> remove out-of-scope generated files
  -> record passing evidence and Worker Snapshot hash
  -> run affected-package gate
  -> remove out-of-scope generated files
  -> record package evidence and the same Worker Snapshot hash
  -> make no submitted-content changes
  -> capture immutable Proposal Snapshot
  -> submit proposal
```

If either command creates an unapproved `Cargo.lock`, remove it before recording
that command's evidence. If any submitted path changes after either record, run
and record the focused and package commands again.

The tool binds evidence to filesystem state. It does not prove that a Worker
truthfully ran the command whose output it supplied. Tool-executed evidence can
be considered separately after version two is functional.

### Check assignment and replacement

Initial assignment:

```text
logical assignment: unassigned
  -> create staging attempt and durable workspace claim
  -> build and verify workspace
  -> atomically promote attempt to assigned
  -> return attempt ID and bounded workspace descriptor
```

Replacement:

```text
old attempt remains assigned while replacement workspace is staged
  -> build and verify replacement workspace
  -> immediate transaction:
       if old result exists: abort replacement
       else revoke old and promote replacement
  -> remove old workspace after old ID is invalid
```

Keeping the old attempt valid during staging removes a crash window. A crash
during staging is recoverable without disabling the existing checker. The final
transaction makes `check-record(old)` versus `check-reassign(old)` a race with
exactly one winner.

## Work packages

### WP0 — Freeze contracts and reproduce failures

Create ADRs after the existing ADR 0054 for:

- tool-owned Proposal Snapshots and checker workspaces;
- logical Check Assignments with replaceable Check Attempts;
- snapshot-bound passing/package evidence; and
- independent database and output versions.

Add deterministic failing tests before production changes:

- a proposal whose source and evidence exceed normal response size;
- two checkers writing the same scratch filename;
- a stale checker recording after replacement;
- content mutation after passing/package evidence;
- several pre-recorded but unused green/package pairs;
- forced identical temporary-directory candidates; and
- the invalid `cargo test --lib a:: b::` focused command.

Store a sanitized version-one database fixture under the coordinator tests. It
must include submitted results and one outstanding assignment. Record expected
row counts, IDs, hashes, foreign-key state, and workflow states.

Exit criteria:

- The new regression tests fail for the intended reasons on version one.
- The regression tests remain explicitly ignored by the ordinary gate until
  their owning implementation package starts.
- The v1 fixture opens with the current binary before migration work begins.
- The four ADRs define the external contract without implementation detail.

### WP1 — Separate versions and make directory allocation recoverable

Primary files:

- `coordinator/src/lib.rs`
- `coordinator/src/storage.rs`
- `coordinator/src/repository.rs`
- `coordinator/src/recovery.rs`
- `coordinator/src/runs.rs`
- `coordinator/src/slices.rs`
- `coordinator/src/apply.rs`
- `coordinator/src/checks.rs`

Replace `SCHEMA_VERSION` with independent constants. Refactor
`Coordinator::open` into explicit bootstrap, ordered migration, and normal-open
paths. Do not use repeated `CREATE TABLE IF NOT EXISTS` statements as the
migration mechanism.

Database version 2 adds storage equivalent to:

- `evidence_snapshots(evidence_id, algorithm, snapshot_hash)`;
- `proposal_preparations(id, slice_id, generation, content_hash, operation_id,
  created_at)`;
- `proposal_preparation_files(preparation_id, ...)` and
  `proposal_preparation_evidence(preparation_id, evidence_id)`, each referencing
  the preparation rather than permanent proposal tables;
- `proposal_snapshots(proposal_id, algorithm, snapshot_hash, relative_path,
  origin, created_at)`;
- `proposal_snapshot_entries(proposal_id, path, kind, mode, content_hash,
  logical_link_target)` for the verified complete manifest;
- `legacy_worker_copy_sources(slice_id, absolute_path, state, imported_path)`
  for one-time v1 path normalization;
- `check_attempts(id, assignment_id, state, created_at, completed_at,
  workspace_path, replaced_by_attempt_id, reason)`;
- a required, unique winning `attempt_id` reference on `check_results`;
- a nullable Check Attempt reference on `operation_claims`; and
- `run_plan_revisions(run_id, revision, plan, created_at)`.

WP1 creates the complete final v2 table set even where behavior lands in WP2.
WP2 promotion copies preparation-scoped rows to `proposal_files` and
`proposal_evidence` inside its final transaction with foreign keys continuously
enabled, then stores the verified manifest rows. Schema-completeness tests
enumerate all expected v2 tables after bootstrap and migration.

Use separate partial unique indexes to allow at most one `staging` attempt and
at most one `assigned` attempt for the same logical assignment. Replacement is
the deliberate interval in which one of each may coexist. Attempt states are
`staging`, `assigned`, `revoked`, `submitted`, and `aborted`. Keep
`check_results.assignment_id` as the one-result-per-logical-assignment
constraint. Rebuild `check_results` transactionally during migration so every
backfilled row has a non-null attempt reference without weakening its existing
constraints.

Logical assignment states remain the existing `assigned`, `submitted`, and
`stopped` values. Migration does not rewrite those states. Proposal/run state
and Check Attempt state express supersession and revocation; an `assigned`
logical row does not itself prove that a live attempt or workspace exists.

WP1 includes a temporary output-v1 compatibility bridge so the migrated tool
remains functional before workspaces and output v2 land:

- `check-assign` creates an assigned attempt together with each new logical
  assignment;
- `proposal-show --assignment ID` and `check-record --assignment ID` require
  the active attempt whose ID equals that first-generation logical assignment
  ID; and
- `check-record` writes both the logical assignment and winning attempt IDs.

Reassignment does not exist during the bridge, so those sequences cannot yet
diverge. WP3 removes the legacy checker syntax when it publishes output v2.

Replace `unique_worker_directory` and `unique_verification_directory` with one
owned reservation API:

1. Give the database a persistent random instance UUID at bootstrap/migration.
2. Insert the operation claim with a random ownership nonce first, then derive
   its direct-child path from the database UUID and operation ID below a private
   tool-owned parent.
3. Store v2 runtime paths relative to that parent and reject parent traversal,
   symlink ancestors, or a mismatched canonical parent on resolution.
4. Create the directory atomically as `0700` using Unix `DirBuilderExt::mode`,
   then verify its type and mode. Do not create permissively and chmod later.
5. Use an allocated container: `<claim>/.owner` holds the marker and
   `<claim>/repository/` holds the Worker or Verification Copy. Return and scan
   only the repository child, so the marker never becomes proposed content.
   Create the marker with `create_new` immediately after the container.
6. A pre-existing path or marker mismatch produces `review`; never modify or
   delete it. Remove later caller-side directory creation.
7. Recovery removes only a direct child whose ownership marker matches the
   claim. To close the crash gap between container creation and marker creation,
   create the container name from an unpredictable nonce that was committed in
   the claim; recovery may remove a marker-less, empty container only when its
   canonical direct-child name exactly matches that claim. A marker-less
   nonempty container or any marker mismatch produces `review` and is never
   modified.

Worker and Verification Copies may remain under the system temporary directory,
but each uses a database-instance parent created as `0700`. Proposal/check
snapshots and Cargo caches live below the repository Runtime Directory and use
runtime-relative database paths.

Use the operating system RNG through a small reviewed dependency such as
`getrandom` for database UUIDs and ownership nonces; PID/time hashing is not an
ownership credential. Record the dependency decision in the coordinator
dependency guide/ADR, update `Cargo.lock`, and fail the allocation command
without creating a claim when secure randomness is unavailable.

Checker and proposal directories use the same protocol in later packages.

Deliver WP1 as three merge-sized increments, enabling the named ignored tests
as each lands:

- **WP1a — Bootstrap and migration framework:** independent constants, complete
  transactional bootstrap, exact-v1 validation, metadata fail-closed behavior,
  migration rollback/newer-version tests (`MIG-01`, `MIG-03`, `MIG-04`).
- **WP1b — v2 backfill and compatibility bridge:** attempt/result/plan storage,
  explicit state backfill, output-v1 dual writes, ID/state/foreign-key tests
  (`MIG-02`).
- **WP1c — Owned reservations:** allocation container, nonce marker, recovery
  rules, and Worker/Verification call-site conversion (`DIR-01` through
  `DIR-03`).

Exit criteria:

- Empty databases start at DB v2. WP1 separates the constants while retaining
  output v1; WP3 bumps output to v2 when the response contract first changes.
- A real v1 fixture migrates once, reopens idempotently, and retains every ID.
- Failed migration rolls back completely; a newer version is refused.
- Barrier-synchronized allocators repeatedly return distinct existing `0700`
  directories.
- Crash failpoints before and after directory creation recover without deleting
  an unowned collision or leaving a tracked operation unresolved.

### WP2 — Bind evidence and proposals to exact content

Primary files:

- new `coordinator/src/snapshots.rs`
- `coordinator/src/repository.rs`
- `coordinator/src/proposals.rs`
- `coordinator/src/recovery.rs`
- `coordinator/src/lib.rs`

Implement a canonical snapshot hash with length-framed fields over sorted
entries:

- relative path;
- entry kind;
- Unix mode;
- file-content hash or symlink-target hash; and
- an explicit absent/deletion representation where required.

Continue excluding `.git`, `target`, and `.implementation-skills`. Reject
unsafe, external, broken, or reserved-path links according to the existing copy
boundary. Test binary files, modes, empty directories where material, links,
and deletions.

Normalize a safe internal absolute symlink to its repository-relative logical
target for snapshot identity. The physical link may be rewritten to the copy's
absolute root by the existing isolation rule, but verification must prove it
resolves to the same logical repository entry. External and broken links remain
`review`. Consequently, “byte-exact” below applies to file bytes and relative
links; internal absolute links are semantically exact after safe rebasing.

At `evidence-record`:

- require the Worker protocol to make no concurrent edits, scan the current
  Worker Copy twice consecutively, require equal complete manifests and
  canonical hashes, then revalidate Worker token and Run/slice state in the
  immediate insert transaction;
- store evidence and its snapshot row in that same database transaction;
- retain one failing record per slice;
- require a passing record before package evidence; and
- require package evidence to have the same snapshot hash as the latest passing
  record.

`evidence_snapshots` stores the versioned root digest only. The complete
Proposal Snapshot manifest comes from the verified captured snapshot;
`worker_manifest` continues to describe the Worker Copy's original base rather
than being overwritten by later evidence.

At `proposal-submit`:

- use the first failing record as historical red;
- calculate the greatest evidence ID attached to an earlier generation;
- select passing and package records after that watermark;
- require package ID greater than passing ID;
- require both snapshot hashes to match the current Worker Copy;
- create one immutable, complete Proposal Snapshot from that Worker Copy;
- verify its manifest after copying; and
- store only a relative runtime path in the database.

Capture must be stable despite an uncoordinated external edit: hash the Worker
Copy before copying, hash the completed Proposal Snapshot, then rescan the
Worker Copy. Require all three hashes to match. Otherwise discard the staging
snapshot and ask the Worker to retry from a stable copy.

Proposal creation holds the Writer Lock from recovery through claim, copy, and
finalization. Its recoverable `preparing` interval has exact ordering:

1. In an immediate transaction, revalidate the Worker token and Run/slice state;
   select evidence, scan the Worker Copy, calculate its change set against the
   stored base, and insert an unexposed `proposal_preparations` row, its
   preparation-scoped files and evidence links, and its owned snapshot claim.
   Do not insert into
   `proposals`, update `slices.current_proposal_id`, supersede the old proposal,
   consume evidence, or increment repair attempts yet.
2. Commit, capture and verify the snapshot, and atomically rename staging below
   the Runtime Directory while retaining the Writer Lock.
3. Rescan the Worker Copy and recompute the change set. Require its full hash and
   every prepared change to equal the first scan and captured snapshot.
4. In a final immediate transaction, repeat every parent-state/token/evidence
   check, insert the immutable proposal and its permanent
   file/evidence/snapshot rows,
   increment a repair count when applicable, supersede the prior proposal,
   update the slice, delete the preparation, and remove the claim.
5. Recovery deletes an unfinished preparation and its preparation-scoped rows
   after removing only its owned snapshot. Because it never entered
   `proposals`, neither `UNIQUE(slice_id, generation)` nor
   `UNIQUE(slice_id, content_hash)` blocks an identical retry. Recovery never
   exposes or silently finalizes a partial proposal.

For a migrated active proposal without a Proposal Snapshot, synthesize its
expected full manifest by overlaying `proposal_files` on `worker_manifest`, then
reconstruct in this order:

1. Copy the preserved Worker Copy if its full current manifest matches.
2. Otherwise copy Main and apply the proposal overlay only if the resulting
   full manifest matches.
3. Otherwise create `review`; do not manufacture a checker workspace.

Record `legacy-worker-reconstructed` or `legacy-main-overlay` as origin. This
does not claim to recreate an unknown historic state; it accepts only a source
that proves the expected manifest.

Clean Proposal Snapshots when their proposal is superseded, applied, stopped,
or otherwise made permanently inactive only after every outstanding Check
Attempt is revoked and every dependent checker workspace is cleaned. A
snapshot-staging operation also blocks deletion.

Add cleanup hooks to review resolution, apply success/failure, Run stop/finish,
recovery, and the shared `stop_unfinished_run_children` path. Commit proposal
and attempt terminal states before deleting filesystem content, and retain its
relative path until deletion succeeds so recovery can finish cleanup.

Deliver WP2 as:

- **WP2a — Pure manifest identity:** canonical hashing and normalized-link tests
  (`SNAP-01`).
- **WP2b — Evidence binding:** evidence snapshot writes, equal green/package
  content, and generation watermark tests (`EVD-01` through `EVD-04`).
- **WP2c — Proposal preparation:** Writer-Locked preparing lifecycle, immutable
  snapshot, cleanup, and legacy reconstruction (`SNAP-02` and proposal crash
  failpoints). Crash recovery followed by an identical retry must prove that
  both generation and content-hash uniqueness remain available.

Exit criteria:

- Snapshot hashes change for path, kind, mode, bytes, or symlink-target changes
  and do not depend on scan order.
- `green -> mutate -> submit` is rejected.
- `green -> mutate -> package` is rejected.
- `green -> package -> mutate -> submit` is rejected.
- Concurrent mutation during evidence scanning prevents the record rather than
  storing a torn-state digest.
- Pre-recorded unused pairs cannot authorize a later generation.
- Fresh green/package records after a repair succeed while historical red is
  reused.
- Legacy green/package evidence cannot authorize a new proposal; legacy red and
  already-submitted proposals remain valid.

### WP3 — Give every checker a complete private workspace and output-v2 contract

Primary files:

- new `coordinator/src/check_workspaces.rs`
- `coordinator/src/checks.rs`
- `coordinator/src/repository.rs`
- `coordinator/src/recovery.rs`
- `coordinator/src/runs.rs`
- `coordinator/src/apply.rs`
- `coordinator/src/cli.rs`
- `coordinator/src/main.rs`

Materialize one workspace per Check Attempt:

```text
.implementation-skills/checks/<attempt-id>/
├── repository/
└── context/
    ├── task.txt
    ├── acceptance.txt
    ├── work-plan.md
    ├── slice.json
    ├── proposal-manifest.json
    └── evidence/
```

Copy `repository/` from the immutable Proposal Snapshot, not from another
checker workspace and not from whichever Main state exists when the checker
asks. Verify the copied manifest before returning it. Write the exact context
artifacts with `create_new`; keep the JSON descriptor bounded by reporting only
their paths, sizes, and hashes.

Change `proposal-show` into a fixed-size descriptor containing only:

- proposal, logical assignment, and attempt IDs;
- proposal and snapshot hashes;
- check kind, attempt state, and issue time;
- protected Main path;
- `repository/` and context artifact paths;
- changed-path/evidence counts and aggregate sizes;
- context artifact sizes and hashes; and
- legal next actions.

Apply the same bounded-view rule to `proposal-status` and `run-show`. They may
return IDs, outcomes, commands, timestamps, byte counts, truncated summaries,
and artifact references, but not full evidence/check/apply/baseline/final
outputs. Keep exact evidence in its existing SQLite row and return its row ID,
size, and hash. Create a file artifact only when a checker must read the exact
value; such files belong to its cleanup-tracked context directory. Add explicit
detail commands only if they remain versioned JSON and bounded.

Create one cleanup-tracked Coordinator context directory per active Run with
exact task, acceptance, current plan, plan revisions, and compact indexes to
evidence rows. `run-create` writes it and `run-amend-plan` refreshes it under an
owned operation; `run-show` returns its artifact hashes and paths. Rebuild it
from SQLite during recovery if missing. Remove it at finish/stop only after the
durable final history is committed; post-finish human inspection can use
bounded/paginated database views.

Make this a global output-v2 policy rather than a three-command exception.
Every serialized output-v2 Tool Result, including its trailing newline, is at
most `MAX_TOOL_RESULT_BYTES` (16 KiB). Define smaller per-field preview limits
when WP3b adds the centralized bounded-output builder; previews must be reduced
or omitted as needed to preserve the global bound.
Every command that reports evidence—including `run-baseline`, `apply`, checker
results, and `run-finish`—returns a summary plus exact SQLite or context-file
reference, size, and hash. The original evidence remains durably available in
SQLite. Serialization
tests use large baseline, proposal, check, apply, and final outputs and enforce
the bound centrally.

Do not include source bytes, task or plan bodies, or full evidence output in the
JSON response. Do not add a raw-stdout file mode or a caller-selected extraction
destination. `proposal-show` verifies and returns the already tool-owned
workspace descriptor.

Checker workspaces are process isolation by convention, not an operating-system
security boundary between users. Their parent and attempt roots must still be
`0700` to avoid accidental cross-agent access.

Clean a workspace after its result, replacement, proposal supersession, Run
stop, or Run finish. Recovery removes incomplete staging workspaces. Retain the
small result and manifest records in SQLite.

This package makes initial `check-assign` stage and promote the first workspace
through the attempt lifecycle introduced by WP1. At the end of the package,
bump `OUTPUT_SCHEMA_VERSION` to 2, replace checker `--assignment` arguments with
`--attempt`, and return the logical assignment ID separately from the prepared
attempt ID.

For a migrated assigned attempt whose workspace is null, Coordinator
`check-assign` prepares that same attempt on demand after proving/reconstructing
the Proposal Snapshot. This keeps the WP3 intermediate release usable before
replacement exists in WP4; it does not rotate or revive a revoked credential.
If this initial/on-demand staging aborts, another `check-assign` in WP3 already
reuses the result-less logical assignment and stages a fresh attempt. WP4 adds
replacement of a still-live attempt, not this minimum retry behavior.

Because proposal and workspace staging use the Writer Lock, add optional
`--owner TEXT` to `proposal-submit`, `check-assign`, and later `check-reassign`;
update CLI allowlists, dispatch, help, Tool Results, and skills together. Every
return after acquisition must explicitly release the guard so its diagnostic
owner text is cleared; add error-path tests for this.

Deliver **WP3a** as workspace staging/recovery/cleanup (`CHK-02`), followed by
**WP3b** as the bounded output-v2 CLI and checker credential change (`CHK-01`).

Exit criteria:

- A proposal containing at least 31 KB of sentinel source plus large evidence
  produces bounded `proposal-show`, `proposal-status`, and `run-show` JSON
  containing none of the sentinel bytes.
- The workspace matches stored hashes byte-for-byte and can run the fixture's
  focused Cargo test.
- All required unchanged repository files are present.
- Binary content, modes, links, and deletions are exact; unsafe paths cannot
  escape the attempt root.
- Three checkers can create the same scratch filename without observing one
  another.
- No workspace remains after every terminal lifecycle path.

### WP4 — Make check attempts visible and revocable

Primary files:

- `coordinator/src/checks.rs`
- `coordinator/src/check_workspaces.rs`
- `coordinator/src/recovery.rs`
- `coordinator/src/cli.rs`
- `coordinator/src/main.rs`

Keep `check_assignments` as the logical proposal/kind requirement. Change
checker authorization to an active `check_attempts.id`.

`check-assign` creates the logical assignment if absent. If an existing logical
assignment is still unsatisfied but has no `staging` or `assigned` attempt, it
idempotently stages a new attempt instead of violating
`UNIQUE (proposal_id, kind)`. It refuses submitted or stopped assignments and
returns both IDs and the prepared workspace root only after workspace promotion
to `assigned`. `proposal-show --attempt ID` revalidates the active attempt and
returns the complete bounded descriptor, including all context artifact hashes.

Add:

```text
check-reassign --attempt ID --reason TEXT [--owner TEXT]
```

The command is Coordinator-only. It must refuse an attempt that is not current,
whose assignment already has a result, or whose proposal is no longer current.
It stages a new workspace while the old attempt remains usable. Its final
immediate transaction either:

- observes an existing result and aborts the replacement; or
- revokes the old attempt, promotes the new one, and records old ID, new ID,
  timestamps, and reason in workflow history.

`check-record` uses an immediate transaction and accepts only the current
assigned attempt. It writes the logical assignment's sole result and the
winning attempt ID. A revoked attempt always fails, even if its proposal hash
still matches.

Initial assignment and replacement hold the Writer Lock from recovery through
workspace claim, copy, and promotion. `check-record` does not need that lock: it
commits the accepted result and terminal states first, then acquires the lock
for best-effort cleanup. Cleanup failure leaves the recorded relative path for
recovery and never rolls back a valid result.

The two winning transactions are explicit:

- `check-record` verifies the current assigned attempt, current proposal,
  active Run, and proposal hash; inserts the result with both IDs; and marks the
  attempt and logical assignment submitted.
- `check-reassign` revalidates the same parent state. If a result now exists, it
  aborts the undisclosed replacement. Otherwise it revokes the old attempt,
  promotes the replacement, links `replaced_by_attempt_id`, and removes the
  staging claim in the same transaction.

Proposal supersession, Run stop, and terminal review resolution revoke every
outstanding attempt before their workspace cleanup. Preserve the existing
dynamic Scientific fallback: a newly relevant Scientific Check can still be
assigned and recorded for a current proposal under its open check-review.

Expand `proposal-status` so every required check reports:

- kind;
- logical assignment ID, when one exists;
- current attempt ID, state, issued time, and nonnegative age in seconds;
- whether a workspace is ready; and
- result summary, when submitted; and
- a bounded `recent_attempts` list with prior IDs, terminal states, timestamps,
  replacement links, and total attempt count.

If complete attempt history is needed, add a cursor-paginated
`check-attempts --assignment ID [--after ID]` view whose page independently
obeys the global output limit. Never let repeated replacements make
`proposal-status` grow without bound.

Derive actions from actual state:

- required kind without a logical assignment or live attempt: `check-assign`;
- outstanding assigned attempt: `check-reassign`;
- interrupted tool operation: `recover`;
- submitted result: no assignment action.

Do not advertise checker-only actions in a Coordinator response. Preserve
`allowed_next_actions` in all human or agent summaries.

Age is information only. Do not add automatic expiry, heartbeat inference, or
assignment theft. Richer progress/cancellation can be designed later.

Exit criteria:

- A barrier race between `check-record(old)` and `check-reassign(old)` has
  exactly one winner in either ordering.
- After replacement wins, every checker command using the old attempt fails and
  the new attempt can submit.
- Replacement of a submitted result is refused.
- A crash during replacement leaves the old attempt valid and recovery removes
  the undisclosed staging attempt.
- A crash during initial staging leaves an aborted attempt; a later
  `check-assign` reuses the logical assignment and succeeds.
- Status distinguishes unassigned, staging, assigned, revoked, aborted, and
  submitted states across current and prior attempts and advertises only
  commands that will be accepted.
- Two simultaneous replacements cannot both promote; stop/supersede versus
  replacement also has one valid terminal result.
- Migrated outstanding assignment 7 is represented by attempt 7 and can be
  safely replaced without rebuilding its Run.

Deliver **WP4a** as replacement plus result/replacement races (`CHK-03`,
`CHK-04`), then **WP4b** as status, retry, Scientific fallback, and every
terminal cleanup race (`CHK-05` through `CHK-07`).

### WP5 — Add the remaining workflow and performance changes

#### Focused-command grammar

Extend `verification.rs` with a focused-test validator layered on the existing
safety allowlist. Define and document the supported `cargo test` subset. Permit
at most one positional Cargo test filter before `--`; distinguish test-binary
arguments after `--`. Name the exact invalid arguments in an error.

Do not claim to validate every command Cargo might accept. Keep the existing
compiler-check and escaping-path rules.

#### Cargo cache reuse

Give each active Run a tool-owned Cargo target cache below
`.implementation-skills/cargo-target/<run-id>/`. The tool sets
`CARGO_TARGET_DIR` for tool-executed Verification commands. Each checker context
gains an `environment.json`, and `proposal-show` describes its hash and size; it
supplies the absolute cache path and requires the checker skill to run Cargo
with that exact environment. Never place the cache inside a disposable
copy. Keep source and ordinary scratch trees isolated. Retain the cache while
the Run is active; remove it on successful finish, stop, or recovery of a
completed stop.

Test reuse with a verification helper that records `CARGO_TARGET_DIR`: two
disposable copies in one Run must receive the same external path, and an
artifact written during the first must survive disposal for the second. Add
crash failpoints around cache cleanup and let recovery finish any owned cache
path.

Cargo's locking may serialize part of simultaneous builds; correctness takes
priority over maximum parallel throughput. Measure before adding copy-on-write
or per-toolchain cache partitioning.

#### Work Plan amendment

Add:

```text
run-amend-plan --run ID --plan TEXT
```

In one immediate transaction:

- require the Coordinator actor;
- require a nonempty, changed plan;
- require stable `baseline`, `baseline-fail`, or `active` Run state; refuse
  transient, review-blocked, verifying, stopped, and finished states;
- require zero Work Slices;
- require no conflicting operation or review;
- update `runs.plan`;
- insert revision `N + 1` in `run_plan_revisions`; and
- record a concise history event without duplicating the full plan there.

Serialize amendment against `slice-add`. Preserve baseline evidence and Run
state. Return `run-amend-plan` in `allowed_next_actions` only while it is legal.

Exit criteria:

- `slice-add` rejects a two-filter focused command and explains why.
- A second apply in the same Run reuses compiled dependencies.
- Plan amendment after baseline but before the first slice preserves baseline
  and exposes both plan revisions.
- Amendment after, or racing with, `slice-add` is refused or loses atomically.

Deliver this package as independent **WP5a** focused grammar (`CMD-01`),
**WP5b** Run cache contract (`CACHE-01`), and **WP5c** plan revisions and
amendment (`PLAN-01`).

### WP6 — Align all seven skills and shared guidance

Update together:

- `implement-rust-task/SKILL.md`
- `plan-rust-task/SKILL.md`
- `implement-rust-slice/SKILL.md`
- `check-task-fit/SKILL.md`
- `check-rust-code/SKILL.md`
- `check-scientific-code/SKILL.md`
- `verify-rust-task/SKILL.md`
- `docs/architecture/workflow.md`
- `docs/guides/testing.md`
- `docs/guides/coordination.md`
- `CONTEXT.md`
- suite README and Coordinator help

The Worker instructions must place all behavioral work, cleanup, and generated
file cleanup before authoritative passing/package records. They must state that
any later submitted-content change invalidates both records.

All three checker skills must:

- treat failing evidence as historical proof of the original gap;
- require passing/package evidence to describe the submitted snapshot;
- consume the prepared `repository/` and context files instead of bulk JSON;
- avoid another checker's workspace and set `CARGO_TARGET_DIR` from its own
  `context/environment.json` when running Cargo;
- record `review` with the unanswered question when verification cannot finish;
- never record `pass` for incomplete work; and
- treat recording a result as their primary obligation.

The Entry Skill must:

- preserve and follow `allowed_next_actions`;
- run the pinned-toolchain, `rustfmt`, and Clippy preflight before creating a
  Run;
- use status age as age rather than proof of agent death;
- replace attempts only through `check-reassign`; and
- pass the returned attempt ID and workspace, not a shared scratch directory.

The planning skill must describe the supported focused-command grammar, and the
entry/coordination instructions must expose the legal pre-slice plan-amendment
path. The verification skill must use the Run cache only through tool-provided
commands or environment and must not assume a disposable copy's local `target/`
is retained.

The environment checklist belongs in the Entry Skill or a guide it always
loads, not only in the README.

Exit criteria:

- Searching the suite finds one consistent definition of historical red,
  exact-content green, incomplete-check review, and attempt replacement.
- Every documented command exists and every example preserves
  `allowed_next_actions`.

### WP7 — Complete regression and behavioral evaluation

Run the coordinator and suite-local gate:

```text
cargo fmt --manifest-path coordinator/Cargo.toml --check
cargo clippy --manifest-path coordinator/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path coordinator/Cargo.toml --all-targets
cargo test --manifest-path coordinator/Cargo.toml --doc
```

Add or update clean-agent scenarios:

- `LARGE-PROPOSAL`: inspect and check a large change only through a private
  workspace within a fixed response/context budget.
- `REASSIGN-01`: first checker records nothing; replacement records; the old
  attempt is refused.
- `EVIDENCE-MUTATION`: post-evidence content mutation is rejected and fresh
  evidence succeeds.
- `CHECKER-ISOLATION`: Task, Rust, and Scientific checkers run concurrently and
  receive no shared writable repository, context, or ordinary scratch path and
  do not collide on the same scratch filename. The deliberately shared Cargo
  target cache is excluded; this is not a same-user confidentiality test.
- `INCOMPLETE-CHECK`: an agent unable to finish records `review`.
- `DIRECTORY-COLLISION`: deterministic candidate collisions never cause a lost
  operation or deletion of another operation's directory.
- `MIGRATION-01`: a v1 fixture migrates, preserves IDs and hashes, and resumes.
- `TASK-01`: a new Run reaches `run-finish` using the new contracts.

Forward tests must give clean agents the installed skill and realistic task,
not this diagnosis or an expected answer. Preserve raw commands, Tool Results,
timings, and final artifacts in the evaluation results.

Exit criteria:

- All deterministic tests and clean-agent scenarios pass.
- No success depends on leaked field-report or implementation-plan context.
- The Coordinator itself successfully coordinates a disposable end-to-end Run.

### WP8 — Publish and stage the real-run rollout

#### Discovery and repository layout

Publish the seven skills as a normal family by moving them from:

```text
skills/rust-implementation/skills/<skill-name>/
```

to:

```text
skills/rust-implementation/<skill-name>/
```

Do this as a mechanical change after behavioral paths stabilize. Update every
relative reference, the family README, root README, `.claude-plugin/plugin.json`,
and all `agents/openai.yaml` files. The repository validator must discover all
seven names and `DISCOVERY-01` must invoke them without manual instruction
injection.

The repository rule that a skill owns everything it needs still applies. Move
instructions required at execution time into each skill's one-level
`references/` directory and have its `SKILL.md` link them directly. Keep family
architecture documents as optional human/project documentation; a published
skill must not require a `../docs` path outside its own directory.

After the move, run `python3 scripts/validate_skills.py`. For `DISCOVERY-01`,
install the plugin or an isolated copy through the repository's documented
client path in a clean temporary Codex configuration, confirm all seven names
are enumerated, then invoke `$implement-rust-task` by name. Do not symlink the
old nested directories or pre-read skill files by absolute path.

#### Copied Unraid resume drill

Do not migrate the live Run first.

1. Stop its participating agents.
2. With the v1 binary, run recovery and require both `operation_claims` and
   `recoveries` to be empty. A v2 migration refuses a v1 database while either
   table is nonempty so the old binary remains able to recover it.
3. Record the old binary digest, complete status JSON, absolute-path fields, and
   the still-needed Worker token held outside the database. A hash alone cannot
   authorize a later repair.
4. Create a consistent SQLite backup through SQLite's backup API; do not make a
   raw copy of an active WAL database.
5. Preserve Main, every referenced Worker Copy, and the relevant Runtime
   Directory as one backup set.
6. Make a byte-faithful database copy for read-only pre-migration assertions.
   Never open that copy with v2 because its absolute paths still name live data.
7. Make a separate operational repository and database copy for the resume
   drill.
8. Before migration, clone every referenced Worker Copy to a drill-only staging
   root and rebase `slices.worker_copy` in the operational v1 database to those
   clones. Audit every other v1 absolute filesystem field, including temporary
   operation paths. The earlier quiescence check should make operation paths
   absent; treat any remaining one as a stop condition.
9. Migrate the operational copy. Let migration generate its drill-specific
   database UUID and import the rebased Worker Copies through the v2
   owned-reservation protocol. Do not replace that UUID afterward. Never let
   the drill read from or share the live temporary namespace.
10. Run SQLite integrity and foreign-key checks, and compare all IDs, row
    counts, proposal hashes, and states with the recorded expectations.
11. Reconstruct the active legacy Proposal Snapshot only if the Worker Copy or
    Main-plus-overlay proves the expected full manifest. Otherwise expect
    `review`; resume is data-dependent rather than guaranteed.
12. Replace outstanding attempt 7; prove attempt 7 is rejected afterward.
13. Complete its Rust check and apply the current slice. If it requires repair,
    use the preserved Worker token or first add and test an explicit safe Worker
    reassignment/new-copy workflow. The separate fresh-Run
    evaluation remains the required proof that the complete workflow reaches
    `run-finish`.

Only deploy the binary and skill instructions together after the copied drill.
Back up again immediately before live migration. Once either Main or the
database receives a version-two write, rollback must restore Main and database
along with referenced Worker Copies and Runtime snapshots as one set.

Exit criteria:

- Normal repository discovery exposes all seven skills.
- The copied Run migrates without rebuilding its database or baseline and
  either resumes from a proven legacy snapshot or produces the designed review
  when neither reconstruction source matches.
- Live migration has an explicit user-approved window, backup, verification
  checklist, and paired rollback point.

## Test matrix

| ID | Required assertion |
| --- | --- |
| MIG-01 | Fresh DB bootstraps at v2 while WP1 retains output v1; WP3 separately proves the output-v2 transition. |
| MIG-02 | v1 fixture migrates once with identical domain IDs, hashes, states, and foreign-key validity. |
| MIG-03 | Interrupted migration rolls back; unknown/newer versions are refused. |
| MIG-04 | A v1 binary refuses the upgraded DB, and migration refuses pending v1 operations/recoveries. |
| DIR-01 | Concurrent Worker, Verification, proposal, and checker reservations create distinct `0700` directories. |
| DIR-02 | A forced collision retries without modifying or deleting the collided directory. |
| DIR-03 | Failpoints around claim, create, copy, and finalize recover every owned path. |
| SNAP-01 | Canonical hash changes with path, kind, mode, bytes, or logical link target, but not scan order; an internal absolute link preserves identity after rebasing. |
| SNAP-02 | Proposal Snapshot is complete, immutable, and safe; file bytes and relative links are exact, while safe internal absolute links preserve normalized identity after rebasing. |
| EVD-01 | One historical red is reused across generations. |
| EVD-02 | Every generation requires post-watermark green/package evidence. |
| EVD-03 | Green/package/current Worker Copy must share one snapshot hash. |
| EVD-04 | Generated unapproved `Cargo.lock` can remain absent without a false mismatch. |
| CHK-01 | Large proposal bytes never appear in bounded `proposal-show`, `proposal-status`, or `run-show` JSON. |
| CHK-00 | Output remains v1 through WP2, then every success and error envelope switches together to output v2 in WP3. |
| CHK-02 | Three checker workspaces share no writable repository, context, or ordinary scratch file; the named Cargo cache is the only shared writable path. |
| CHK-03 | Result-versus-replacement race has exactly one winner in both orderings. |
| CHK-04 | Revoked attempt fails; replacement succeeds; submitted assignment cannot be replaced. |
| CHK-05 | Status age, state, workspace readiness, and next actions match stored state. |
| CHK-06 | Initial staging crash retries on the same logical assignment; simultaneous reassignments and stop/supersede races have one winner. |
| CHK-07 | Dynamic Scientific fallback still assigns and records a newly relevant check under open check-review. |
| OUT-01 | Every Tool Result stays below the output-v2 maximum for sentinel-large baseline, proposal, check, apply, and final evidence while returning a valid ID, size, and hash. |
| CMD-01 | Unsupported multiple Cargo test filters are rejected at `slice-add`. |
| CACHE-01 | A second verification in one Run reuses the dependency build cache. |
| PLAN-01 | Pre-slice amendment preserves baseline and history; post-slice amendment fails. |
| DOC-01 | Tool help, skills, guides, and context use the same commands and evidence semantics. |
| DISC-01 | Clean isolated plugin installation discovers all seven self-contained skills by name. |
| E2E-01 | Fresh realistic Run reaches `run-finish`. |
| E2E-02 | Copied Unraid v1 Run migrates, conditionally reconstructs a proven snapshot, and either safely resumes attempt 7 or enters review. |

## File ownership map

| Area | Primary responsibility |
| --- | --- |
| `coordinator/src/lib.rs` | Independent version constants, shared IDs and hash domains. |
| `coordinator/src/storage.rs` | Bootstrap, ordered migrations, v2 schema, migration fixtures. |
| `coordinator/src/repository.rs` | Safe copy primitives and durable private-directory reservation. |
| `coordinator/src/snapshots.rs` | Canonical manifests and immutable Proposal Snapshot lifecycle. |
| `coordinator/src/proposals.rs` | Snapshot-bearing evidence selection and recoverable proposal submission. |
| `coordinator/src/check_workspaces.rs` | Checker workspace staging, verification, description, and cleanup. |
| `coordinator/src/checks.rs` | Logical assignments, attempts, status, replacement, and result races. |
| `coordinator/src/recovery.rs` | Recovery of directory, proposal, and checker staging claims. |
| `coordinator/src/verification.rs` | Supported command grammar and Cargo target-cache environment. |
| `coordinator/src/runs.rs` | Plan revisions, cache lifecycle, stop/finish cleanup. |
| `coordinator/src/{cli,main}.rs` | New arguments, dispatch, help, and output-v2 errors. |
| `coordinator/tests/{workflow,cli}.rs` | Cross-module lifecycle, race, migration, and contract tests. |
| `skills/*`, `docs/*`, `CONTEXT.md` | Agent procedure and shared terminology after tool contracts land. |
| `evals/*` | Independent behavioral and discovery forward tests. |

## Definition of done

Do not call the adaptation complete until:

- every test-matrix row has an automated test or named clean-agent scenario;
- database migration, output versioning, and rollback behavior are documented;
- no checker command returns proposal bytes in JSON;
- no stale attempt can record after replacement;
- no passing/package record can authorize different submitted content;
- every owned temporary directory has normal and recovery cleanup;
- all checker skills record `review` on incomplete verification;
- the repository validator and clean discovery scenario see all seven skills;
- a disposable fresh Run reaches `run-finish`; and
- the copied Unraid Run either resumes from a proven reconstructed snapshot or
  reaches the designed review without unsafe guessing before any live migration
  is proposed.

The live Run is operational data, not a test fixture. Migrating it remains a
separate, explicitly approved action after this plan's release gates pass.
