# Rust Implementation Skills

This directory contains seven self-contained skills, family design documents,
evaluation scenarios, and a local Coordination Tool for implementing small
Rust changes with parallel agents.

Version two targets repositories on a local Unix-like filesystem with UTF-8
paths. See the
[coordination boundary](docs/guides/coordination.md#platform-and-repository-path-boundary)
for reserved paths and cross-platform limits.

Start with [`implement-rust-task`](./implement-rust-task/SKILL.md) after a
task has clear behavior and observable acceptance criteria. The entry skill
plans small Work Slices, assigns isolated Worker Copies, requests independent
checks, applies accepted changes one at a time, and runs final verification.

## Published skills

- [`implement-rust-task`](./implement-rust-task/SKILL.md) — coordinate an approved Rust task from environment preflight through final verification.
- [`plan-rust-task`](./plan-rust-task/SKILL.md) — turn an approved task into supported, independently testable vertical Work Slices.
- [`implement-rust-slice`](./implement-rust-slice/SKILL.md) — implement or repair one slice with exact-snapshot test evidence.
- [`check-task-fit`](./check-task-fit/SKILL.md) — independently check task coverage, omissions, and added scope.
- [`check-rust-code`](./check-rust-code/SKILL.md) — independently check Rust quality, testing, errors, ownership, and API design.
- [`check-scientific-code`](./check-scientific-code/SKILL.md) — independently check mathematical, numerical, statistical, and scientific claims.
- [`verify-rust-task`](./verify-rust-task/SKILL.md) — run the Coordinator-owned final repository verification gate.

## Read first

- [Architecture overview](docs/architecture/overview.md)
- [Workflow](docs/architecture/workflow.md)
- [Shared terms](CONTEXT.md)
- [Coordination rules](docs/guides/coordination.md)
- [Work Plan format](docs/guides/work-plan.md)
- [Rust code guide](docs/guides/rust-code.md)
- [Scientific code guide](docs/guides/scientific-code.md)
- [Testing guide](docs/guides/testing.md)
- [Coordinator v2 implementation plan](IMPLEMENTATION-PLAN.md)
- [Architecture decision index](docs/adr/README.md)

The suite favors test-driven development, readable functional code, explicit
scientific evidence, and the smallest change that solves the Approved Task.
It does not perform Git operations. Each Proposed Change includes a simple
suggested commit message for the user.

Each published skill owns its `SKILL.md`, client metadata, and one-level
references. Copying one complete skill directory preserves its instructions;
family docs are design sources rather than runtime dependencies.

## Install the suite for Codex

Build the Coordination Tool from a stable absolute suite path, then make the
seven published directories above discoverable by Codex. One installation is:

1. place the complete suite at `$CODEX_HOME/rust-implementation`;
2. copy each complete published skill directory into `$CODEX_HOME/skills/`;
   and
3. give `implement-rust-task` the absolute Coordinator executable path
   `$CODEX_HOME/rust-implementation/coordinator/target/debug/implementation-coordinator`,
   or place that executable on `PATH`.

Do not copy only `SKILL.md`; keep its `agents/` and `references/` siblings.
A repository-local Codex setup may use the same complete-directory layout.
Exact discovery locations are client-controlled, so confirm that all seven
skill names appear before starting a Run.

## Build and check the Coordination Tool

From this directory:

```text
cargo build --manifest-path coordinator/Cargo.toml --locked
cargo fmt --manifest-path coordinator/Cargo.toml --check
cargo clippy --manifest-path coordinator/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path coordinator/Cargo.toml --all-targets
cargo test --manifest-path coordinator/Cargo.toml --doc
```

The executable is named `implementation-coordinator`. Its `--help` output is
the command-line reference; workflow outcomes use bounded JSON schema version
2 by default.

Build it once before installing the skills, then either place the executable on
`PATH` or give the entry skill its absolute path. The Coordinator passes that
same command and the protected Main Working Directory to every focused agent.
Every workflow invocation uses `--repo MAIN`; a Worker must not let the current
Worker Copy become the default repository.

The tool's direct dependencies and review boundaries are documented in
[Coordinator dependencies](docs/architecture/dependencies.md).

## Evaluate the skills

[Evaluation instructions](evals/README.md) define clean-agent isolation,
Coordinator-backed scenarios, and the raw artifact format. The
[scenario matrix](evals/SCENARIOS.md) covers all seven skills, independent
`pass`, `review`, and `fail` checks, recovery, stale proposals, repair limits,
and safe parallel work. The
[`TASK-01` result](evals/results/implement-rust-task.md) retains both a failed
scope-control attempt and the fresh passing regression run that corrected it.
