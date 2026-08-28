# Coordinator workflow reference

## Terms and ownership

- Treat the Main Working Directory as the protected repository. Only the
  Coordinator may change it, and only through the Coordination Tool.
- Treat a Run as one Approved Task plus acceptance criteria, a versioned Work
  Plan, Work Slices, evidence, decisions, and final state.
- Treat a Worker Copy as an isolated snapshot for one Work Slice. A Worker
  changes only that copy.
- Treat a Proposed Change as immutable content identified by its proposal hash.
  The tool owns its Proposal Snapshot.
- Distinguish a logical Check Assignment from a replaceable Check Attempt. The
  attempt ID authorizes `proposal-show` and `check-record`; each attempt owns a
  private Checker Workspace.

Never invoke Git, create worktrees, change version-control configuration, or
write around the tool. The workflow coordinates participating local processes;
it is not an operating-system sandbox against unrelated writers.

## Tool protocol

Invoke every command as direct arguments with an explicit role and protected
repository:

```text
implementation-coordinator --repo MAIN --actor coordinator COMMAND OPTIONS
```

Version-two JSON is a bounded control response. Its complete line is at most
16 KiB. Read large exact task, plan, proposal, and evidence values from the
returned cleanup-tracked artifacts or `evidence_refs`. Preserve the complete
`allowed_next_actions` list in summaries and choose the next command from that
list. Interpret `pass`, `review`, and `fail` as successful workflow results;
interpret a nonzero exit as an invalid or failed tool invocation.

The tool accepts direct `cargo`, `rustc`, and `rustdoc` verification commands,
not shells, Git, environment wrappers, or paths that escape its copy. A
required repository command outside that boundary produces `review`.

## State flow

1. Run environment preflight before creating state. Then use `init` and
   `recover` as advertised.
2. Store the complete task, criteria, and plan with `run-create`. Amend a typo
   with `run-amend-plan` only while it is advertised and no slice exists.
3. Run `run-baseline`; no slice may start without its isolated compiler- and
   warning-clean pass.
4. Add dependency-ordered vertical slices. Record required approval before
   `worker-copy`.
5. Let each Worker finish content, cleanup, and generated-file removal before
   recording authoritative green/package evidence and submitting a proposal.
6. Assign Task and Rust checks for every proposal and Scientific Check when
   relevant. Hand each checker its returned attempt ID and private workspace.
7. Use `proposal-status` to combine results. Any `review` takes precedence;
   otherwise any `fail` requires repair. Apply only after all failures are
   repaired and all review events are resolved.
8. Apply one proposal at a time. The tool validates it in an isolated copy,
   checks starting hashes, and uses recovery records for the final write.
9. After all slices are applied, use `run-finish` for final verification and
   atomic cleanup/state transition.

## Evidence and repair invariants

A runnable failing test is historical proof that the behavior was missing. It
may be reused for a repair generation. Every proposal generation needs a fresh
passing record followed by a fresh affected-package record for the exact
unchanged Worker Snapshot submitted. Any later content edit invalidates both
green records and requires both commands to be rerun and appended.

Changed content creates a new proposal hash and requires fresh independent
checks. Permit at most two automatic Repair Attempts for a slice; another
failure becomes `review`.

## Checks, review, and recovery

Run checks independently and do not disclose one checker's result to another.
Attempt age is diagnostic only. Replace a known-abandoned current attempt with
`check-reassign`; never infer abandonment from age, issue a duplicate
`check-assign`, reuse its workspace, or edit SQLite.

At review, record the user's decision against the exact event:

- `continue` resolves the stated judgment without changing its historical
  result;
- `revise` directs a new proposal and fresh checks; or
- `stop` ends the Run without applying the proposal.

`continue` cannot manufacture missing verification or bypass stale content,
unsafe links, baseline failure, or incomplete recovery.

The Writer Lock has no time expiry. After acquiring it, the tool rechecks
SQLite and restores unfinished writes before new work. On terminal completion,
it retains task, plan revisions, hashes, decisions, commands, and evidence but
removes Worker Copies, Checker Workspaces, Proposal Snapshots, temporary file
contents, and the Run Cargo cache when cleanup is safe.
