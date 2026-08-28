# Implementation Skills version two

## Purpose

The Implementation Skills turn an Approved Task into verified Rust changes.
They are designed for small, test-driven changes made by several local agents
without Git operations.

The suite starts only when the required behavior and observable acceptance
criteria are clear. Discovery and product decisions happen before this point.
If implementation uncovers an unresolved decision, the Run pauses for the user.

Version two supports:

- Rust repositories;
- agents running on one machine;
- one Main Working Directory;
- parallel work in isolated Worker Copies and private Checker Workspaces; and
- deterministic coordination through a local Rust tool and SQLite.

It does not promise to coordinate agents on different machines or prevent
direct edits by programs that do not use the Coordination Tool.

## Parts of the suite

### Skills

The suite has one user-started skill and six focused skills:

| Skill | Responsibility |
| --- | --- |
| `implement-rust-task` | Coordinate the complete Run. |
| `plan-rust-task` | Turn the Approved Task into small, ordered Work Slices. |
| `implement-rust-slice` | Implement one Work Slice with test-driven development. |
| `check-task-fit` | Check that a Proposed Change solves the task without adding scope. |
| `check-rust-code` | Check readability, maintainability, testing, and Rust practice. |
| `check-scientific-code` | Check mathematical, numerical, and reproducibility claims when relevant. |
| `verify-rust-task` | Run final repository checks and report the outcome. |

The skills make decisions. They do not implement file locking, shared-state
changes, or recovery in prose.

### Coordination Tool

The Coordination Tool is a focused Rust library with a thin command-line
interface. It owns deterministic operations:

- Run and Work Slice state;
- a locked compiler and warning-clean baseline gate;
- Worker Copies;
- immutable Proposal Snapshots and replaceable Check Attempts;
- a shared per-Run Cargo target cache with private source and scratch copies;
- file contents and hashes for active proposals;
- independent Check Results;
- the one-writer rule;
- safe application and restoration; and
- versioned JSON responses for skills.

See the [coordination guide](../guides/coordination.md) for the safety rules.
Exact command names belong to the tool's own command reference.
The [dependency inventory](dependencies.md) records why each direct dependency
exists and the limits of its review.

### Family guides

The family documentation explains the design and supplies source material for
each published skill's self-contained references:

- [Rust code](../guides/rust-code.md)
- [Scientific code](../guides/scientific-code.md)
- [Testing](../guides/testing.md)
- [Coordination](../guides/coordination.md)

Published skills load only references inside their own directory. The
[glossary](../../CONTEXT.md) defines the family terms, and the
[decision records](../adr/) explain why the rules were chosen.

## Portable source layout

All reusable source stays below one movable directory:

```text
implementation-skills/
├── CONTEXT.md
├── docs/
│   ├── adr/
│   ├── architecture/
│   └── guides/
├── <seven skill directories>/
│   ├── SKILL.md
│   ├── agents/openai.yaml
│   └── references/
├── coordinator/
│   ├── Cargo.toml
│   ├── src/
│   └── tests/
└── evals/
```

Each skill directory contains a concise `SKILL.md`, agent metadata, and only
the one-level references that skill needs. Evaluation scenarios exercise the
skills with clean agents. A client can discover every published directory
directly without injecting family documentation into the prompt.

## Responsibilities and authority

The Coordinator is the only agent allowed to modify the Main Working
Directory. It owns the Work Plan, change order, application, recovery, and
final verification.

A Worker changes only its assigned Worker Copy. It records the failing and
passing test evidence and submits one immutable Proposed Change for its Work
Slice.

A Checking Agent reads one Proposed Change and records one independent Task
Check, Rust Quality Check, or Scientific Check. It does not modify code and
cannot see another Checking Agent's result before submitting its own.

The Coordination Tool rejects actions that do not match the caller's purpose
or the current recorded state. These boundaries prevent accidental workflow
mistakes; they are not a security boundary between processes using the same
local account.

## Project rules

Documented repository rules and decisions may add to or tailor the shared
guides. Existing code shows current practice but is not, by itself, a rule.
A direct conflict between a documented project rule and a shared rule produces
`review` rather than a silent choice.

## Design influences

The split between a small entry skill, focused skills, and shared references is
informed by the [Matt Pocock skills repository](https://github.com/mattpocock/skills).
The code rules adopt the risk-reduction intent of
[NASA's coding standards guidance](https://swehb.nasa.gov/spaces/7150/pages/16450283/SWE-061%2B-%2BCoding%2BStandards)
while tailoring it to readable scientific Rust.
