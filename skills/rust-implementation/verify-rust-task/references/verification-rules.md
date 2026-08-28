# Final verification rules

## Preconditions and ownership

Only the Coordinator finishes a Run. Confirm through `run-show` that every
Work Slice has an applied proposal, all required independent checks completed,
all review events are resolved, and no unfinished recovery remains. Follow the
version-two `allowed_next_actions`; do not infer a transition from prose.

Never invoke Git, edit Main, run an auto-fixing formatter, or perform the gate
directly in Main. `run-finish` holds the Writer Lock, recovers interrupted
writes, snapshots the current repository, verifies an isolated copy, records
evidence, cleans temporary state, and marks the Run finished atomically.

## Required gate

Preserve this ordered standard sequence:

```text
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
cargo test --doc
```

Append documented repository checks that use direct `cargo`, `rustc`, or
`rustdoc` commands. Do not use shell or environment wrappers, Git, path escapes,
`--manifest-path`, `--target-dir`, `--config`, `--artifact-dir`, or
`--lockfile-path`. Return `review` when a required documented check lies
outside this boundary; never omit it silently.

The tool supplies its owned per-Run Cargo target cache. Do not override
`CARGO_TARGET_DIR` or rely on a Verification Copy's local `target/`; the copy is
disposable. Treat all compiler and Clippy warnings as errors.

## Outcomes and retained evidence

Report `pass` only when every required command completed successfully. Report
`fail` for a completed formatting, compiler, lint, or test command that exposes
a repairable implementation defect. Report `review` when a command cannot run,
rules conflict, recovery is incomplete, or user judgment is needed.

After `fail`, keep the Run active and create the smallest repair Work Slice
instead of rerunning unchanged commands. After `review`, resolve the exact
event before retrying. A `continue` decision cannot replace missing required
verification.

On success, verify that cleanup removed Worker Copies, Checker Workspaces,
Proposal Snapshots, temporary content, and the Run Cargo cache while retaining
the Approved Task, plan revisions, decisions, proposal/starting hashes,
commands, Check Results, and test evidence. Connect final evidence to every
acceptance criterion and report the existing Commit Suggestions without
creating commits.
