---
name: research-ledger
description: Record small verifiable claims against a hypothesis in a SQLite ledger that several agents can write to at different times without overwriting each other. Use when research runs longer than one session, when a later agent must continue work it did not do, when findings need to be checkable rather than believed, or when two agents work the same question in parallel.
---

# Research ledger

Every claim here carries a way to prove it. The ledger runs the proofs that are
commands, and it does not take your word for those.

Skip it for one session with one answer and nothing to hand over. Then write the
answer. The ledger pays off when somebody comes back.

## Run it

The examples write `ledger` for this:

```
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION"
```

Give each agent and each session its own name. A new project
needs `ledger init` once. Answers are JSON. A refusal has `error` and a non-zero exit,
and writes nothing. Read the reason and fix the claim.

## Start with what is there

```bash
ledger overview
```

It shows the questions to check next, in order, then those that nobody has
judged, those that wait, and the settled ones. Read the settled ones too, so you
do not ask them again. `totals` counts everything. `--limit` shows more open
questions, and `--offset 50` the next page of settled ones.

`live` names proofs that run right now. `abandoned` names proofs whose agent
stopped. That work is free again.

Then read the question that you pick up, before you plan anything:

```bash
ledger show h_4d5e6f
```

It says what supports the question, what refutes it, and what is `unproven`,
`failed`, `broken`, `stale` or in dispute. `status` says why somebody settled it
or put it off.

- `counts` is what agents said. `evidence` is what stands: claims that nobody
  withdrew or replaced, each with a fresh passing run. The gap is the work left.
- The lists are cut at five. `--cap 20` shows more.

Before you start to test something, look for an answer that exists:

```bash
ledger search "highest reading"
```

## Save a finding

First add the question, once. Keep the ID that it returns.

```bash
ledger hypothesis --statement "every reading stays within the limit" \
  --falsifier "one reading above the limit"
```

**When a command can prove it**, save the claim and run the command in one call:

```bash
cat > claim.json <<'JSON'
{"hypothesis": "h_4d5e6f", "direction": "supports",
 "form": "prose", "body": "the highest reading is 9",
 "falsifier": "a reading above 9", "names": ["readings"],
 "proof_kind": "execution", "proof_body": {
  "command": ["python3", "-c",
   "import json, sys; print(max(json.load(open(sys.argv[1]))['values']))",
   "data/readings.json"],
  "expect": {"value": 9, "tolerance": 0}}}
JSON
ledger record --from claim.json --trusted-local --cwd .
```

