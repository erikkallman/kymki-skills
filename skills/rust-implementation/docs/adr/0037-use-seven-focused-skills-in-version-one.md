# Use seven focused skills in version one

The first version contains one coordinating Entry Skill and six Focused Skills:

- `implement-rust-task` coordinates the complete task.
- `plan-rust-task` creates small, ordered Work Slices.
- `implement-rust-slice` uses test-driven development for one Work Slice.
- `check-task-fit` checks the change against the Approved Task.
- `check-rust-code` checks Rust quality and maintainability.
- `check-scientific-code` checks scientific and numerical evidence when needed.
- `verify-rust-task` runs final repository-wide checks and reports the result.

The deterministic Rust Coordination Tool handles SQLite state, Worker Copies,
hashes, and applying Proposed Changes. Those operations are commands, not
skills. This separation keeps judgment in focused prompts and race-sensitive
state changes in testable code, at the cost of maintaining both skill and tool
interfaces.
