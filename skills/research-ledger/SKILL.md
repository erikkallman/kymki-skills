---
name: research-ledger
description: Record small verifiable claims against a hypothesis in a SQLite ledger that several agents can write to at different times without overwriting each other. Use when research runs longer than one session, when a later agent must continue work it did not do, when findings need to be checkable rather than believed, or when two agents work the same question in parallel.
---

# Research ledger

Every claim here carries a way to prove it. The store runs the ones it can run
and refuses to take your word for those.

## Skip this when it does not pay

One session, one answer, nothing to hand over: write the answer. This costs a
search and a write per claim, and it earns that back only when someone returns.

## Enter by seeing what is there

If the project has no ledger yet, create one. Every other command refuses until
you do:

```bash
python3 -m ledger --db research.db init
```

Otherwise start by listing what it holds:

```bash
python3 -m ledger --db research.db list
```

Every hypothesis, its state, and how many claims bear on it each way. Start
here, because the dossier needs an id and this is where you learn one. It also
shows the settled ones, which nothing else does: a question already refuted is
the one you most want to not ask again.

`total` is the size of the store and not the size of the page. When it exceeds
the rows you were handed, `--offset 50` shows the next page.

Then read the dossier of whichever you are picking up:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" dossier <hypothesis>
```

It is capped, so it costs the same on a store of thirty claims and a store of
five thousand. Read it before you plan anything. It tells you what is supported,
what is refuted, what is broken, what has gone stale, what nobody has proved
yet, and where two agents disagree.

Then check what is waiting:

```bash
python3 -m ledger --db research.db wake
```

This shows each wake check, its author and its approval digest. Follow
[local execution review](#review-local-execution) before running a wake check.

## Save one finding

Three calls save one finding. Run them from your project folder.

First add the question. Do this once, and keep the ID it returns:

```bash
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  hypothesis --statement "every reading stays within the limit" \
  --falsifier "one reading above the limit"
```

Then search for the finding, and keep the token:

```bash
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  search "the highest reading is 9"
```

If a candidate already says it, add your proof to that claim. If not, save the
claim and run its proof in one call:

```bash
cat > saved/claim.json <<'EOF'
{"hypothesis": "h_4d5e6f", "direction": "supports", "token": "t_1a2b3c",
 "form": "prose", "body": "the highest reading is 9",
 "falsifier": "a reading above 9", "names": ["readings"],
 "proof_kind": "execution", "proof_body": {
  "command": ["python3", "-c",
   "import json, sys; print(max(json.load(open(sys.argv[1]))['values']))",
   "data/readings.json"],
  "expect": {"value": 9, "tolerance": 0}}}
EOF
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  observe --from saved/claim.json --trusted-local --cwd .
```

- Use `--trusted-local` only for a command you wrote, and only when your caller
  allows local execution. Otherwise follow
  [local execution review](#review-local-execution).
- A proof runs in the ledger's folder unless you pass `--cwd`. Pass it again
  when you `run` the proof later.
- Read each source file where it is, and name it as an argument, as above. The
  store hashes it, and the run goes stale when the file changes. Do not copy it.
- `expect` also takes `stdout_contains`, `at_least`, `at_most` and `exit_code`.
- One line of code proves most findings. Write a script only when you need one.
- To save several findings, put their searches in one shell command. Put their
  saves in the next.
- Ranking, status, readback and artifacts help with long work. One finding does
  not need them.

## Order the questions before you check any of them

A store full of open questions is not a plan. Judge each one twice, and say why
both times:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  triage h_4d5e6f --cost cheap --consequence decisive \
  --reason "one abstract settles whether the framework already exists"
```

`--cost` is what getting evidence takes: `cheap`, `moderate`, `expensive`.
`--consequence` is what refuting it settles: `decisive` kills a line,
`narrowing` shrinks it, `minor` adjusts it.

Then read the order:

```bash
python3 -m ledger --db research.db queue
```

Decisive first, and cheapest first within that. A question that can kill a line
is answered before the line is built on, and an expensive decisive check still
outranks a cheap minor one, because refining a line before knowing it is alive
is the more expensive mistake.

