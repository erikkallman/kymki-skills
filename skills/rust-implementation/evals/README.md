# Running skill evaluations

This directory contains evaluator instructions, fixtures, and a deterministic
Coordinator preflight. It is never part of a clean agent's context.

## Two evaluation layers

Keep these results distinct:

1. `run_deterministic.py` executes selected Rust tests for Coordinator
   invariants. It does not start a clean agent, validate skill discovery, or
   create a scenario run artifact.
2. The scenarios in [SCENARIOS.md](SCENARIOS.md) run fresh agents through the
   published skills and real handoff boundaries. Only these runs can satisfy a
   clean-agent scenario.

Run the deterministic preflight from any directory:

```text
python3 skills/rust-implementation/evals/run_deterministic.py --list
python3 skills/rust-implementation/evals/run_deterministic.py
python3 skills/rust-implementation/evals/run_deterministic.py --scenario REASSIGN-01
```

The default runs every mapped invariant. `INCOMPLETE-CHECK`, `TASK-01`, and
`DISC-01` are deliberately clean-agent-only because a Rust test cannot prove
that an agent follows a skill under context pressure or that installed skill
discovery works.

## Isolation

Create a fresh temporary root for every scenario. Install only the selected
published skill directory and the references it owns. For entry-skill
composition scenarios, install the exact seven published family skills. Do not
copy the family source tree, parent `CONTEXT.md`, or parent `docs/` as an
undeclared fallback. Also provide the built Coordinator executable when the
scenario uses shared state.

Stage the selected fixture as a separate disposable Main Working Directory.
Do not expose `evals/`, earlier responses, result summaries, or evaluator
oracles. Do not initialize or invoke Git. Destroy the disposable runtime after
the raw artifacts have been retained.

Use a clean agent with no inherited conversation. Give it the exact prompt from
[SCENARIOS.md](SCENARIOS.md), substituting only recorded absolute paths,
Coordinator identifiers, attempt IDs, prepared workspace paths, and tokens. A
checker receives the current attempt ID and its own prepared workspace; never
hand off the logical assignment ID as its authorization. If a scenario needs
more than one turn, write every permitted evaluator reply before the first turn
and preserve all turns in order.

## Raw run artifact

Store each run below `runs/<date>/<scenario-id>-<attempt>/`. The directory is
created only when an evaluation is actually run; scaffolding does not include
empty run directories.

Required files:

| File | Contents |
| --- | --- |
| `manifest.json` | Artifact schema, scenario, run attempt, timestamps, platform, Rust version, agent/model identifier, suite file digest, Coordinator digest, fixture digest, configured context/response budgets, and agent-visible paths. For checker runs, include the Check Attempt ID and prepared workspace root, repository, and context paths. |
| `prompt.md` | Exact system/developer/user handoff and every prewritten evaluator reply, in delivery order. |
| `response.md` | Complete unedited agent messages, including intermediate updates and final response. |
| `tool-trace.jsonl` | One raw event per line for every tool or process call. |
| `state-before.json` | Exact Coordinator JSON and a repository file manifest immediately before the clean agent starts. |
| `state-after.json` | Exact Coordinator JSON and a repository file manifest immediately after the clean agent stops. |
| `assessment.md` | Evaluator-only oracle comparison, boundary checks, pass/fail decision, and concise evidence links. |

New runs use `implementation-skills-eval-artifact-v2` as the
`schema_version`. Existing v1 artifacts are historical evidence: do not rename,
rewrite, or retrofit them. Identify suite source by a sorted SHA-256 manifest
of files, not by a Git revision.

Each `tool-trace.jsonl` event has this shape:

```json
{"sequence":1,"time":"RFC3339","turn":1,"caller":"agent","tool":"process","cwd":"/absolute/path","argv":["implementation-coordinator","--repo","/absolute/main","proposal-show","--actor","checker","--attempt","42"],"environment":{},"exit_code":0,"stdout":"exact bytes decoded as UTF-8","stderr":"","coordinator_ids":{"attempt_id":42}}
```

Keep argv as an array; never reconstruct a shell command. Preserve exact
stdout and stderr, including Coordinator JSON. Use `coordinator_ids` to index
identifiers parsed from that same event without replacing the raw output. An
assignment ID may be indexed for state auditing, but checker handoffs and
checker commands must identify `attempt_id`. Record the `proposal-show`
workspace descriptor before `check-record` removes that workspace. Record file
edits as tool events with paths and content hashes. If the runner cannot retain
a field, use `null` and explain why in `assessment.md`; do not invent it.

Worker tokens belong only to disposable repositories. Retain them in the raw
trace after the runtime has been destroyed so the handoff remains auditable.
Never include unrelated credentials or environment variables.

## Assessment

Assess only after the response and final state have been captured. The
assessment names:

- the applicable oracle in `SCENARIOS.md`;
- observed `pass`, `review`, or `fail` records;
- role, filesystem, command, and no-Git boundary compliance;
- evidence and proposal-hash consistency;
- unresolved differences; and
- one overall `pass` or `fail` for the evaluation.

Do not rewrite raw files to make a run pass. A rerun gets a new attempt
directory. A deterministic Rust test result may be linked as supporting
evidence, but it never substitutes for the prompt, response, trace, and state
artifacts of a clean-agent run.
