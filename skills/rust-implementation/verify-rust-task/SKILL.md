---
name: verify-rust-task
description: Run and report final repository-wide Rust verification after all accepted Work Slices have been applied. Use as the Coordinator's final gate before finishing an implementation-coordinator Run.
---

# Verify Rust Task

Ask the Coordination Tool to verify an isolated copy of the combined Main
Working Directory while holding the Writer Lock. Finish the Run only when every
required command passes.

Use the handed-off Coordinator Command and absolute Main Working Directory for
every tool call, explicitly supplying `--repo MAIN`.

## Load the verification rules

Read [final-verification rules](references/verification-rules.md) completely
before verifying.

Never invoke Git, run an auto-fixing formatter, or change version-control
settings.

## Run the final gate

1. Use `run-show --actor coordinator` to confirm that every Work Slice has an
   applied proposal, every required independent check is complete, every
   review event is resolved, and no Recovery Record remains unfinished.
2. Read the repository's documented verification commands. Add them after the
   standard Rust sequence; do not silently replace the standard commands. If a
   required command falls outside the tool's direct `cargo`, `rustc`, and
   `rustdoc` boundary, return `review` instead of skipping it.
3. Call `run-finish --actor coordinator --status finished` and supply the
   documented additional commands. The tool holds the Writer Lock, creates a
   Verification Copy, and runs these standard commands there in order:

   ```text
   cargo fmt --all -- --check
   cargo clippy --workspace --all-targets -- -D warnings
   cargo test --workspace --all-targets
   cargo test --doc
   ```

4. Let the tool run every additional documented repository check in the same
   Verification Copy before releasing the lock. Tool-run Cargo commands use
   the Run cache selected by the Coordinator. Do not set another target path or
   assume that a disposable copy's local `target/` survives.
5. Read the Tool Result containing each exact command, exit status, and relevant
   output. Treat every compiler and Clippy warning as an error.
6. Report:
   - `pass` only when every required command completes successfully;
   - `fail` when a completed compiler, formatting, lint, or test command reports
     a problem that implementation can repair; or
   - `review` when a command cannot run, repository rules conflict, or the
     correct response needs user judgment.
7. After `fail`, keep the Run active and create the smallest repair Work Slice;
   do not merely rerun unchanged commands. After `review`, resolve the recorded
   event before retrying. Never leave compiler errors in an accepted result.
   Follow the Coordination Tool's versioned JSON and allowed next actions.
8. On `pass`, confirm that `run-finish` retained the task, plan, hashes,
   decisions, and evidence while removing temporary contents, Worker Copies,
   Checker Workspaces, Proposal Snapshots, and the Run Cargo target cache.

Report the delivered acceptance criteria, all verification evidence, and the
existing Commit Suggestion for each Work Slice. Suggest messages only; never
create commits.
