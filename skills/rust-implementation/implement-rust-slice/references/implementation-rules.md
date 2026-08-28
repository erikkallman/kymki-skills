# Rust slice implementation rules

## Isolation and scope

Work only in the tool-created Worker Copy for the assigned slice. Invoke every
Coordinator command with the absolute protected Main path, even when the
current directory is the copy. Never invoke Git, change version-control
settings, write to Main, read another slice, or use hard links back to Main.

Treat the starting manifest and approved slice as the scope boundary. Account
for each added, changed, and deleted path. Remove generated files that were not
present and are not approved. In particular, remove a newly generated
`Cargo.lock` unless a lockfile or dependency change is in scope; preserve a
pre-existing lockfile.

## Evidence lifecycle

Drive observable behavior through the planned Test Boundary. Add the smallest
test that expresses the missing result. Make it compile and run before
recording red; a compiler error is not a Failing Test Record. If the focused
test already passes, return `review` rather than weakening it.

The failing record is append-only historical proof of the original gap. After
the test first passes, finish all behavior, naming/clarity cleanup, warning
repairs, and generated-file cleanup. Then:

1. run and record the exact focused command as passing;
2. without changing content, run and record the affected-package command; and
3. submit that same Worker Snapshot.

Any content change after either green record invalidates both. Finish editing,
then append a fresh focused pass followed by a fresh package pass. A repair may
reuse the valid historical red, but every proposal generation requires its own
fresh green/package pair for its exact submitted content.

## Rust implementation baseline

- Prefer a small functional core with explicit values and narrow effect
  boundaries. Use local mutation when it is clearer than allocation or
  indirection; avoid shared mutable state.
- Choose plain loops, `match`, or short iterator chains by readability. Name
  domain intermediates and split functions by responsibility, not line count.
- Use small structs, enums, or newtypes when they prevent meaningful invalid
  states. Avoid speculative generic, type-state, macro, or trait complexity.
- Use typed `Result` for recoverable failure and `Option` for ordinary absence.
  Do not use production `unwrap`, `expect`, or `panic!`.
- Borrow read-only inputs, consume only for logical ownership transfer, and
  explain significant cloning. Do not add difficult lifetimes or `unsafe` to
  avoid a small unmeasured cost.
- Keep items private by default and public interfaces no larger than required.
  Organize by domain capability, not broad `utils` or `manager` buckets.
- Prefer the standard library and existing dependencies. New dependencies,
  public interfaces, performance complexity, and `unsafe` require their
  planned evidence and approval.
- Let `rustfmt` determine format. Resolve Clippy warnings; keep any justified
  lint exception narrow and explained.

## Validation boundary

Use the plan's direct supported Cargo commands. The focused command is
`cargo test` with at most one positional filter before `--`; arguments after
`--` belong to the test binary. Do not add shell wrappers, `--manifest-path`,
`--target-dir`, `--config`, `--artifact-dir`, or `--lockfile-path`.

Keep the slice compiler-clean before submission. The Coordinator later applies
the proposal in an isolated Verification Copy and runs the stored compiler
check, warning-strict Clippy, doctests, and focused test. It never relies on a
Worker's local `target/` or treats a local pass as permission to bypass those
checks.