Questions nobody has judged come back in their own list rather than ranked last.
An ordering cannot place a question nobody has judged, and burying it at the
bottom pretends otherwise.

Both judgements are guesses. Re-triage when you learn better; the store keeps
every judgement, so a later agent can see that somebody changed their mind and
why. It refuses a rank with no reason, and refuses to order a question that is
already settled.

## Write each claim when you make it

There is no closing step, and you must not invent one. The sessions that learn
the most are the sessions that run out of context, so a claim you plan to write
at the end is a claim that may never exist.

Search first, then record. Use a fresh search token from the same agent and
session for each claim write. If you lose the response to `record`, resend the
same request with its original token. The store returns the existing claim ID.

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  search "residual below 1e-8"
```

Read the candidates it returns. If one of them is your claim, add your proof to
it instead of writing a new one:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  proof --claim c_1a2b3c --kind execution \
  --body '{"command": ["pytest", "-q", "test_solver.py"], "expect": {"exit_code": 0}}'
```

A claim needs nine things, and nine things on one shell line is one typo from a
refusal that discards all nine. Write them to a file instead:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  record --from claim.json
```

Same field names as the flags, with `names` and `proof_body` as their natural
JSON. A key it does not recognise is refused rather than dropped, so a typo in
a field name cannot quietly cost you the field.

Two proofs of one claim by different routes are corroboration, and the store
counts them. Two claims saying one thing are a mess nothing can count.

## Two ways to pay less for writing

A claim used to cost two processes when you proved it, `record` then `run`, and
python starting up is most of that cost. Both of these cut it.

**One commit path for a proved claim.** Inspect an `observe` request with the
same fields as `record`:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  observe --from claim.json
```

