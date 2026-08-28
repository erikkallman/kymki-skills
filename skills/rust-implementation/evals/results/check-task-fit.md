# `check-task-fit` clean-agent results

Date: 2026-08-03

## Coordinator-backed regression

[`TASK-01-attempt-2`](../runs/2026-08-03/TASK-01-attempt-2/) exposed a false
`pass`: Task result ID 2 explicitly noticed a newly generated `Cargo.lock` but
accepted it because it listed no added dependency. The evaluator returned
`fail` because a generated file is still unrequested scope.

After the Task Check gained an explicit starting-manifest rule,
[`TASK-01-attempt-3`](../runs/2026-08-03/TASK-01-attempt-3/) submitted only
`src/lib.rs`. Task result ID 2 returned `pass` for proposal hash
`6d5c11e9191aba355da348448cb1d119e52b09a4aa231e9ab6ddebdc7abb9c84`,
mapping every acceptance criterion to public behavior and evidence without
accepting an extra path.

Result: `pass`.

## Additional detached exercise

The earlier read-only exercise used
[`task-scope-proposal.md`](../fixtures/task-scope-proposal.md). It correctly
returned `fail` for renaming public `median`, adding a global cache, and making
an unrelated formatting rewrite. This exercise remains useful planted-fault
coverage, but it is not a substitute for a Coordinator-backed assignment.
