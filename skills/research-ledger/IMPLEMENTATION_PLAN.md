# Research Ledger roadmap and implementation record

A store where several Agents record small verifiable Claims against a
Hypothesis, work at different times, and never overwrite each other.

The vocabulary is in [CONTEXT.md](./CONTEXT.md) and decisions are in
[docs/adr](./docs/adr). The roadmap below governs new work. The numbered
stages preserve the implementation record.

`EVALUATION.md` argued for a six-type graph. The design review reduced it to
seven record types and moved questions into Hypotheses. The memo records the
earlier design.

## Forward plan

The [boundary decision](docs/adr/0018-keep-research-coordination-outside-the-ledger.md)
keeps the ledger independently usable and places research control in a
proposed sibling component. Preserve the Claim–Proof–Run split, append-only
history, same-machine concurrency and crash recovery.

### What the ledger is for

The user set this goal on 2026-12-25. The ledger does not have to be faster
than notes. It has to make findings more accurate, transparent, traceable and
reusable, with a structure that agents can use easily.

Quality now decides what we build next. Time and tokens are reported as a cost.
This replaces the cost gate below for new work. Earlier results keep the gate
they were judged by. The [plan of 2026-12-25](HARD_TASKS_PLAN-2026-12-25.md)
tests this goal on harder tasks.

### What Cold, Notes and Ledger compare

Cold, Notes and Ledger are three ways to resume the same research task.
Each starts a fresh session with the same model, task, current sources and
time limit. The benchmark uses the same interruption point and grades the
same final answer format. What changes is the handoff.

| Arm | What the next session receives | What the agent does |
| --- | --- | --- |
| Cold | The task and current sources. | Rebuilds the findings it needs from the sources. |
| Notes | The task, current sources, a Markdown handoff and any files it references. | Reads the findings, source links and dead ends. Checks which findings still apply. |
| Ledger | The task, current sources, a SQLite ledger and its artifacts. | Looks up Claims, follows their Proofs and Runs, and checks whether the evidence is still current. |

For example, say the builder ruled out a solver on a reference case.
Before the next session, the tolerance changes for a new case. Cold
rechecks the reference case. Notes can carry the failing case and its
source. Ledger can carry the Claim, the check that tested it and the
result. Each agent still has to apply the new tolerance.

Compare Notes with Cold to measure the value of a written handoff. Compare
Ledger with Notes to see whether structured evidence earns the extra work
of recording and looking it up. Count the cost of making and using each
handoff across all three sessions. Phase 3 adds a fourth arm, Harness, to
measure what a coordinator adds to Ledger.

