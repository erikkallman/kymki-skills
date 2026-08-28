# Keep the suite portable and self-contained

Version one uses this source layout:

```text
implementation-skills/
├── CONTEXT.md
├── docs/
│   ├── adr/
│   ├── architecture/
│   └── guides/
├── skills/
│   └── <seven skill directories>/
├── coordinator/
│   ├── Cargo.toml
│   ├── src/
│   └── tests/
└── evals/
```

Each skill directory contains a concise `SKILL.md` and agent metadata. Shared
Rust, scientific, and coordination rules have one authoritative copy under
`docs/guides/`, and skills load only the guides needed for their current work.
`evals/` holds realistic scenarios for forward-testing skills with clean
agents.

Keeping every source file below one directory makes the suite movable as a
unit. References between skill and guide directories require the suite
structure to remain intact when moved.
