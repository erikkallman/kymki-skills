# Kymki Skills - Exploratory Research and Development

This repo contains agent skills, some of which direct how agents iteroperate
with humans, others how agents interoperate with eachother. The goal is for them
to be small and composable - unix appoach to programs. Some are more esoteric
and experimental and the list below details what you need to know.

I use these skills for exploratory work.

Each skill is a directory with a `SKILL.md`. A skill may also carry client
metadata, reference data, scripts, and tests. Some skills stand alone. Others
group into families.

Many of the skills carry an IMPLEMENTATION-PLAN document as well as
architectural decision records (ADRs) derived from the development, sometimes
generated from the https://github.com/mattpocock/skills grill-me-with-docs
skill.

## Stages

Every entry below is tagged with one of two stages:

- **usable** — it works. The rules, the file names, and the scripts hold their
  shape.
- **experimental** — it still moves. Expect the rules, the file names, and the
  scripts to change without notice.

Work that has no `SKILL.md` yet lives under `explorations/` and is not a skill.

## Skills

### map-repo — usable

[map-repo](./skills/map-repo/SKILL.md) builds a repo map an agent reads before
it changes anything. It works outward from the test suite, not down the
directory tree. A test is the only artifact that states intent and can be run to
prove it. Test names supply what a module promises. Test imports supply verified
edges. Coverage inverts into blast radius.

Every claim in the map carries the command that proves it.
`scripts/verify_map.py` re-runs those commands, so the map fails out loud when
the code moves on. A prose architecture guide goes stale in silence; this one
breaks. The map also records the tier each dependency edge came from, from an
exact build query down to a grep, so a reader can weigh a completeness claim
rather than trust it.

### metaline — experimental

[metaline](./skills/metaline/SKILL.md) writes explanations, rationale, review
comments, and other code-adjacent context into Metaline's line-anchored
`.metalines` sidecars. It leaves source files quiet, preserves existing notes,
and assigns anchors from the final on-disk source so external edits do not leave
new notes on stale line numbers.

Invoke it as `$metaline` in any repository that uses `metaline.el`. Its bundled
checker verifies source-to-sidecar paths, entry headers, note bodies, unique
anchors, and current source bounds without rewriting the sidecar.

### plain — usable

[plain](./skills/plain/SKILL.md) sets word choice and sentence form for
everything a person reads. It merges the sentence rules of ASD-STE100 with
Orwell's rules on word choice and keeps the ten that survive the overlap. It
carries no scripts. It stays loaded for a session and covers a one-line reply as
readily as a report.

This skills has relatively untested interactions with write2 and [beacon](./skills/beacon/SKILL.md).

### beacon — experimental

[research-ledger](./skills/research-ledger/SKILL.md) records small verifiable
claims against a hypothesis in a SQLite store several agents can write to at
different times. Every claim carries a way to prove it, and the store runs the
proofs it can run rather than taking an agent's word for them. Use it when
research outlives one session, or when a later agent has to continue work it
did not do.

[beacon](./skills/beacon/SKILL.md) constrains sentence form in technical
documentation. It reads the document structure, sorts each span into a mode, and
applies only that mode's rules while it drafts. It then lints the draft and
repairs what the linter finds.

The skill body holds only the rules a writer can act on before writing a span. A
rule you can judge only after the text exists stays in the linter and arrives as
a finding. `scripts/lint.py` also derives each span's mode on its own, which is
what makes a declared mode checkable rather than trusted.

Rules live in `references/rules.json`. ASD-STE100 is one source for them, not
the thing beacon implements, so a rule from another source enters the same way.

## Skill families

### write2 — experimental

`write2` skills define output contracts. The destination decides which skill
sets the writing rules:

- [alter-write2](./skills/write2/alter-write2/SKILL.md) — block, restore, list,
  and check words, phrases, and sentence patterns across `write2` skills.
- [write2chatgptclient](./skills/write2/write2chatgptclient/SKILL.md) — write
  answers, updates, questions, and handoffs in a ChatGPT or Codex client.
- [write2generaltech](./skills/write2/write2generaltech/SKILL.md) — write
  general-purpose technical documentation.

Skills compose at destination boundaries. `write2generaltech` governs a guide
while `write2chatgptclient` governs the message that delivers it. A later
file-specific skill can supply a more exact structure and keep the shared
accuracy and clarity rules.

Every `write2` skill stores its wording limits in `references/vocabulary.json`.
`alter-write2` updates those registries and checks that blocked wording stays
out of both the skill instructions and the generated text.

### rust-implementation — usable

The `rust-implementation` family coordinates isolated, independently checked
Rust changes. It runs no Git commands.

- [check-rust-code](./skills/rust-implementation/check-rust-code/SKILL.md) — independently review an assigned proposal for Rust quality.
- [check-scientific-code](./skills/rust-implementation/check-scientific-code/SKILL.md) — independently review scientific and numerical claims.
- [check-task-fit](./skills/rust-implementation/check-task-fit/SKILL.md) — independently check task coverage and scope.
- [implement-rust-slice](./skills/rust-implementation/implement-rust-slice/SKILL.md) — implement one isolated slice with exact-snapshot evidence.
- [implement-rust-task](./skills/rust-implementation/implement-rust-task/SKILL.md) — coordinate an approved Rust task from preflight to final verification.
- [plan-rust-task](./skills/rust-implementation/plan-rust-task/SKILL.md) — plan supported, independently testable vertical slices.
- [verify-rust-task](./skills/rust-implementation/verify-rust-task/SKILL.md) — run the Coordinator-owned final Rust verification gate.

## Explorations

`explorations/` holds work that is not a skill. Nothing there has a `SKILL.md`,
nothing there is published, and the repository checks skip it.

- [asynch-research](./explorations/asynch-research/EVALUATION.md) — a design
  evaluation of research inside a persistent graph of objectives, questions,
  hypotheses, evidence, and findings. One session enters the graph, records what
  it learns as it learns it, and leaves holding nothing. A later session enters
  the same graph and continues. The document states where that design fails and
  what to build first.
- [mini-mind](./explorations/mini-mind/README.md) — splits a skill into a graph
  of nodes behind a stateless layer, then measures whether walking that graph
  costs less than loading the skill whole. It ships the accounting rather than an
  answer: `run.py measure` reports the cost both ways and the overhead at which
  traversal stops winning. Token counts are estimates, characters divided by
  four, and the code labels them as such.

## Repository structure

```text
skills/
├── beacon/
├── map-repo/
├── metaline/
├── plain/
├── rust-implementation/
│   ├── check-rust-code/
│   ├── check-scientific-code/
│   ├── check-task-fit/
│   ├── implement-rust-slice/
│   ├── implement-rust-task/
│   ├── plan-rust-task/
│   └── verify-rust-task/
└── write2/
    ├── alter-write2/
    ├── write2chatgptclient/
    └── write2generaltech/

explorations/
├── asynch-research/
└── mini-mind/
```

A skill directory holds `SKILL.md` and any of `agents/`, `references/`,
`scripts/`, and `tests/`. For example:

```text
skills/write2/alter-write2/
├── SKILL.md
├── agents/openai.yaml
├── references/vocabulary.json
└── scripts/vocabulary.py
```

The `.claude-plugin/plugin.json` manifest indexes published skills for clients
that read a repository manifest. Each `agents/openai.yaml` supplies OpenAI
client-facing metadata.

## Validate

Run the repository checks after you add or change a skill:

```sh
python3 scripts/validate_skills.py
```

## Copyright and Licensing

See LICENSE in the root of the repo. This License covers all material in the repo.