Use `--trusted-local` only for a command that you wrote, and only when your caller
allows local execution. Otherwise see [approval](#approve-a-command-before-it-runs).
Without either flag, the claim is saved and nobody has tested it.

**When you judge it yourself**, give the verdict and why:

```bash
cat > claim.json <<'JSON'
{"hypothesis": "h_4d5e6f", "direction": "supports",
 "form": "prose", "body": "the maker allows readings up to 12",
 "falsifier": "a data sheet with another limit", "names": ["readings", "limit"],
 "proof_kind": "citation", "horizon_days": 90, "proof_body": {
  "source": "https://example.org/sheet.pdf", "quote": "max. 12", "read_on": "2026-12-27"},
 "verdict": "pass", "note": "table 2 on page 4 gives the limit"}
JSON
ledger record --from claim.json
```

The answer tells you what to do next:

- `similar` holds the three closest claims. The ledger searches at every save. If
  one of them is your finding, see [two claims that say one thing](#correct-a-claim).
- `unrun_proofs` and `unattested_proofs` hold the proofs that nobody has tested. A
  claim proves nothing until somebody does.

Lost the answer? Send the same save again. It writes nothing twice, but it does run a
command again. So first look with `show` if the proof has a run.

A JSON list saves several claims at once, or none if one is refused. Run their
commands after with `run`.

### What a claim needs

| Field | Rule |
| --- | --- |
| `body` | One assertion, small enough to stand or fall alone. Write it under the `plain` skill |
| `form` | `prose`, `quantity` (value, unit, tolerance) or `relation` (an equation with its symbols) |
| `restatement` | One readable sentence, for `quantity` and `relation` |
| `falsifier` | What would make it false. The tolerance does this for a `quantity` |
| `names` | What it is about, in the names that earlier claims use |
| `direction` | `supports`, `refutes` or `neutral` |

| `proof_kind` | `proof_body` | Who judges |
| --- | --- | --- |
| `execution` | `command`, `expect`, and `read` or `watch` if needed | The ledger. It refuses your verdict |
| `derivation` | `premises`, a list of claim IDs, and `steps` | You |
| `citation` | `source`, `quote`, `read_on`, with `horizon_days` beside it | You |
| `measurement` | `procedure`, `observed_at` | You |

Build one finding on another with a `derivation`, and name every claim it needs. It
loses its support when one of them does, and gets it back when that claim passes
again.

### When to save

Save each finding when you make it. There is no closing step. A session that runs
out of context never writes what it planned to write at the end.

- **A dead end is a finding**, and a later agent needs it most. Write it so it can
  break: "solver S with tolerance T does not reach 1e-8 on case C within 200
  iterations", not "I tried S and it was slow".
- **Ideas too vague to test** go into one claim, with a derivation that says what
  each one lacks. That stops the next session from having them all again.

## Let the ledger check the number

Never claim a number that you read with your eyes. Let a command print it, say
where it is, and state the limit in `expect`:

```json
{"command": ["./checks/spread.sh"],
 "read": {"after": "entries across three phrasings:"},
 "expect": {"at_most": 0}}
```

- `expect` takes `value` with `tolerance`, `at_least`, `at_most`,
  `stdout_contains` and `exit_code`.
- `read` takes `{"after": "total:"}` for the number after a label, or
  `{"json": "result.speedup"}` for a field. Without it, the ledger takes the last
  line that is only a number.
- Do not compare inside your script. Then the ledger only learns that something
  exited non-zero, and the number is lost.
- One line of code proves most findings.

A run goes `stale` when a file that the command names changes, scripts included. A
stored copy of a script does not do this. The ledger does not see what your command
compiles or imports. Name that in `watch`, beside `command`: `"watch": ["solver/src"]`.
Watch source, not a build folder. Above 500 files the ledger refuses.

A proof runs in the ledger's folder unless you pass `--cwd`. Pass it again when you
`run` the proof later.

## Approve a command before it runs

A stored command is text that somebody else may have written, and it runs with your
rights. Look at it first. This runs nothing:

```bash
ledger run p_9f8e7d
```

Check the command, its author, the folder and the files. If your caller allows it,
repeat the call with the code that came back:

```bash
ledger run p_9f8e7d --approve-local APPROVAL
```

`record --run` and `wake` work the same way. If the code no longer fits, something
changed, so look again. The code names a request. It does not give you permission.
Leave work without a person near to an isolated runner.

A run that could not start is an error, not a failure.

## Read before you act

```bash
ledger show c_1a2b3c
```

`show` reads any single thing: a claim `c_`, a proof `p_`, a question `h_`, a stored
file `sha256:`, a run by its number, or a file or source by its name. A run answers
`fresh`, `stale` or `aged`, and why.

`dependents` lists every claim that rests on a claim, a file or a source. Read it
before you withdraw a claim, replace a file or lose a source.

## Correct a claim

Give each correction a reason. Nothing is deleted, and the old claim stays readable.

A better claim replaces an older one:

```bash
ledger supersede --claim c_9f8e7d --replaces c_1a2b3c --reason "read from the full file"
```

A claim is wrong, and nothing takes its place:

```bash
ledger retract c_9f8e7d --because withdrawn --reason "that sheet is for another model"
```

`--because failing_run --run 12` points at the run that failed.

**A second way to prove a claim** goes on that claim. It makes the claim stronger:

```bash
ledger proof --claim c_1a2b3c --kind execution \
  --body '{"command": ["test", "-s", "data/readings.json"], "expect": {"exit_code": 0}}'
```

Then test it with `run`, or for the other kinds with
`attest p_9f8e7d --verdict pass --note "why"`.

**Two claims that say one thing** split their proofs. Add your proof to the older
claim. Then let the older claim replace yours with `supersede`.

## Order, settle and wait

Judge each open question twice before you test any of them, and say why:

```bash
ledger triage h_4d5e6f --cost cheap --consequence decisive \
  --reason "one file settles whether the limit holds"
```

`--cost` is what the evidence takes: `cheap`, `moderate`, `expensive`.
`--consequence` is what a refutation does: `decisive` ends a line of work,
`narrowing` shrinks it, `minor` adjusts it. Decisive comes first, then cheap. Judge
again when you learn more.

Waiting for something? Say for what, and how a computer can test it cheaply:

```bash
ledger status h_4d5e6f --set deferred --reason "waiting for the March data" \
  --wake-when "the March data is there" --wake-check "test -f data/march.csv"
```

The check is one program without a shell. If you wait for a person, test for the file
that will hold the answer. `ledger wake` shows the checks and runs none. To run one,
use `wake --run --approve-local APPROVAL`.

Settle a question with `--set supported` or `--set refuted`, once `evidence` says so.
Use `--set withdrawn` when the question no longer matters.

## Keep files that may disappear

Read a file where it is, and name it in the command. Store a copy only when the file
may change or disappear, such as the output of a long benchmark:

```bash
ledger artifact data/readings.json
```

Then write cheap proofs that read the data. Do not make the four-hour run the proof.

## Say when a claim is unclear

`show` on a question may hand you one claim under `readback_due`. Say if you could act
on it without asking anyone. This is the only signal about wording, so be honest:

```bash
ledger readback c_1a2b3c --unusable --note "which readings are these?"
```

Use `--usable` if you could. `complaints` lists what others could not act on. Reword
such a claim with `rephrase`, and the complaint closes.

## More

- [Rare commands](references/rare-commands.md): link a claim to a second question,
  reword it, declare a contradiction, and remove a secret from a stored file.
- [What each command returns](references/answers.md): for a script that reads the
  answers.
