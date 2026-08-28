---
name: plan-rust-task
description: Turn an approved Rust task into small, ordered, independently testable vertical Work Slices. Use before implementation when a Coordinator needs behavior boundaries, dependencies, supported focused test commands, scientific evidence, likely files, verification, and approval points.
---

# Plan Rust Task

Create the smallest Work Plan that can deliver and verify the Approved Task.
Plan by observable behavior, not by files or architectural layers.

## Load the planning rules

Read [planning rules and Work Plan format](references/planning-rules.md)
completely before planning. Read
[scientific planning rules](references/scientific-rules.md) when the task
contains mathematical, numerical, statistical, or scientific behavior. Never
invoke Git or modify source files.

## Build the Work Plan

1. Restate the intended behavior and map every acceptance criterion to an
   observable result. Produce `review` if implementation still requires a
   product decision.
2. Inspect repository documentation, ADRs, manifests, affected code, and
   existing tests. Treat existing code as evidence rather than authority.
   Produce `review` for a direct conflict between documented project rules and
   the shared rules.
3. Choose stable Test Boundaries. Exercise behavior through public or
   otherwise natural interfaces; do not expose private implementation solely
   for testing.
   Use a direct `cargo test` focused command with at most one positional test
   filter before `--`; arguments after `--` belong to the test binary. Do not
   use shell wrappers or unsupported Cargo output/configuration paths.
4. Divide the task into the fewest useful vertical Work Slices. Give each slice
   one observable behavior and include all code, tests, and documentation
   needed to verify it independently.
5. Record for each slice:
   - behavior and acceptance criteria;
   - Test Boundary and exact focused test command;
   - a compiler command that directly runs `cargo check --all-targets`, with
     documented workspace flags when broader coverage is needed;
   - dependencies on other slices;
   - likely files, without treating that list as ownership;
   - one exact affected-package test command and the final verification;
   - whether mathematical, numerical, or statistical behavior requires
     scientific review; and
   - any approval or uncertainty.
6. Add an Evidence Plan to each scientific slice. Name the claim, suitable
   support, Independent Reference or property, limits of the evidence, and
   reproducibility needs.
7. Order slices by behavior dependency. Run slices in parallel only when
   neither depends on the other's behavior; overlapping likely files are a
   reason to serialize, not a reason to invent a text merge.
8. Prefer the standard library and existing dependencies. Mark every new
   direct dependency, public-interface change, uncertain Test Boundary, or
   parallel Worker plan for an Approval Check.
9. Mark any `unsafe` change for explicit task justification and user approval.
   Do not plan incidental `unsafe` code.
10. Return exactly one `Work Plan v1` document using the required Work Plan
    format. The Coordinator stores the complete document, then records its
    slices with `slice-add` and, when needed, `slice-approve`. Do not call those
    Coordinator commands yourself, create Worker Copies, edit the Main Working
    Directory, or call Worker or Checking Agent commands.

If an approved plan must change after Run creation, tell the Coordinator to
use `run-amend-plan --run ID --plan TEXT` only before the first Work Slice.
Never silently revise a stored plan after slices exist.

Keep slices small enough to understand and test, but do not split one behavior
into untestable setup, model, and test-only slices.
