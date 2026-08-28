---
name: implement-rust-slice
description: Implement or repair one assigned Rust Work Slice in an isolated Worker Copy using historical failing evidence and exact-snapshot passing/package evidence. Use only for Worker implementation or repair within an existing implementation-coordinator Run.
---

# Implement Rust Slice

Act only as the Worker assigned to one Work Slice. Modify only its Worker Copy
and use Worker commands only for that slice.

Use the handed-off Coordinator Command and absolute Main Working Directory for
every tool call. Explicitly supply `--repo MAIN` even while the current
directory is the Worker Copy. Confirm that the `worker-copy` result names the
same Main repository; never create coordination state inside the Worker Copy.

## Load the implementation rules

Read [implementation rules](references/implementation-rules.md) completely
before editing. Read [scientific rules](references/scientific-rules.md) when
the slice is marked scientific. Never invoke Git, modify version-control
settings, write to the Main Working Directory, or access another Work Slice.

## Implement red to final-content green

1. Confirm the assigned behavior, Test Boundary, focused test command, starting
   hashes, and approved constraints. Return `review` through the Coordinator if
   the boundary is unclear or the work requires an unapproved public interface,
   dependency, or `unsafe` change.
2. Add the smallest behavior-focused test that expresses the missing result.
   Use the real calculation code and substitute only external effects.
3. Make the test compile and run. For a new interface, add only the smallest
   placeholder needed to reach a behavioral failure.
4. Run the exact focused test command before implementation. Require the test
   to run and fail for the expected missing behavior; a compiler error is not a
   Failing Test Record. If the test already passes, return `review` instead of
   weakening or distorting it.
5. Record the exact command and relevant failing output with
   `evidence-record --actor worker --slice SLICE --worker-token TOKEN --kind failing
   --command COMMAND --output OUTPUT --outcome fail`. This append-only record is
   historical proof of the original behavioral gap.
6. Implement the smallest clear change that makes the test pass. Keep the
   change within Task Scope and keep all required Rust targets compiler-clean.
   Do not fix unrelated problems or widen the Work Slice. Run the focused test
   as often as needed while developing, but do not record the authoritative
   Passing Test Record yet.
7. After the focused test first passes, finish every behavioral edit and
   Cleanup Step. Improve names, clarity, or duplication without adding
   behavior. Resolve every compiler or Clippy warning introduced by the change.
8. Compare every changed, added, and deleted path with the starting manifest
    and the approved Work Slice. Remove tool-generated files that were absent
    at the start and are not required by the slice. In particular, remove a
    newly generated `Cargo.lock` when no lockfile or dependency change was
    approved; never remove a pre-existing lockfile merely because Cargo touched
    it. Finish all generated-file cleanup before recording passing or package
    evidence.
9. Freeze the submitted content. Run the exact focused test command again and,
   only when it passes, record it with `--kind passing --outcome pass`. Then run
   and record the Work Plan's one affected-package test command with
   `--kind package --outcome pass`. Both records must describe the same exact
   Worker Snapshot.
10. If any submitted content changes after either authoritative record,
    invalidate both: finish cleanup, rerun the focused test, and then rerun the
    package command on one unchanged snapshot. Append fresh passing and package
    records; evidence is not replaced.
11. Package the remaining changed, added, and deleted paths with their starting
    hashes, exact-snapshot evidence, and one Commit Suggestion. Make the
    suggestion imperative, behavior-focused, at most 72 characters, and
    without a trailing period.
12. Submit one immutable Proposed Change with
    `proposal-submit --actor worker --slice SLICE --worker-token TOKEN
    --commit-suggestion TEXT`. Do not edit or replace it after submission;
    create a new proposal hash for any repair.

## Repair a failed proposal

Address the recorded findings without broadening the slice. Keep the original
valid Failing Test Record as historical evidence. Finish the repair and all
cleanup first, then append fresh passing and package records for that proposal
generation's exact submitted snapshot. Any later content change invalidates
both new records. Submit a new immutable proposal, do not inspect another
checker's unpublished result, and stop automatic work when the Coordinator
reports that two Repair Attempts have failed.