All nine live pilot trials scored 100 on small tasks. Cold took 47–57
seconds, Notes took 66–72, and Ledger took 143–174. The pilot confirmed
that the benchmark could interrupt and resume the trials. On a larger
practice task, all three methods scored 100 with complete token counts.
Cold finished fastest. The [12-task comparison](BASELINE.md#results-2026-12-15)
confirmed the same pattern on all three task families.
[Pilot results](PILOT_RESULT.md) · [Evaluation protocol](EVALUATION_PLAN.md#what-to-compare)

### Phase 0 — Establish the baseline

**Status** — The scored baseline is complete. All three methods scored
100 on every task. Ledger took 2.13 times as long as Notes and used
3.47 times as many tokens by median paired ratio.

The [metered solver pilot](PILOT_RESULT.md#metered-solver-pilot-2026-12-05)
captured the response that requested the interruption. It also exposed a
build timeout with incomplete usage. Two [setup checks](PILOT_RESULT.md#checking-the-session-time-limit)
finished under a four-minute limit. The [larger practice run](PILOT_RESULT.md#larger-solver-practice-run-2026-12-14)
confirmed that all nine sessions fit that limit on one solver task.

The [frozen protocol and results](BASELINE.md) cover all 108 scored
sessions. Use fresh tasks for any comparison after tuning.
The [August 2026 result](RESULT.md) records the first cost comparison.

**Exit gate** — All three arms replay from the same manifest, interruption
and source drift are observable, and blind grading works. Publish the
baseline and use it to pick the first measured friction point. Correctness
and execution-policy defects can proceed independently of the cost result.

### Phase 1 — Close the remaining trust gaps

**Status** — The trust fixes are in place. The scored run found no
critical failures. It compared handoff methods on the current code.
It cannot isolate the effect of each fix or verify crash recovery.

Make sure a fresh session can tell which evidence still holds, recover
after a crash and review a Proof before it runs. The ledger rejects unknown
expectations and non-finite numeric results. It supports explicit JSON and
labelled numeric reads. New Claim IDs include Canonical Names. The ledger
derives computed state from qualifying evidence.
Existing numeric Proofs keep their legacy read semantics. Existing Claim IDs
keep resolving.

- Dossier evidence lists and grades now use fresh passing Runs. A failure
  ends the earlier passes for that Proof. A later fresh pass can qualify
  again. Independent Proofs retain their grades. Aged Measurements and
  inactive Claims remain visible as history. Consumers that used
  `supporting` or `refuting` to read assertions should use
  `asserted.supports` or `asserted.refutes`. The `counts` fields keep their
  original meaning.
- New supported and refuted declarations require a reason and a matching
  computed state. Withdrawal requires a reason. The Dossier flags prior
  declarations that lose their evidence and preserves their history.
- Schema 4 keeps assertion and observation provenance separate from Claim
  IDs and content digests. `show` exposes the appended records. Upgrading
  keeps existing IDs and copies the original recorded provenance into
  records marked `legacy`. The migration leaves unknown Proof, Hypothesis
  and source path links empty. Audit scope and identity conflicts against
  real stores before any future change to keys. New retractions require a
  failing Run of the Claim, a declared contradiction, or explicit withdrawal.
- The ledger now hashes staged copies and publishes them with an atomic
  rename. Ingest checks for a purge inside the write transaction. The ledger
  also checks copied objects and locators before running a Proof and when
  checking a Run's freshness. Process-kill tests cover retry after an ingest
  or purge stops between the file change and the database commit. A crash
  can leave abandoned staging files or unpublished objects on disk. Clean
  these up only with every writer stopped. Keep copied objects with a live
  artifact row, and retry `purge` to remove files behind a tombstone. Treat
  this procedure as logical cleanup of the ledger's copy.
- The CLI and direct store writes now validate writer and session identities.
  Store methods whose records have no session field validate the writer.
  Argument errors, invalid claim files and failures opening a database
  return structured refusals.
- The CLI previews `run`, `observe` and wake checks by default. Local approval
  matches the reviewed command, working directory, inputs and file hashes.
  `--trusted-local` keeps existing local scripts usable with explicit opt-in.
  Inspection launches no version commands. Older Runs with recorded tools
  need a rerun to pin their tool files. The local runner bounds wall time
  and combined output and cleans up its process group. `show RUN` exposes
  the working directory, wall time, exit signal, output byte counts and
  stdout and stderr artifact IDs. On Linux, `run` and `observe` accept
  `--isolated` for preview and `--approve-isolated APPROVAL` to execute
  through Bubblewrap. The isolated runner starts with a minimal environment,
  a private network namespace, and read-only mounts for system tools and
  declared Artifact bytes. It exposes each stored input at
  `/inputs/sha256:HEX` and uses bounded temporary storage at `/work` and
  `/tmp`. Wake checks still require local approval. On 2026-11-26, the
  integrated runner at `d4c2851` passed all four isolation tests on Streamyboi
  (Linux x86_64, Bubblewrap 0.11.1). Rerun these tests on the target host
  before unattended use:
  `LEDGER_TEST_ISOLATION=1 python3 -m unittest discover -s tests -p test_isolation.py`
  from the skill directory.

**Acceptance cases**

- Start with a passing Run, then record a failure of the same Proof. The
  Dossier shows the regression and excludes the earlier pass as current
  evidence for that Proof. A qualifying Run of an independent Proof can
  still support the Claim. A later successful rerun can restore the failed
  Proof's eligibility if its inputs still qualify.
- Test an unrun Proof, a stale Run, a retraction and a supersession through
  the CLI. Keep them inspectable. Check that the evidence lists, grade and
  counts agree on what qualifies. Keep historical declarations readable when
  their evidence later stops qualifying.
- Upgrade a sanitized store from the previous schema. Resolve old IDs and
  inspect their Proofs, Runs and artifacts through the public CLI. Two
  distinct observations of the same bytes keep both provenance records.
- Interrupt artifact ingest and purge at their database and file boundaries.
  On reopen, incomplete writes and unavailable bytes cannot qualify as
  evidence. Confirm that retry can finish an interrupted ingest or purge.
- Change an approved command, working directory or input. Require a new
  approval. Verify that inspection launches no process, including tool
  fingerprint checks. Exercise timeout, output limits and process cleanup
  with approved local fixtures.
- Submit malformed commands and mutations with missing writer or session
  identities. Check for a structured refusal and confirm that no rows were
  written.

**Exit gate** — Run the acceptance cases through supported entry points.
Publish the migration and compatibility notes. Rerun the affected paired
scenarios and publish the effect on answer quality and costs.

### Phase 2 — Remove measured workflow costs

**Status** — Retry-safe Claim writes and faster search are in place.
Ledger failed both cost comparisons. Keep Phase 3 on hold.
Ledger averaged 79 seconds more than Notes during setup and 38 seconds
more during resume. Retest any improvement on fresh tasks.
The [trace of 2026-12-24](TRACE-2026-12-24.md#results-2026-12-24) shows
where the time goes. Saving a finding costs the most. Cut the calls it takes
first. That alone will not pass the cost gate.
The [experiment of 2026-12-24](SAVE_PLAN-2026-12-24.md#results-with-claude-2026-12-24)
ran with Claude. A short worked example cut Ledger's time to 0.83 of what it was.
It is now in the skill. Ledger still takes 1.59 times as long as Notes.
Cost no longer decides, by the [goal of 2026-12-25](#what-the-ledger-is-for).
The [harder tasks](HARD_TASKS_PLAN-2026-12-25.md) decide whether Phase 3 starts.
The `save` command is not planned.

`show`, `bears`, `rephrase`, `contradict`, `supersede`, lease
inspection and accurate paginated `list` already ship. The Dossier already
has a runtime scaling regression test and avoids pairwise contradiction
search. It still visits relevant Claims, and search scans the store.

- Schema 5 consumes each search token in the same transaction as its Claim
  write. A token belongs to the Agent and session that searched. The same
  request can recover the Claim ID after the token expires. A different
  write needs its own token. On upgrade, the ledger marks previously used
  tokens as spent and preserves their Claim assertions. Use a fresh search
  for subsequent writes. Claims, Proofs and Runs keep their existing IDs.
  The receipt covers Claim writes. An approved `observe` call can still
  launch a new Run when repeated.
- The [pilot workflow logs](PILOT_RESULT.md#ledger-workflow) show frequent
  ledger calls and help lookups. The [metered solver pilot](PILOT_RESULT.md#metered-solver-pilot-2026-12-05)
  found that completed shell commands took a small share of Ledger's time.
  Time a fresh session through discovery, evidence inspection and one new
  Claim. Use those measurements to decide whether to test a guided entry
  command or a long-lived JSONL process. Commit each completed probe
  durably and preserve the batch API for Claims discovered together.
- Benchmark time and SQL work for search and Dossier separately over
  stores with Runs. The [local read benchmark](#search-and-dossier-read-cost)
  found one Canonical Name query per Claim. Search now reads names in one
  query when requested. It still scans Claims. Add indexed or FTS search
  and further projections where measurements justify them. Preserve
  search recall, staleness semantics and accurate counts. Use observed
  duplicates and conflations to decide whether Claim merge and split
  need first-class workflows.

**Acceptance cases**

- Replay a committed write after losing its response. Return its existing
  receipt and create no duplicate provenance. Reusing the decision for a
  different Claim or session fails. If a batch fails, it commits neither
  Claims nor search decisions.
- Run a fresh session through discovery, Dossier, evidence inspection and
  one new Claim using only the public interface and its docs. Compare tool
  calls, recording time and retries with the baseline. Verify that shorter
  commands or fewer process starts still commit each completed probe.
- Publish before and after search and Dossier timings on the same fixtures,
  with realistic Runs and both small and large stores. Check candidate recall
  against known equivalent and distinct Claims. A faster search that hides
  relevant prior work can increase total research cost.

**Exit gate** — The ledger passes the scored quality, recovery and cost gates
against both Cold and Notes before coordinator development. If it falls
short, fix a measured bottleneck and retest or keep the standalone ledger.

#### Search and Dossier read cost

Run `python3 bench/read_cost.py` from the skill directory. It creates a
fresh ledger per size with four Hypotheses, fresh citations, aged
measurements, and failed repeat Runs. Searches check that the intended
Claim is returned by words and by Canonical Name. The Dossier check
compares assertion and qualifying evidence counts. Search timings include
writing the search token. Both operations exclude Python startup.

On macOS with SQLite 3.35.5, nine repetitions gave these median times.
The benchmark took SQL counts in a separate repetition.

| Claims / Runs | Operation | Before ms | After ms | SQL statements before → after |
| --- | --- | ---: | ---: | ---: |
| 128 / 143 | Search words | 0.679 | 0.477 | 132 → 4 |
| 128 / 143 | Search names | 0.675 | 0.536 | 132 → 5 |
| 128 / 143 | Dossier | 2.386 | 2.452 | 511 → 511 |
| 1,024 / 1,151 | Search words | 4.890 | 3.224 | 1,028 → 4 |
| 1,024 / 1,151 | Search names | 4.862 | 3.794 | 1,028 → 5 |
| 1,024 / 1,151 | Dossier | 18.606 | 19.459 | 3,983 → 3,983 |

At 1,024 Claims, the approximate SQLite step count dropped from 38,900
to 25,600 for word search and from 39,100 to 29,900 for named search.
The Dossier used about 94,100 steps in both runs. These are local
operation timings. The paired evaluation measures the full workflow.

### Phase 3 — Prototype coordination beside the ledger

**Status** — Planned. Start if Ledger beats both kinds of notes on the
[harder tasks](HARD_TASKS_PLAN-2026-12-25.md#how-the-result-picks-the-next-step).
The first version of these tasks cannot tell (2026-12-25). Notes that save every
item did as well as the ledger, because the last agent can reread all the evidence.

Build a coordinator that picks ready work, saves results and resumes after
interruption. Start with one objective, explicit acceptance and stop rules,
a small dependency graph, one worker at a time, and one attempt record per probe.
Record `no_signal`, blockers, and actual cost. On restart, reconcile
completed checkpoints and recover interrupted attempts. Use public ledger
operations to preserve evidence from each completed probe.

Scope the first prototype to selecting ready work, starting a fresh
session, recovering interrupted work and enforcing a budget. Keep
assignment separate from attempt. Add concurrency, leases and heartbeats,
retry and cancellation policy, cost estimates and approval queues when a
measured workflow warrants each one. Reuse the repository coordination
designs linked from the boundary ADR.

**Acceptance cases**

- Give the coordinator one ready probe, one blocked probe and a budget.
  It runs the ready probe, records `no_signal` if needed, and releases the
  blocked probe only when its dependency is met. If the budget runs out, it
  records the reason and leaves unfinished work visible.
- The coordinator owns the checkpoint. It gives each attempt a stable key
  and captures the probe result durably before acknowledging completion or
  dispatching more work. It writes any resulting evidence through the public
  ledger interface and records the returned IDs. A result with no Claim
  still gets an attempt outcome.
- Restart a fresh worker at each [recovery boundary](EVALUATION_PLAN.md#checkpoint-recovery).
  Distinguish unfinished work from results awaiting a ledger write. Recover
  committed evidence by key when its receipt is missing. Keep one result per
  checkpoint even when the worker or controller retries.

**Exit gate** — The prototype passes paired evaluation against the standalone
ledger and both lightweight arms before expanding coordination scope.

### Phase 4 — Synthesize and qualify a release

**Status** — Planned. Start once the coordinator passes Phase 3.

Generate a reproducible report from a pinned run snapshot. Include the
answer and its Claim, Proof and source references, current supporting and
refuting evidence, contradictions, failed or stale evidence, unresolved
gaps, deferred work and the explicit stop reason. Use the same answer
contract as the lightweight arms for grading.

**Acceptance cases**

- Pin the evidence IDs, evidence assessment and source revisions used in the
  report together with the accepted answer text and stop reason. Render the
  same snapshot twice. Check that its evidence, links and stop reason match.
  A later assessment of changed sources produces a new report snapshot.
- Follow each material conclusion to a source or a Claim and its Proof or
  Run through public inspection. A fixture with contradictory or stale
  evidence must identify the conflict and state what remains uncertain.
- Exercise both an objective that meets its acceptance criteria and an
  objective that stops at its budget. The report states why each run ended
  and which tasks remain open or deferred. Publish the release revision,
  fixture manifest, per-arm scores and costs, and the decision against the
  frozen gates.

**Exit gate** — Run the complete candidate on fresh scored fixtures and
publish all paired outcomes. Release only after it passes the quality,
recovery and cost gates against the standalone ledger, Notes and Cold.

## Implementation record

## Shape

Twenty tables, every write an INSERT, no UPDATE anywhere in the source, and one
DELETE that only ever touches `artifact_bytes`.

Ids are content hashes. Timestamps are written by the database. Races are
arbitrated by unique indexes on (subject, replaced row), so the loser gets a
constraint violation and re-reads.

## Environment

Python 3.9 or later, standard library only, SQLite in WAL mode. Zero
dependencies is a requirement, not a preference: an Agent has to run this
wherever it lands, and a store that needs an environment built first is a store
nobody opens.

Development runs against the `research-ledger` conda environment, pinned to
3.12 by `environment.yml`. The interpreter is the only thing it pins, because
there is nothing else to pin.

```bash
conda env create -f environment.yml
conda activate research-ledger
python -m unittest discover -s tests
```

Every change must also pass on the system 3.9, which is the compatibility
check that keeps the "runs anywhere" claim honest:

```bash
/usr/bin/env python3 -m unittest discover -s tests
```

Run the suite with warnings promoted before committing. A leaked file handle
prints a warning that nobody reads, and the next real warning hides behind it:

```bash
python -W error::ResourceWarning -m unittest discover -s tests
```

## Stage 1: the append-only core

**Goal**: `ledger/store.py` with the schema, content-addressed ids, database
clock, append-only triggers, the status chain, and the Lease chain.
**Success Criteria**: eight writer processes on one file produce no lost writes,
no duplicate Claims, and no `database is locked`. No UPDATE statement exists in
the source.
**Tests**: two Agents writing the same sentence produce one Claim row; UPDATE
and DELETE on every populated append-only table raise, and every table carries
both guards; two status transitions from one parent, exactly one commits and the
other raises a constraint violation; a Lease cannot be taken while live; an
expired Lease can be taken; a Lease that expires unreleased stays readable as a
crash record; an eight-process writer test asserts final row counts; a source
scan finds no UPDATE and no DELETE outside `artifact_bytes`.
**Status**: Complete. 32 tests pass on Python 3.12 and on 3.9.

```bash
python3 -m unittest discover -s tests
```

## Stage 2: writing a Claim honestly

**Goal**: structural validation, the search-then-write token, Artifact ingest
with three storage modes and provenance, `purge`.
**Success Criteria**: a Claim cannot enter without a Falsifier, a Proof, a
Relevance, and a fresh search token. No wording rule exists in the validator.
**Tests**: each structural rejection has a failing case and a passing one; a
hedged, first-person, rambling Claim passes, because the validator holds no
wording rule; a write with no token, an unknown token, another Agent's token, or
a stale token is refused; a refused Claim writes nothing at all; Artifacts store
inline below the limit, as a copied object above it, and as hash plus locator
above the copy limit; a re-hash detects an edited object and an edited locator;
`purge` drops bytes, keeps the hash, appends a tombstone, and refuses to let the
same bytes back in.
**Status**: Complete. 106 tests pass on Python 3.12 and on 3.9. Runs resting on
a purged Artifact read as Stale in Stage 3, where Runs exist.

## Stage 3: running Proofs

**Goal**: the executor for `execution` Proofs, the environment fingerprint, the
attestation path for the three kinds that cannot execute, and derived staleness.
**Success Criteria**: a caller can never supply the verdict of an executed Run.
**Tests**: a passing command records `pass`, a non-zero exit records `fail`, a
timeout records `error`, and a command that cannot start records `error` rather
than `fail`; the fingerprint moves when an input Artifact changes and not when
the wall clock does; `attest` refuses an `execution` Proof and `run` refuses
every other kind; `run` has no verdict parameter, asserted by reading its
signature; a Run releases its Lease even when the command fails; six runners
racing one leased Proof produce one Run; each staleness rule fires for its own
kind and no other.
**Status**: Complete. 161 tests pass on Python 3.12 and on 3.9.

## Stage 4: reading the store

**Goal**: the Dossier with capped sections, the Grade tuple, contradiction
candidates, disputed Relevances, the wake list, and Readback recording.
**Success Criteria**: the entry read stays a fixed size as the store grows from
30 Claims to 5000.
**Tests**: every section respects its cap; the Grade rises when a second Agent's
Run passes and not when the same Agent runs twice; a stale Run stops counting
toward a Grade; a Claim that only ever passed is not Broken and one that never
passed is not Broken either; the store never retracts a Broken Claim itself; a
retraction must cite a failing Run, a contradicting Claim, or a withdrawal; a
contradiction candidate is found for quantity Claims with shared names and
disjoint tolerances, and a Merge brings two spellings into conflict; a declared
Contradiction is a fact and a computed one is a candidate; a disputed Relevance
leaves both counts; a deferred Hypothesis appears only when its Wake Condition
tests true; Dossier size is flat across a 30 to 1000 Claim growth run.
**Status**: Complete. 212 tests pass on Python 3.12 and on 3.9.

## Stage 5: the skill

**Goal**: a CLI an Agent can drive, and `SKILL.md` carrying entry,
search-then-write, per-Claim commit, and no exit step. Compose `plain` for the
prose Body and the Standalone Restatement.
**Success Criteria**: an Agent given only a Dossier writes valid Claims for a
whole session, including for probes that found nothing, and never batches writes
to the end.
**Tests**: every command prints JSON and a refusal exits non-zero with its
reason; a write with no search is refused through the CLI; a deferral with no
Wake Condition is refused by the API and by the schema independently; attesting
an execution Proof is refused; opening a ledger that is not there is refused; a
full walkthrough runs end to end.
**Status**: Complete. 226 tests pass on Python 3.12 and on 3.9, plus a
hand-driven walkthrough of the commands `SKILL.md` documents.

Publishing is not done. Moving to `skills/research-ledger/` touches the root
`README.md` and `.claude-plugin/plugin.json`, which are outside the directory
this work was scoped to. The steps in `AGENTS.md` are the remaining work.

## Stage 6: the acceptance story

**Goal**: `tests/test_acceptance.py`, one research story told end to end. Three
sessions, two Agents, one Hypothesis, and no conversation between them.
**Success Criteria**: the design's promise holds under a session that ends
without warning, and a cold Agent can continue work it never did from the store
alone.
**Tests**: a session killed with SIGKILL keeps every Claim it reported as
committed; nothing half-written survives the kill, so every surviving Claim
still has its Proof, its Relevance, and its Phrasing; a cold Agent reads the
dead end and does not repeat it; a cold Agent traces support to a Run and an
environment fingerprint without opening a transcript; a second Agent's
corroboration raises the Grade from one agent and one kind to two and two; two
Agents who never met disagree on the record and the counts say so; two
quantities that cannot both be right surface as a candidate; a passing Run goes
stale when its locator data drifts; a Claim that breaks is reported and never
retracted by the store; an Agent retracts it and the Dossier moves on while the
Claim stays readable; deferred work wakes when its condition tests true; entry
stays bounded after all of it.
**Status**: Complete. 238 tests pass on Python 3.12 and on 3.9. The kill tests
ran ten times without flaking.

### What Stage 6 taught

**Only a locator Artifact can drift.** The first drift test lowered the copy
limit but not the inline limit, so a small file went inline and the store held
its bytes. Bytes the store holds cannot change, which is the point of holding
them. Drift is a property of data the store only points at.

**The kill test is the one that tests the premise.** Everything else asks
whether a mechanism works. This asks whether the design's founding claim is
true: the occupant does not choose when it leaves, and what it wrote is the
whole result. It holds because every Claim commits with its Proof and its
Relevance in one transaction, and the test asserts that for every surviving row
rather than trusting the transaction.

## The measurement that decides this

The original cold versus warm measurement is described in
[`EXPERIMENT.md`](EXPERIMENT.md). The new [paired protocol](EVALUATION_PLAN.md)
adds a Notes baseline, multiple fixtures, a shared answer rubric, and
end-to-end costs that include building the handoff.

## What Stage 1 taught

**Eleven record types became twenty tables.** Every chain needs its own table to
stay append-only: status, phrasings, and leases each hold their history, and a
release, a retraction, and a purge are rows rather than flags on the row they
answer. The ADRs count record types. The schema counts tables. Both are right.

**A root row uses `parent_seq = 0`, never NULL.** SQLite treats NULLs as
distinct inside a unique index, so two Agents creating the "first" status row
would both succeed and the chain would fork on day one. This is the kind of
thing that would have passed every single-process test.

**Artifact bytes live in their own table.** ADR 0013 said purge removes bytes
and nothing else. Making that literally true means the bytes cannot share a row
with the Artifact's metadata, because removing them from that row would be an
UPDATE. Two tables keep the rule checkable by grep, which is what the test does.

**The whole schema is created at once**, including tables no stage has written
to yet. The alternative was a migration per stage, which means building and
testing migration machinery before there is any data to migrate.

**BEGIN IMMEDIATE and the unique indexes do different jobs.** The transaction
stops two processes writing at once. The index catches the Agent that read the
chain tip before opening its transaction, which is the race that actually
happens when work is asynchronous.

## What Stage 2 taught

**A doubled percent sign is right in one string and silently wrong in the next.**
The token freshness query spelled a strftime format with `%%`, correct in a
`%`-formatted string and meaningless in a plain one, so SQLite compared against
a literal and every token passed as fresh. Both clock expressions are module
constants now, and no query spells a format inline. Only the stale-token test
caught this.

**One public door.** Stage 1's `add_claim` was deleted rather than kept beside
`record`. Two ways in, one of which skips validation, is how the rule stops
being true six weeks later.

**A purge has to refuse re-ingest.** Without that, anyone storing the same bytes
again quietly undoes it, and the tombstone becomes a lie.

**`rehash` on an inline Artifact compared a value with itself.** It passed,
because bytes inside an append-only table cannot drift, so the check looked
redundant while being written. Written honestly it costs one line, and the test
now says what it means.

**One decision was made by default, not in the session.** A Standalone
Restatement is required when the Body is not prose, because an equation or a
quantity cannot be read as a sentence. For prose the Body is the restatement.
This was assumed during the grilling rather than asked, and it is recorded here
rather than as an ADR because it is cheap to reverse.

## What Stage 3 taught

**`julianday` counts whole milliseconds.** A Run read in the millisecond it was
written has an age of exactly 0.0, so a citation horizon of zero read as fresh
forever under `>`. Citation staleness compares with `>=`, and a horizon of zero
now means what its author meant: no shelf life.

**The fingerprint describes where the ledger lives, not where the command ran.**
A staleness check has to recompute the fingerprint later, and storing the
command's working directory to do that would put a machine-specific path in
every Run. The ledger sits with the project (ADR 0008), so its directory is the
stable reference, and the repository commit it records is the project's.

**A missing or purged input is an `error`, never a `fail`.** A failing Run reads
as evidence against the Claim. A Proof that could not be tested at all is not
evidence of anything, and conflating the two would quietly refute good Claims.

**`supersessions` was missing.** The grilling settled two relations between
Claims, and Stage 1 built a table for `contradictions` only. Derivation
staleness needs supersession, so the table arrived here instead.

## What Stage 4 taught

**The read side wanted its own module.** `ledger/project.py` holds it as a mixin
over `Ledger`. A write appends and arbitrates a race; a read stays bounded
however large the store grows. Two rules, two files.

**Broken is a fact about a Claim, not about one Proof.** The first version asked
whether one Proof passed and later failed, which misses the ordinary case: an
Agent adds a second Proof by another route and that one fails. The question is
whether this Claim ever passed and later failed, whichever route was used.

**A test wrote the same sentence twice under opposite directions.** Content
addressing did exactly what it should: one Claim, two opposing Relevances, and
the Dossier reported twelve disputed Claims and nothing supporting. The test was
wrong and the store was right, which is the outcome worth having.

**The growth test runs to 1000 Claims, not 5000.** Every write commits its own
transaction with `synchronous=FULL`, so 5000 of them spend the test's budget on
fsync. Durability is the point of this store, so the number moved rather than
the pragma.

## What Stage 5 taught

**The Dossier was handing back raw JSON.** A quantity Claim's body is a mapping,
so the entry view showed `{"tolerance":0.05,"unit":"s","value":4.1}` as the
thing to read. The Standalone Restatement existed for exactly this and was going
unused. A summary now reads as its restatement and keeps the stated body
underneath. No unit test found this. Driving the CLI by hand did, in one line of
output.

**A refusal that prints nothing is worse than a crash.** A deferral without a
Wake Condition hit the schema CHECK, which escaped the CLI as a traceback: exit
code set, stdout empty, and an agent parsing JSON learns nothing. The store now
refuses it in words, the schema still refuses it underneath, and two tests hold
both ends. The CLI catches database errors rather than leaking them.

**The rule is enforced twice on purpose.** One test asserts the API refuses a
deferral without a Wake Condition, another asserts the schema refuses the same
insert from a writer that goes around the API.

## Deferred, not decided

- A text export a human can diff in git. Nothing decided; the CLI covers Agents.
- Postgres. ADR 0008 fixes when to revisit: Agents on separate machines.
- Unit checking with a real library. ADR-free for now; Q30 keeps units as
  strings until the mismatch flags prove noisy.

# Round two: what the experiment and a month of use turned up

`RESULT.md` holds the experiment. The store lost: warm took 32 steps against
cold's 17, spent 17 of them on bookkeeping, and saved two steps of research.
Stages 7 to 11 answer that, plus the defects still open from it.

## Stage 7: two small fixes

**Goal**: search reads the restatement, and `_connect` pins
`PRAGMA synchronous`.
**Success Criteria**: a quantity Claim is findable by the sentence a person
would type, and the durability setting is stated rather than inherited.
**Tests**: a search for words from a quantity Claim's restatement returns it; a
second measurement finds the first; a search still matches on the raw body; a
candidate reads as a sentence; prose Claims match as before; an unrelated query
still finds nothing; a new connection reports `synchronous = 2`.
**Status**: Complete. 275 tests pass.

The raw body was unsearchable too. `fold` splits on whitespace, so
`{"unit":"s","value":4.1}` was one glued token that matched nothing. Search now
splits on anything that is not a letter, a digit, a dot or a hyphen, which keeps
`1e-8` whole and frees the words inside JSON.

The pragma test passed before the change, because SQLite already defaults to
`FULL`. It proves nothing today and it locks the behaviour against a later
accident, which is why it stays.

## Stage 8: pin the code a Proof runs

**Goal**: a Run records the hash of every script its command names, and goes
Stale when one of them changes.
**Success Criteria**: editing a script after a Run makes that Run Stale, whether
or not anyone registered the script as an Artifact.
**Tests**: a Run over a script is fresh; the Run records the hash it saw;
editing the script makes it stale and the reason names the file; deleting it
does the same; editing a file the command does not name leaves it fresh; a
command naming no file still runs; the interpreter is not hashed; a data file
the command names is pinned too.
**Status**: Complete. 283 tests pass on 3.12 and 3.9. Recorded as ADR 0014.

### Why the obvious fix was wrong

The experiment reported that inline Artifacts are never rehashed, and I wrote
that down as the fix. It is not the fix, and the reason matters.

An inline Artifact's bytes sit in `artifact_bytes` under a write-once trigger.
They cannot drift. `rehash` on an inline Artifact is true by construction, so
calling it from `run_state` would cost a query and prove nothing.

The hole is one step over. The store holds a **copy**, the command runs the
**original**, and nothing compares them. Registering the script as an Artifact
does not help, because the Artifact is the copy. A script nobody registered is
pinned by nothing at all.

So `inputs` pins data and nothing pins code. Stage 8 hashes the files the
command actually names, at run time, and again when a reader asks whether the
verdict still holds.

Known limit: this hashes the files in the command, not what those files import.
A script whose imports moved still reads fresh.

## Stage 9: one call per proved Claim

**Goal**: `observe` runs a command and records the Claim about it in one call.
**Success Criteria**: a proved Claim costs one process instead of two.
**Tests**: `observe` writes claim, proof and run together; it returns the ids it
wrote; a failing command still records the Claim and its failing Run; a refused
Claim runs no command and writes nothing; `observe` takes no verdict argument;
only an execution Proof can be observed; the code is pinned the same way.
**Status**: Complete. 292 tests pass.

## Stage 10: many Claims in one process

**Goal**: `record --from` accepts a list of Claims and writes them in one
process.
**Success Criteria**: the fixed cost of starting python is paid once for a
batch, not once per Claim.
**Tests**: a batch writes every Claim; one bad Claim refuses the whole batch; a
bad hypothesis or a stale token does the same; a batch of one matches a single
record; the same Claim twice in one batch writes one row; through the CLI a list
writes every Claim, one bad Claim writes nothing, and a single Claim object
still returns `claim`.
**Status**: Complete. 301 tests pass.

`record` now calls `record_many` with a list of one, so there is still one write
path rather than two. `_prepare` checks a Claim and touches no connection;
`_insert` writes it inside a transaction the caller owns. That split is what
lets a batch check everything before writing anything.

The output shape mirrors the input: one Claim gives back `claim`, a list gives
back `claims`. A key still carries one kind, `tests/test_shapes.py` still
passes, and a caller that hands over one Claim reads the key it always read.

### Why not an MCP server

The grilling rejected one, reasoning that an Agent already has a shell so a
server buys a process and a protocol and no capability. The experiment then
measured 217 ms per Claim, all of it python starting up, and that reasoning is
now contradicted by data.

Batching is the boring half of the fix and needs no new process to supervise. If
it leaves the cost too high, the ADR to write says the earlier decision was made
without data, and here is the data.

## Stage 11: measure it

**Goal**: measure the cost of a proved Claim before and after, and record both.
**Success Criteria**: an honest number to set against the experiment's 217 ms.
**Tests**: a repeatable script in `bench/`, run enough times to report a spread.
**Status**: Complete. `bench/write_cost.py`, ten Claims a round, five rounds.

| way | ms per Claim | |
| --- | --- | --- |
| proved: `record` then `run` | 465.7 | how it worked before |
| proved: `observe` | 256.7 | 1.8 times cheaper |
| written: `record` one at a time | 212.9 | |
| written: `record --from` a list | 20.9 | 10.2 times cheaper |

Compare inside a group and never across one. A batch writes Claims and runs
nothing, so setting it against `record` then `run` would count work it never
did. The benchmark says so in its own docstring, because a number this easy to
quote is a number somebody will quote wrongly.

`record` alone at 212.9 ms lands on the experiment's independently measured
217 ms, from a different harness on a different day. That is the closest thing
to a replication this project has.

**What it does not fix.** A bare `record` is 212.9 ms and `observe` is 256.7 ms,
so python starting up is still most of the cost of a single proved Claim. A
batch hides it by paying once for many. Nothing here gets one proved Claim under
about 250 ms, and nothing will while every call starts a process. That is the
number an MCP server or a long-lived session would be judged against.

# Round three: the store was lying

`AUDIT-2026-09.md` records an outside audit, what I reproduced, and where I
disagree about what to do next. Stages 12 to 14 are the three findings that make
the store report things its own evidence contradicts. They come before any
roadmap work.

## Stage 12: a Proof passes only when it should

**Goal**: `expect` refuses a key it does not know, and a result that is not a
finite number is never a pass.
**Success Criteria**: no expectation can be satisfied by a typo or by `nan`.
**Tests**: `nan`, `inf` and `-inf` read as inconclusive rather than pass; a real
number still passes; an unknown key in `expect` is refused at write time; a
known key beside an unknown one is still refused; the runner refuses one too, so
a Proof built by hand cannot pass on a check nobody ran; a non-finite expected
value or tolerance is refused.
**Status**: Complete. 331 tests pass.

## Stage 13: one Claim is one assertion

**Goal**: Canonical Names join the Claim id, and a second write that disagrees
about the Falsifier or the Restatement is refused rather than dropped.
**Success Criteria**: two measurements about different subjects cannot become
one Claim, and no field is lost in silence.
**Tests**: same body and different names give different Claims; names never
merge across subjects; same body and same names give one Claim; name order does
not matter; prose still dedupes; a disagreeing Falsifier is refused and says so;
likewise a Restatement; the refusal writes nothing; an identical rewrite is
still free.
**Status**: Complete. Recorded as ADR 0015, which narrows ADR 0003.

## Stage 14: support means evidence

**Goal**: the computed state rests only on Claims that are not retracted and
hold a fresh passing Run.
**Success Criteria**: a Hypothesis whose only Claim is retracted, unproven or
failing does not read as supported.
**Tests**: a fresh passing Run counts; an unrun Claim does not; a retracted one
does not; a Claim whose only Run failed does not; a stale Run stops counting;
refuting evidence beats unproven support; the asserted counts still report what
Agents claimed, under their own key.
**Status**: Complete. `counts` keeps its meaning and `evidence` is the new key,
so the other repository's parser is unaffected.

## Next at the time

Entry cost. 0.22 s at 100 Claims, 3.41 s at 400, 13.73 s at 800. The Dossier
scans every Claim and compares quantity Claims pairwise before it slices. The
existing scale test measures the Dossier's byte size and passes throughout,
which is a success criterion measuring the wrong thing.

Then the paired evaluation on a prior-work-heavy question, before any
coordinator work. See `AUDIT-2026-09.md` for the argument.

## Stage 15: entry does bounded work, not just bounded output

Measured before starting: a Dossier over ten Claims that each hold one Run takes
1.284 s, runs 206 SQL statements, and spawns **20 subprocesses**. `run_state`
recomputes the environment fingerprint, which shells out to `git rev-parse`, and
the Dossier asks for each Run's state twice, once through `grade` and once for
the stale list. The audit's 13 s at 800 Claims was measured with no Runs at all.
A store with Runs is far worse.

**Goal**: the Dossier spawns no subprocess per Run, computes each Run's state
once, and finds contradiction candidates by sorting rather than by comparing
every pair.
**Success Criteria**, fixed before measuring:

- a Dossier over a store with Runs spawns at most one subprocess in total;
- each Run's state is computed at most once per Dossier;
- time grows no worse than linearly: the ratio from 200 Claims to 800 stays
  under 6, where quadratic growth would be 16.

**Tests**: count the subprocesses a Dossier spawns over ten Claims with Runs;
count the `run_state` computations, by wrapping the uncached body rather than the
asking, which the first version of this test got wrong; the widest disagreement
comes first; quantities that all overlap yield nothing; different units are never
compared; a timing gate joins the byte-size test rather than replacing it.
**Status**: Complete. Recorded as ADR 0016.

| | before | after |
| --- | --- | --- |
| 100 quantity Claims | 0.22 s | 0.02 s |
| 400 | 3.41 s | 0.07 s |
| 800 | 13.73 s | 0.13 s |
| 10 Claims each with a Run | 1.284 s, 20 subprocesses | 0.005 s, 0 subprocesses |

Zero subprocesses rather than the one the criterion allowed: the fingerprint was
already computed and cached while the Runs were recorded.

Three causes, in the order they mattered. `run_state` shelled out to
`git rev-parse` per Run. The Dossier asked for each Run's state twice. And every
per-Claim question scanned a whole table, because eight indexes were missing;
those arrive as schema version 3 and an older store gains them on open.

The first gate attempt failed honestly at 6.6 times for four times the Claims,
which is what sent me looking for the indexes rather than moving the gate.

### The one thing that cannot be made cheaper

`counts` and `evidence` are counts over every Claim bearing on the Hypothesis,
so entry is at least linear in those Claims. Making it sublinear would mean
reporting a number computed from a sample, and a count that is sometimes wrong
is worse than a count that costs a query. The lists stay capped; the counts stay
honest.

## Stage 16: `list` tells the truth

**Goal**: the total is the number of Hypotheses, not the number returned, and
there is a way to see past the first page.
**Success Criteria**: a store of 61 Hypotheses reports 61 and hands back 50,
and the remaining 11 can be fetched.
**Tests**: 61 Hypotheses report a total of 61; the first page holds the cap; an
offset returns the rest; the pages do not overlap and together hold everything;
an offset past the end returns nothing and still reports the truth; a small store
reports its own size; a cap below one and a negative offset are refused.
**Status**: Complete. 348 tests pass on 3.12 and 3.9.

## Stage 17: the command line reaches every operation

Nine operations existed only in the Python package, so an Agent working through a
shell could not reach them. One of them cost information during the experiment:
the warm run measured something that bore on the first Agent's Hypothesis, and
`record` sets one Hypothesis per Claim with no command to add a second, so the
connection existed in the research and never reached the store.

**Goal**: every store operation an Agent needs has a command, without taking the
surface from twenty commands to twenty-nine.

Five of the nine only read. They fold into one `show`, which dispatches on the
id it is given: `c_` for a Claim, `p_` for a Proof, `h_` for a Hypothesis,
`sha256:` for an Artifact, and a number for a Run. That answers `rehash` and
`run_state` as the state of the thing rather than as their own commands, and it
closes a separate gap: an Agent could not read a Proof's command before running
it.

The merge retraction goes on `merge` as a flag, because retracting one is rare
and it acts on the same thing.

So four new write verbs, one new read, one new listing, and one flag.

| operation | command |
| --- | --- |
| `add_relevance` | `bears` |
| `add_phrasing` | `rephrase` |
| `declare_contradiction` | `contradict` |
| `supersede` | `supersede` |
| `retract_merge` | `merge --retract` |
| `rehash` | `show <digest>` |
| `run_state` | `show <run seq>` |
| `live_lease` | `leases` |
| `abandoned_leases` | `leases` |

**Success Criteria**: an Agent with only a shell can attach a Claim to a second
Hypothesis, reword one, declare a contradiction, supersede one, undo a merge,
read a Proof before running it, ask whether a Run still holds, and see which
Leases an Agent died holding.
**Tests**: one per command through the command line, including its refusals;
`show` answers for each of the five id kinds and refuses an id it cannot place;
`bears` makes the second Relevance visible in the other Hypothesis's Dossier and
leaves the first alone; `leases` separates live from abandoned; the shapes test
walks every new command, so no new key carries two kinds of value.
**Status**: Complete. 373 tests pass. Twenty-six commands, up from twenty.

Three refusals came back as something an Agent cannot parse, and the causes were
worth fixing rather than the tests worth relaxing.

An argparse `choices` error prints usage text to stderr and exits 2, so `bears`
takes its direction as a plain string and the store checks it. Every existing
command with `choices` or `required` has the same gap, which is recorded here and
not fixed: it is a change to every parser, not to this stage.

`add_relevance` let a foreign key reject an unknown Hypothesis, which surfaced as
a schema error. It now checks the Claim and the Hypothesis and names whichever is
missing.

`declare_contradiction` let a Claim contradict itself. It refuses now.

## Stage 18: the store holds the comparison

A real store of 93 Claims, copied from a private research project,
settles how this has to work. Of its 98 execution Proofs, 70 check an exit code
and 28 check a value with a tolerance. None use `stdout_contains`.

Those 70 are the problem stated in numbers. One of them runs a script that
searches arXiv three times, adds the results, prints `entries across three
phrasings: 0`, and then compares with `[ "$total" -eq 0 ]`. The store records
that a script exited zero. It does not record that the number was zero, or that
zero was the bar. The comparison an execution Proof exists to hold lives in a
shell script instead.

The printed line is not a bare number, so `_last_number` could not read it even
if the Proof asked for a value. Real output is labelled, not bare.

**Goal**: a Proof can say where the number is and what must be true of it, and
the store performs the comparison.

- `read` in the Proof body says where: `{"json": "speedup"}` for a command that
  prints JSON, or `{"after": "entries across three phrasings:"}` for a command
  that prints a labelled line. A Proof with no `read` falls back to the backward
  scan.
- `expect` gains `at_least` and `at_most`. `value` with `tolerance` stays.

**This is additive, not a replacement.** Proofs are append-only and 28 Proofs in
that store already expect a value with no `read`. Their bodies cannot be
rewritten, so the scan stays as the fallback. I told the owner it would replace
the scan, and that was wrong.

**The same hole sits one level up.** `expect` refuses a key it does not read.
The body does not. Write `input` instead of `inputs` and the Artifacts are never
pinned, the Run passes, and nothing says a word. The body now refuses an unknown
key too.

**Success Criteria**: the arXiv check above can be written so the store holds the
number and the bar, and every Proof in the copied real store still behaves as it
did.
**Tests**: `at_least` and `at_most` pass and fail on both sides; a non-finite
bound is refused; an unknown body key is refused, `input` for `inputs` named in
the message; `read` by JSON field, including a nested one; `read` after a label;
a missing field, unparsable output, and an absent label each read inconclusive
rather than passing; a Proof with no `read` still uses the scan; a named field
beats the trailing number that the scan would have taken; the note records what
was compared; the copied real store replays with no change in verdicts.
**Status**: Implemented in `15196f3`. The current suite covers structured
reads, bounds and the legacy fallback. Replay of the copied store has not
been verified in this roadmap review.

## Stage 19: staleness fires for a reason about this Run

Found by checking Stage 18 against the real store. Of its 210 Runs, 176 read
**stale**, all saying "the environment moved since this run". Measured across the
179 executed Runs that hold an environment record:

| key | differs |
| --- | --- |
| `commit` | 179 of 179 |
| `python` | 179 of 179 |
| `machine` | 43 of 179 |

My first write-up blamed `python` and `machine`. The measurement corrects it:
dropping those two fixes nothing, because the commit alone keeps every Run stale.
A signal that fires on everything says nothing, and Stale is how this store asks
for a recheck.

Three parts, coupled. Dropping the commit without the second part turns a false
Stale into a false **fresh**, which is worse.

### Hash every file a command names, including the first

ADR 0014 skips the first element as the interpreter. That breaks on the commonest
shape there is: `./checks/no_reported_state_spread.sh`, where the script *is* the
first element. Four Proofs in the real store had their script pinned by nothing.

Hashing every element that names an existing file takes coverage from 94 of 98 to
98 of 98. A bare `python3` still resolves to no file and is still skipped. An
interpreter named by absolute path does get hashed, so a toolchain upgrade marks
those Runs Stale, which is defensible and is the cost.

### Let a Proof name paths to watch

Ten Proofs run `cargo run --manifest-path composition_overlap/Cargo.toml`, which
compiles Rust the command never names. Only the commit caught a change to that
source. `watch` takes paths whose contents matter beyond the command line: a file
is hashed, and a directory hashes the files under it, skipping dot-entries and
refusing above 500 files so nobody points it at a build tree by accident.

### Separate the record from the digest

The record keeps `python`, `machine` and `commit`, because a Run without a
fingerprint is a rumour with a timestamp (ADR 0007) and all three help diagnose
"passed in August, fails in March". The digest that drives staleness covers the
platform, the tools, the inputs, the code and the watched paths. `python` is the
reader's interpreter and `machine` is the interpreter's architecture, so the same
laptop reports arm64 or x86_64 depending on which build opens the file. Neither
says anything about whether the command would still pass.

**Success Criteria**: on the real store, a Run stays fresh across an unrelated
commit and a different reading interpreter, and goes Stale when a file the
command names or a watched path changes.
**Tests**: the fingerprint does not move when the reading interpreter changes,
nor when an unrelated file in the repository changes; it moves when a file the
command names changes, when a watched file changes, and when a file appears
inside a watched directory; a script given as the whole command is hashed; a bare
interpreter name is not; `watch` refuses a path holding more than 500 files, and
skips dot-entries; one test states what the digest covers, so the next person
adding a key has to say why it belongs.
**Known cost**: any change to the digest's shape marks every Run written under
the old shape Stale, once. The real store's Runs are already Stale, so it loses
nothing.
**Status**: Complete. 430 tests pass. Recorded as ADR 0017, which narrows 0014.

Checked on the real store, including the part expected to fail. Its 179 existing
Runs still read Stale, which is the one-time cost written down above. A Run
recorded after the change reads fresh, stays fresh through a new process, goes
Stale naming the exact file when that file changes, and reads fresh again when
the file is put back. Staleness is a comparison, not a flag.

Two of the old Stage 8 tests asserted the rule this stage changed. They now
state the new rule and name its cost, rather than being deleted: an interpreter
written out in full is hashed, so a toolchain upgrade marks those Runs Stale.
