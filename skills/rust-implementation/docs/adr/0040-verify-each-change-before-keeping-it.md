# Verify each change before keeping it

While holding exclusive writer access, the Coordinator creates an isolated
Verification Copy from the current Main Working Directory and applies the
Proposed Change there. It runs:

1. the stored compiler command, directly running `cargo check --all-targets`
   with documented workspace flags when broader coverage is needed;
2. `cargo clippy --workspace --all-targets -- -D warnings`;
3. `cargo test --doc`; and
4. the Work Slice's focused test.

Commands run directly without a shell in the Verification Copy. The tool
rejects path arguments that escape the copy, directs Cargo output into it, and
removes caller-supplied compiler executable, wrapper, and flag environment
variables. Ordinary relative output is therefore disposable. This is not an
operating-system sandbox: repository or user Cargo configuration and a project
program that independently writes an absolute Main Working Directory path
remain outside the Coordination Guarantee.

A completed check failure produces `fail`; a command that cannot run produces
`review`. In either case the Main Working Directory is unchanged.

Only after every check passes does the Coordinator save the current target
paths, create a Recovery Record, and apply the already checked contents to the
Main Working Directory. It verifies the resulting target hashes and commits
the workflow state before removing recovery data. If this short final write is
interrupted, the next Coordinator restores and verifies the saved paths before
doing more work.

This uses more disk space and compilation time, but prevents failed,
unverified, or command-created files from remaining in the Main Working
Directory.