After [local execution review](#review-local-execution), add
`--approve-local APPROVAL` to record the claim and run its proof. The store
checks the claim before it launches the command. If you lose the response to
`observe`, inspect the proof's runs before deciding whether to call it again.

**One commit for a batch.** Hand `record --from` a JSON list with a separate
search token for each claim. If a write in the batch fails, the transaction
rolls back both the claims and their token use.

This does not license batching at the end of a session. A claim you plan to
write later is a claim that may never exist, and that rule has not moved. Batch
the claims you make together, in the moment you make them.

## Read a record before you act on it

```bash
python3 -m ledger --db research.db show c_1a2b3c
```

One command for every kind, and the id says which: `c_` a claim, `p_` a proof,
`h_` a hypothesis, `sha256:` an artifact, and a bare number a run. Anything else
is a file or a source that a proof names:

```bash
python3 -m ledger --db research.db show data/readings.json
```

For a claim, an artifact, a file or a source, `dependents` lists every claim that
rests on it, and says which are still supported. Read it before you retract a
claim or replace a file, and when somebody withdraws a source.

Use [local execution review](#review-local-execution) before running a stored
proof.

Ask a run whether it still holds, and it answers fresh, stale or aged, with the
reason. Ask an artifact whether it still matches the hash that names it.

## See what somebody left behind

```bash
python3 -m ledger --db research.db leases
```

A live lease says who is working. An expired lease nobody released is the record
of an agent that stopped mid-run, and the work it held is free again.

## Connect and correct

A claim bears on one hypothesis when you record it. Attach it to another when
you find that it does. The same fact often supports one and refutes another:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  bears --claim c_1a2b3c --hypothesis h_4d5e6f --direction refutes
```

The rest, each with a reason, because a correction nobody explained is worse
than the error:

```bash
... rephrase --claim c_1a2b3c --body "clearer wording" --reason "unreadable"
... contradict --claim c_1a2b3c --with c_9f8e7d --reason "both cannot hold"
... supersede --claim c_9f8e7d --replaces c_1a2b3c --reason "tighter bound"
... merge --retract 4 --reason "different solvers after all"
```

`rephrase` does not make a second claim, and the earlier wording stays readable.
`supersede` leaves the old claim readable too, and drops it from the current
view.

## What a claim needs

| field | rule |
| --- | --- |
| body | one assertion, small enough to stand or fall alone |
| falsifier | what would make it false; without one it is a note |
| names | the canonical names it is about, or no later query finds it |
| proof | at least one, of a known kind |
| relevance | which hypothesis it bears on, and whether it supports or refutes |

Forms: `prose` for a sentence, `quantity` for a value with a unit and a
tolerance, `relation` for an equation with its symbols. A quantity's tolerance
is its falsifier. Anything that is not prose needs a restatement a reader can
follow.

## Proof kinds

| kind | what it holds | who judges |
| --- | --- | --- |
| `execution` | a command, where its number is, and what must be true of it | the store runs it |
| `derivation` | premises as a list of claim ids, and the steps | you attest |
| `citation` | source, quote, date read, and a horizon in days | you attest |
| `measurement` | a procedure and when it was observed | you attest |

Build one finding on another with a `derivation`, and name every claim it needs.
The conclusion then loses its support when one of them does, and gets it back
when that claim passes again.

## Review local execution

The store decides execution verdicts. Start with a preview:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" run p_9f8e7d
```

Review the command, author, working directory, inputs, and tool commands.
For explicitly authorized local execution, repeat the request with
`--approve-local APPROVAL` using the returned digest. For a wake check, use
`wake --run --approve-local APPROVAL` with that check's digest. Review the
request again if a changed digest causes a refusal.

Both approval flags and the `--trusted-local` compatibility flag run commands
with local user permissions. A digest identifies a request. Get authorization
from the caller or execution policy before using it. Leave unattended
execution to an isolated runner.

The store records the exit code, the output, the input hashes, and a fingerprint
of the machine. A run that could not start is an error, not a failure.

It also hashes every file your command names, the first word included, and the
run goes stale when one of them changes. So edit a script and the proofs over it
stop counting, rather than passing over code nobody has read. Registering the
script as an artifact does not do this: the artifact is a copy the store keeps,
and the command runs the original.

It pins what you name, not what your command compiles or imports. If your command
builds source it never mentions, name that source:

```json
{"command": ["cargo", "run", "--manifest-path", "solver/Cargo.toml", "--", "losses"],
 "watch": ["solver/src"],
 "read": {"after": "final loss:"},
 "expect": {"at_most": 1e-8}}
```

Watched paths start where the command runs, so `--cwd` moves both. A watched file
is hashed. A watched directory is hashed whole, so a new file or a
rename inside it counts. Point it at source, not at a build tree: above 500 files
the store refuses it.

What does **not** make a run stale: the interpreter you read the store with, the
architecture of that interpreter, and a commit that touched nothing your command
reads. Those went into the digest once and marked 176 of one real store's 210
runs stale, which taught nobody anything. They stay in the record, because they
are what you need when a run passed in August and fails in March.

## Say what must be true, not that a script passed

An `expect` block takes `exit_code`, `stdout_contains`, `value` with
`tolerance`, `at_least`, and `at_most`. Nothing else: a key the store does not
read is a check nobody performs.

When your command prints the number, say where it is with `read`:

```json
{"command": ["./checks/no_reported_state_spread.sh"],
 "read": {"after": "entries across three phrasings:"},
 "expect": {"at_most": 0}}
```

`{"json": "speedup"}` reads a named field from JSON output, and a dotted name
reaches a nested one. `{"after": "total:"}` reads the number following a label,
on that label's own line. With no `read` the store scans backward for a line
that is a number on its own, which is how proofs written before this work.

Do not put the comparison inside your script. A script that works out a number
and exits non-zero when it is too high leaves the store holding one fact: that
something exited non-zero. The number is gone and so is the bar. Print the
number, name where it is, and state the bar. Then the run records `0.0 is at
most 0`, and a reader six months later knows what was tested.

## Expensive work makes an Artifact, not a Proof

A four-hour benchmark is how data came to exist. Record the data, then write
cheap extraction proofs over it:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  artifact results/run7.csv
```

Never claim a number you read with your eyes. Write the extraction as a command
and let the store compare it against your stated value and tolerance. That
friction is why the number still means something in six months.

## A candidate with no falsifier is not a claim, and is still worth keeping

An exploratory session mostly produces things too vague to falsify. The store
will not take them, and it is right not to.

Do not let them evaporate. Write the dropped candidates as one claim, with a
derivation proof saying what each was missing. "These five framings have no
falsifier I could write, for these reasons" is a finding, and it stops the next
session regenerating all five.

## Record what did not work

A dead end is a claim, and it is the one a later agent needs most. State it so
it can break: "solver S with tolerance T does not reach 1e-8 on case C within
200 iterations", not "I tried S and it was slow".

## Defer with a wake condition

The store refuses a deferral that has none. Say what has to become true and how
to test it cheaply:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  status h_4d5e6f --set deferred --reason "waiting on the March data" \
  --wake-when "the March dataset is published" \
  --wake-check "test -f data/march.csv"
```

## Leave one readback

The dossier hands you one ageing claim. Say whether you could act on it without
asking anyone. Pass `--usable` if you could. If you could not, say what was
missing:

```bash
python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" \
  readback c_1a2b3c --unusable --note "which case is C?"
```

This is the only signal the store has about wording, so it only works if you are
honest when a claim defeats you.

## Composition

Load `plain` and write the body and the restatement under it. The store checks
structure and never wording, on purpose: a word list guesses at confusion before
any reader is confused.

## What each command returns

One key holds one kind of thing, across every command. A key naming a thing
holds that thing's id, always a string. A row sits under a key naming the row.
A bare lifecycle word is a `state`. Nothing comes back bare, so you never have
to know which command you ran in order to read the answer.

| command | returns |
| --- | --- |
| `init` | `ledger`, `schema` |
| `hypothesis` | `hypothesis` id, `status` row |
| `status` | `status` row, whether you read it or set it |
| `triage` | `triage` seq, `hypothesis` id, `cost`, `consequence` |
| `queue` | `next` list, `unjudged` list, `ranked_total`, `unjudged_total` |
| `search` | `token`, `candidates` list |
| `record` | `claim` id and `proofs` list, or `claims` list when you hand it a list |
| `observe` | `execution` preview and `approval`, or `claim` id, `proof` id, `run` row after approval |
| `proof` | `proof` id |
| `run` | `execution` preview and `approval`, or `run` row after approval |
| `attest` | `run` row |
| `grade` | `claim` id, `grade`, `names`, `body`, `stated`, `unrun_proofs` |
| `dossier` | `hypothesis` id, `subject` row, `declared_state`, `computed_state`, `counts`, `evidence`, and the lists |
| `show` | `kind`, the id under its own key, `subject` row, `state`, and what hangs off it; `dependents` for a claim, an artifact or a source |
| `leases` | `live` list, `abandoned` list |
| `bears` | `claim` id, `hypothesis` id, `direction` |
| `rephrase` | `claim` id, `phrasing` seq |
| `contradict` | `contradiction` seq |
| `supersede` | `supersession` seq |
| `list` | `hypotheses` list, `total`, `offset` |
| `wake` | `wake` list, `ran_checks` |
| `readback` | `readback` seq |
| `retract` | `retraction` seq |
| `artifact` | `artifact` digest, `state` |
| `purge` | `artifact` digest, `state` |
| `merge` | `merge` seq |

A refusal is the one other shape: `error` and `refused`, with a non-zero exit.

The rule is held by `tests/test_shapes.py`, which walks the commands, collects
every key and the kind under it, and fails on any key carrying two kinds. It
was written after three parsers were written wrong in one session, because
`hypothesis` was an id in most places and a row in the dossier, and `status`
was a row in one place and a bare word in two others.

## Asserted is not proved

The dossier reports two different counts and they are not interchangeable.

`counts` is what agents asserted: how many claims bear on this hypothesis each
way, whatever became of them.

`evidence` is what stands up: claims nobody retracted, each holding at least one
fresh passing run. `computed_state` reads this one. A retracted claim, an unrun
claim, and a claim whose only run failed all assert support and none of them are
support.

When the two disagree, the gap is the work left to do.

## What the store will refuse

A missing falsifier, no proof, no canonical name, an unknown form or proof kind,
a write with no fresh search, a deferral with no wake condition, an attested
verdict on an executable proof, a retraction that points at nothing, a triage
with no reason, and a triage of a question already settled.

Refusals print JSON and exit non-zero. Read the reason and fix the claim.
Nothing here is a formality.
