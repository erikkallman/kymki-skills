# Keep generated files within task scope

A generated file is part of a Proposed Change and needs the same task-level
justification as handwritten code. Workers compare every proposed path with
their starting manifest and remove artifacts that the Work Slice did not
approve. Task Checking Agents fail a newly generated `Cargo.lock` when the
starting repository had no lockfile and no lockfile or dependency change was
approved, even when the lockfile happens to list no added dependency. Existing
lockfiles remain governed by repository convention and the approved task.

This keeps small changes honest and prevents verification tools from silently
widening a proposal. It adds one explicit cleanup check before submission and
may require a fresh proposal when independent checking catches a missed
artifact.
