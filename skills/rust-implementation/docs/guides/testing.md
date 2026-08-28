# Testing guide

## Contents

- [Observable behavior](#test-observable-behavior)
- [Red and green evidence](#record-red-and-green)
- [Generated files](#keep-generated-files-within-scope)
- [Meaningful failure](#cover-meaningful-failure)
- [Layered validation](#use-layered-validation)
- [Focused command grammar](#use-the-supported-focused-command-grammar)
- [Clean baseline](#keep-the-baseline-clean)
- [Evidence checklist](#evidence-checklist)

## Test observable behavior

Every Work Slice names a Test Boundary before implementation. Drive the
observable behavior through that boundary and avoid exposing private
implementation solely for a test.

Use real calculation code directly. Use a small deterministic substitute only
for an Effect Boundary such as a file, database, clock, random source, or
external process. Test internal call counts or ordering only when they are
observable requirements.

The [scientific code guide](scientific-code.md) adds rules for numerical
evidence, independent references, randomness, and scientific claims.

## Record red and green

Each Work Slice records:

- the exact focused test command and relevant output before implementation; and
- the exact same focused test command and relevant output after implementation.

The failing test must compile, run, and fail because the expected behavior is
missing. A compiler error is not a Failing Test Record. When a new interface
does not yet exist, add the smallest placeholder needed to make the test
runnable before recording the failure.

If the focused test already passes, return `review`; do not claim a test-driven
change without an observed failing state.

Treat the failing record as historical proof of the original gap. A repair
generation may reuse that red record, but every proposal generation needs new
passing and affected-package evidence for its submitted content.

After the test first passes, improve only the changed code's names, clarity, or
duplication. Remove unapproved generated files and finish every other content
change before recording authoritative passing evidence. Then record the same
focused test passing and immediately run and record the affected-package test.
Both records must describe the same Worker Snapshot that is submitted. Any
later content change invalidates both records; rerun and record the focused
test and then the affected-package test again.

Every Proposed Change must compile before it leaves its Worker Copy. An update
must never leave compiler errors in the Main Working Directory.

## Keep generated files within scope

Compare the Worker Copy's changed paths with its starting manifest before
submitting a proposal. Every added, changed, or deleted path needs a reason in
the approved Work Slice. A tool-generated file is still part of the proposal;
successful compilation does not make it requested scope.

In particular, record whether `Cargo.lock` existed before the Worker started.
If Cargo creates it during verification and the Work Slice did not approve a
lockfile or dependency change, remove that newly generated file from the
Worker Copy before recording authoritative passing and package evidence.
Preserve a pre-existing lockfile unless the approved behavior genuinely
requires changing it. Apply the same rule to other generated metadata,
reports, and fixtures; build output already belongs under excluded `target`
directories.

## Cover meaningful failure

Test the expected result and meaningful boundary or failure cases. Inputs to
validators and law checkers include one clear Negative Example; ordinary
functions do not need an artificial negative case.

NASA's test guidance calls for procedures, expected results, and both nominal
and off-nominal cases:
[NASA software test procedures](https://swehb.nasa.gov/spaces/7150/pages/16449688/SWE-114%2B-%2BSoftware%2BTest%2BProcedures).
The [mutation-testing study](https://homes.cs.washington.edu/~mernst/pubs/mutation-effectiveness-fse2014-abstract.html)
is useful support for checking whether tests detect real defects, but mutation
testing is not a required command in version two.

## Use layered validation

Run checks from narrowest to widest:

1. The Worker runs the focused test repeatedly while implementing.
2. After every code and generated-file Cleanup Step, the Worker records the
   focused test and then the Work Plan's one affected-package test command for
   the exact content it will submit.
3. During provisional application, the Coordinator runs the stored compiler
   check, `cargo clippy --workspace --all-targets -- -D warnings`,
   `cargo test --doc`, and the Work Slice's focused test in an isolated
   Verification Copy of the combined repository state.
4. After all proposals are applied, the Coordinator holds the Writer Lock and
   runs the final repository checks in another Verification Copy before
   atomically finishing the Run.

The stored compiler command covers at least:

```text
cargo check --all-targets
```

A documented workspace may add flags, such as `--workspace`, but must keep
`cargo check --all-targets` and must not narrow its coverage. Running doctests
during every proposal validation ensures that a documentation compile error
cannot first appear after the proposal is kept.

The final required Rust commands are:

```text
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
cargo test --doc
```

Also run documented repository checks that fit the Coordination Tool's direct
Rust-command boundary. If a required check uses another executable, return
`review`; do not silently omit it. If the repository uses a workspace or
documents more precise Rust commands, follow those rules while preserving the
same coverage and warning-free requirement.

## Use the supported focused command grammar

A Work Slice's focused command directly invokes `cargo test`. Before the test
binary separator (`--`), it may contain at most one positional `TESTNAME`
filter. Arguments after `--` belong to the selected test binary and do not
count as Cargo filters. For example, this is valid:

```text
cargo test --lib parser::accepts_one_filter -- --exact --nocapture
```

The Coordinator intentionally supports this bounded Cargo-side subset:

- target selectors: `--lib`, `--bins`, `--examples`, `--tests`, `--benches`,
  `--all-targets`, `--doc`, plus valued `--bin`, `--example`, `--test`, and
  `--bench` forms;
- package and feature selection: `--workspace`, `--all`, `--package`/`-p`,
  `--exclude`, `--all-features`, `--no-default-features`, and
  `--features`/`-F`;
- execution controls: `--jobs`/`-j`, `--release`, `--profile`, `--target`,
  `--ignore-rust-version`, `--verbose`/`-v`/`-vv`, `--quiet`/`-q`, `--color`,
  `--message-format`, `--locked`, `--offline`, `--frozen`, `--keep-going`,
  `--no-run`, `--no-fail-fast`, and `--future-incompat-report`.

Long valued options may use either `--option VALUE` or `--option=VALUE`;
`-p`, `-F`, and `-j` also accept joined values. Other Cargo arguments before
`--` are rejected by name. The general verification policy still rejects
shell wrappers, non-Rust executables, escaping paths, `--manifest-path`,
`--target-dir`, `--config`, `--artifact-dir`, and `--lockfile-path`.

## Keep the baseline clean

Compiler and Clippy warnings count as errors. After the approved Work Plan is
stored, `run-baseline` holds the Writer Lock and checks a Verification Copy
before any Work Slice can be added:

```text
cargo check --workspace --all-targets
cargo clippy --workspace --all-targets -- -D warnings
```

A clean repository must remain clean. A completed baseline failure records
`fail` and blocks Workers until the check passes; a command that cannot start
or a copy-safety problem records `review`. `continue` cannot replace either
required result.

Do not classify an existing compiler problem as unrelated and continue. Do not
suppress a warning merely to clear the gate; handle lint exceptions according
to the [Rust code guide](rust-code.md).

If a required command completes and fails during provisional application, the
tool returns `fail` without changing the Main Working Directory. If the command
cannot run because the setup or environment is unavailable, it returns
`review`, again without changing the Main Working Directory. Only checked
contents reach the recoverable final write.

## Evidence checklist

For each Work Slice, retain:

- focused test command;
- runnable failing output;
- passing output from the same command, recorded after all content cleanup;
- the later affected-package test command and result for the same snapshot;
- the final changed-path list checked against the starting manifest;
- relevant seeds, tolerances, or fixtures; and
- enough failure output for another agent to understand what happened.

For the complete Run, retain the final commands, results, and the acceptance
criteria each result supports.
