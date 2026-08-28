# Rust Work Plan rules

## Contents

- [Plan observable slices](#plan-observable-slices)
- [Use supported commands](#use-supported-commands)
- [Return Work Plan v1](#return-work-plan-v1)

## Plan observable slices

Map every acceptance criterion to observable behavior. Choose a stable public
or natural Test Boundary and avoid exposing private implementation only for a
test. Use real calculation code and substitute only external effects such as
I/O, time, randomness, databases, or processes.

Make each Work Slice independently demonstrable and include its code, tests,
and documentation together. Order slices by behavior dependency. Parallelize
only slices that do not depend on each other; overlapping likely paths are a
reason to serialize. Likely paths guide scheduling but grant no ownership.

Prefer the standard library and existing dependencies. Require approval for a
new direct dependency, a public-interface change, an uncertain Test Boundary,
parallel Workers, or any `unsafe` addition. Require an explicit task need, user
approval, a safety argument, focused tests, and independent review for
`unsafe`.

## Use supported commands

Use direct `cargo`, `rustc`, or `rustdoc` commands. Never plan shell wrappers,
Git, environment wrappers, or paths outside the repository copy.

A focused command must directly invoke `cargo test`. Before the test-binary
separator `--`, allow at most one positional `TESTNAME` filter. Arguments after
`--` belong to the selected test binary. For example:

```text
cargo test --lib parser::accepts_one_filter -- --exact --nocapture
```

The supported Cargo-side subset includes target selectors (`--lib`, `--bins`,
`--examples`, `--tests`, `--benches`, `--all-targets`, `--doc`, and valued
`--bin`, `--example`, `--test`, `--bench`); package and feature selection
(`--workspace`, `--all`, `--package`/`-p`, `--exclude`, `--all-features`,
`--no-default-features`, `--features`/`-F`); and ordinary execution controls
such as jobs, release/profile, target, verbosity, color, message format,
locked/offline/frozen, keep-going, no-run, no-fail-fast, and test-binary
arguments. Do not use `--manifest-path`, `--target-dir`, `--config`,
`--artifact-dir`, or `--lockfile-path`.

Make each compiler command directly include `cargo check --all-targets`;
documented workspace flags may broaden but not narrow it. Name one exact
affected-package test command per slice. Preserve these final checks:

```text
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
cargo test --doc
```

## Return Work Plan v1

Use this structure and fill every field:

```text
Work Plan version: 1

Approved Task:
<intended behavior>

Acceptance criteria:
- <observable result>

Repository rules consulted:
- <path or "none found"> — <relevant rule>

Final repository checks:
- <standard commands and documented additions>

### Slice <stable key>: <behavior name>

Behavior:
<one observable behavior>

Acceptance criteria:
- <criterion delivered>

Test Boundary:
<public or natural interface>

Focused test:
<one supported cargo test command>

Affected-package test:
<one direct Cargo command>

Compiler check:
<cargo check --all-targets plus documented broader flags>

Depends on:
- <stable key or "none">

Likely paths:
- <repository-relative path>

Scientific:
yes | no

Evidence Plan:
<claim, independent support, limits, reproducibility, or "not applicable">

Approval:
required | not required

Approval reason:
<reason or "none">
```

Before returning, verify full criterion coverage, acyclic dependencies,
supported commands, an Evidence Plan for every scientific slice, and an
Approval reason for every consequential choice. Produce `review` rather than
inventing an unresolved product decision or silently overriding a documented
project rule.
