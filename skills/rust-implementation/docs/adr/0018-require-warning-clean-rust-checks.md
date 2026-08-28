# Require warning-clean Rust checks

Compiler and Clippy warnings are treated as errors. After storing the Work
Plan, the Coordinator holds the Writer Lock and checks a Verification Copy.
A completed baseline failure blocks Workers until it passes; an unavailable
command produces `review`, which cannot be continued past the missing result.
Every Proposed Change runs warning-strict Clippy before being kept, so a clean
repository remains clean. This may pause an otherwise unrelated task, but keeps
the quality gate objective and follows the clean-build principle.
