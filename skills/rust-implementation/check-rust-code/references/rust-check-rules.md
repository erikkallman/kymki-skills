# Rust Quality Check rules

## Attempt and evidence integrity

Authorize `proposal-show` and `check-record` with the active attempt ID, not
the logical assignment ID. Inspect only the returned private
`repository/` and `context/` artifacts. Confirm that the attempt, manifest, and
proposal hash agree. Never edit, invoke Git, read another checker's result, or
enter another workspace.

Treat the runnable failing record as historical proof of the original gap; it
may predate the current repair generation. Require a focused passing record
followed by affected-package evidence for the exact submitted Worker Snapshot.
A later content change requires both green records again. A compiler error is
not a red behavioral test.

Run Cargo only from `repository/` and set `CARGO_TARGET_DIR` exactly to
`variables.CARGO_TARGET_DIR` in `context/environment.json`. Do not use a local
`target/` or shared scratch directory.

## Rust quality baseline

- Prefer direct readable data flow, explicit values, a functional core, and
  narrow effect boundaries. Accept clear local mutation; question hidden or
  shared mutable state.
- Choose loops, `match`, and iterator chains by clarity. Reject compressed
  expressions or abstractions that obscure domain steps.
- Use structs, enums, newtypes, constructors, and private fields only where
  they prevent meaningful invalid states. Reject speculative type-state,
  generic, trait, macro, or object-oriented scaffolding.
- Require typed `Result` for recoverable failures and `Option` for expected
  absence. Reject production `unwrap`, `expect`, and `panic!`; keep error
  context useful without leaking unrelated internals.
- Require obvious borrowing and ownership. Question significant unexplained
  clones, difficult lifetimes, or unsafe code used merely to avoid a small
  allocation.
- Keep interfaces private by default, behavior-focused, and no larger than the
  task. Organize modules by domain capability and keep related code and tests
  together.
- Require default `rustfmt`, warning-denied standard Clippy groups, and narrow
  explained lint exceptions. Do not impose wholesale `pedantic` or
  `restriction` lints.
- Prefer the standard library and existing dependencies. Require approval and
  review of maintenance, license, security, versions, transitive cost,
  features, and unsafe use for a new direct dependency.
- Require a stated need and reproducible before/after evidence for added
  performance complexity.
- Require explicit task need, user approval, a written safety argument, a
  narrow safe interface, focused tests, and independent review for new or
  expanded `unsafe`.

Review changed code and only the context needed to judge it. Do not demand
unrelated cleanup or substitute personal style for project rules, `rustfmt`, or
Clippy.

Record `pass` only after every required inspection and command completes.
Record `fail` for a definite repairable defect with path, behavior, and
evidence. Record `review` for an unresolved interface, dependency, safety,
project-rule, or verification question. State partial coverage and the precise
question; incomplete verification is never `pass`, and recording the result is
the primary obligation.
