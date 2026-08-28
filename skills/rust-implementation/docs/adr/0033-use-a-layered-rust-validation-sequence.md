# Use a layered Rust validation sequence

Workers run their focused test throughout a Work Slice, then run the Work
Plan's affected-package test command after the Cleanup Step. After all Proposed
Changes are applied, the Coordinator runs `cargo fmt --all -- --check`,
`cargo clippy --workspace --all-targets -- -D warnings`,
`cargo test --workspace --all-targets`, and `cargo test --doc`, plus documented
repository checks. This delays the most expensive commands until integration
while preserving fast feedback during implementation.
