# asynch-research: design evaluation

Status: exploration. No skill files exist yet.
Date: 2026-08-06.
Owner decision required before any implementation.

## What this document evaluates

The proposal is a research capability where an LLM works inside a persistent
graph of objectives, questions, hypotheses, evidence, and findings. The occupant
enters the graph, does research, records what it learned with rich metadata, and
leaves. A later session enters the same graph and continues. Questions can be
deferred and resumed. Evidence gathered for an old question stays available to a
new one.

The framing offered for this is the containment room in *There Is No Antimemetics
Division*: research happens inside a space, and the occupant retains nothing on
leaving it. Whatever was written down is the whole result.

This document evaluates that idea as a design, states where it fails, and
recommends what to build first. It also covers the part of the question that
reaches past a single skill, because most of the value here sits in components a
skill cannot contain.

## Summary of the recommendation

Build it, and treat the graph store as the primary artifact. The skill is the
smaller half of the system.

Three findings drive that recommendation:

1. The antimemetics framing has a hard design consequence that most agent
   memory designs violate: the occupant does not choose when it leaves. Any
   design with a closing "record your findings" step will lose its most valuable
   sessions, because the sessions that exhaust their context are the sessions
   that did the most work. Every write must commit at the moment of the
   observation.
2. The asset the graph accumulates is failed and negative results. Successful
   findings tend to survive anyway because they reach the answer. Paths already
   tried and abandoned are what a cold session repeats, and they are what
   transcripts record in a form nothing can query.
3. The schema is the design. A closed set of node and edge types with a
   validator is what separates this from an append-only notes file. This repo
   already contains the pattern for holding a model to a closed vocabulary, in
   `write2`'s `references/vocabulary.json` registries and the `alter-write2`
   validator.

The first buildable increment is a store, a validator, and one projection
script. The skill comes after those exist, because the skill's content is the
protocol for using them, and that protocol is not knowable until the projection
is real.

## The premise, taken literally

The metaphor is worth reading precisely, because it is load-bearing.

In the containment room, an occupant cannot rely on recall, cannot ask a
predecessor what a note meant, and cannot count on a graceful exit. The working
method that survives those conditions has three properties:

- Every record is self-contained. A node must be readable by someone with zero
  session memory.
- Provenance is mandatory. There is nobody to ask where a claim came from.
- Writing happens continuously. A record made at the end of a session is a
  record that may never exist.

Mapped onto an LLM research session, the room is the context window and the exit
is context exhaustion, a crash, a rate limit, or the user changing the subject.
All four arrive without notice. This is the difference between the proposal and
conventional session memory: compaction and summarization treat context loss as
a degradation to soften, and this design treats it as the operating condition.

The practical distinction is auditability. Compaction is lossy compression
chosen by a model under pressure, at the moment it has the least capacity to
choose well. A schema-governed write is lossy by a decision made in advance, in
a shape that a script can check.

## What the graph must hold

The schema is where this design succeeds or fails, so it is stated concretely
here. Counts matter less than closure: the set is fixed, and additions are an
explicit, reviewed operation.

### Node types

| Type | Holds | Key fields |
| --- | --- | --- |
| `objective` | Why research is happening | success condition, weight |
| `question` | An open point of uncertainty | state: `open`, `closed`, `deferred` |
| `hypothesis` | A candidate answer | credence |
| `evidence` | An external observation | source, retrieved_at, excerpt, horizon_days |
| `probe` | An executed action and its result | action, cost, outcome including `no_signal` |
| `finding` | A statement the occupant carries forward | supporting node ids |

### Edge types

- `asks`: objective to question
- `refines`: question to question
- `blocks`: question to question, which is how ordering and deferral are recorded
- `proposes`: question to hypothesis
- `tests`: probe to hypothesis
- `yields`: probe to evidence
- `supports` and `undermines`: evidence to hypothesis, weighted
- `contradicts`: evidence to evidence
- `resolves`: finding to question
- `supersedes`: finding to finding, which is how staleness is expressed

The edges carry the capability. Support and contradiction relations are what let
a script compute what to do next, so frontier selection stops being a judgment
the occupant re-makes from scratch on every entry.

### Metadata every node carries

`id`, `created_at`, `last_touched`, `session_id`, `author`, and a `standalone`
field: one sentence stating the node's content for a reader with no memory of
the session that wrote it.

The `standalone` field is the antimemetics requirement made mechanical. A
validator can check that it exists and is non-empty. A validator cannot check
whether it is any good, which is a real limit of this design and is listed again
below.

### Deferral carries a wake condition

A deferred question records `deferred_because`, `wake_when` stating the
condition that makes it live again, and `wake_check` stating how to test that
condition cheaply. A deferral missing `wake_when` should fail validation.

Deferral without a wake condition is abandonment with better manners. This rule
is the single cheapest way to keep the graph from silently filling with work
nobody will ever return to, and it is checkable.

## Why a graph and not something lighter

Three lighter options were considered and rejected. The reasons matter, because
each option is cheaper and would be the right answer if its limit did not bite.

**A running notes file.** Holds text well, holds relations poorly. It degrades
into an append-only log, so the occupant re-reads everything on entry. Entry
cost then grows with the length of the research history, which fails exactly
when the accumulated history becomes worth having.

**A task list.** Handles priority and deferral, which are two of the three
things asked for. It has no place to put evidence and no way to express that one
observation undermines a hypothesis. Research state collapses to what remains to
be done, losing what was learned.

**A vector store.** Retrieves by similarity, and similarity does not carry
entailment. "This measurement undermines that hypothesis" has no representation.
Contradiction, the relation most worth surfacing, is the one that similarity
search is least able to find.

The graph earns its cost specifically through the relations. If a use case
turns out to need only recall of past text, a vector store is cheaper and this
design is overhead.

### On the storage engine

Use SQLite with node and edge tables, or JSON lines. A dedicated graph database
is likely wrong here for three reasons: the projection queries are shallow, one
or two hops from a frontier; the store benefits from being diffable and
reviewable in git alongside the repo; and operational weight is a poor fit for a
repository of small composable skills. Revisit if traversal depth passes about
three hops or if cross-objective queries become common.

## Re-entry is the whole problem

A graph that accumulates for months cannot be read into context. Entry therefore
depends on a deterministic, bounded projection, and that projection is a script.

A workable frontier view returns:

- the top *k* open questions by computed priority,
- the one-hop neighborhood of each, which is its hypotheses and their direct
  evidence,
- every active contradiction edge,
- every piece of load-bearing evidence past its `horizon_days`.

If this projection is not cheap and deterministic, the occupant will fall back to
reading the whole graph, and the design collapses to the notes-file case. The
quality of this one script determines whether the system works.

### Priority should be computed, then overridden on the record

An occupant that both scores and selects its next question will rationalize the
selection. Compute priority in the script from explicit factors: objective
weight, count of questions blocked, estimated information gain, estimated cost,
and staleness of supporting evidence. Let the occupant override the ordering,
and require a recorded reason for the override.

The recorded overrides then become data about where the scoring function
disagrees with the occupant's judgment, which is the input to improving the
scoring function. This turns a soft problem into an accumulating measurement.

## Single occupancy, and where it can be relaxed

The proposal specifies one capable model occupying the graph. That choice buys
coherent judgment and removes merge conflicts, and it costs throughput and
adversarial cross-checking.

The choice can be kept while recovering most of the throughput: let retrieval
fan out across cheap parallel workers, and let only the occupant write
hypothesis, finding, and edge nodes. Probes and evidence are mechanical enough
to parallelize safely. Judgment stays in one head. This preserves the property
that motivated single occupancy and removes its main cost.

The loss that remains is adversarial cross-checking. A single occupant that
forms a wrong belief early will keep it, because it selects its own probes. The
`contradicts` edge is a partial defense, and a periodic second occupant reading
only the frontier and challenging load-bearing findings is a stronger one. Treat
that as a later addition.

## Where this fails

An honest evaluation needs the failure modes stated as plainly as the benefits.

**Ontology creep.** The occupant will invent node types when the schema does not
fit. Left alone, the graph becomes text with edges attached and the projection
stops meaning anything. This is the predictable death of this class of system.
The defense is a closed registry plus a validator that rejects unknown types,
with additions made through an explicit operation. The `alter-write2` pattern in
this repository is the working precedent.

**Write discipline is the real bottleneck.** The value of the graph sits
entirely in the honesty and richness of the write-back, which is the least
rewarding part of the work and the first thing dropped when context runs short.
This is the reason the exit step must not exist. Each probe commits its own
nodes before the next probe starts.

**The `standalone` field cannot be validated for quality.** A script can require
it and can check length. Whether it is genuinely readable without session memory
is judgment. The available mitigation is measurement: have a cold occupant read
old nodes and report which ones it cannot act on, then feed that back into the
protocol.

**Confidence rot.** Evidence retrieved months ago about a moving subject is not
the same evidence today, and a finding resting on it carries unearned
confidence. The `horizon_days` field and the frontier's expired-evidence list
address this only if horizons are set with care at write time, which is another
judgment the validator cannot make.

**Entry cost may exceed re-research cost.** For small or fast-moving questions,
reading a frontier and reconciling old state can cost more than starting cold.
The system needs an honest lower bound below which it should not be used.

**The exit trigger problem.** A skill's description is its only trigger. Entry is
triggerable, because the user says something that starts research. Continuous
write-back has no user utterance to attach to. Two available responses: harness
hooks, or the design already recommended here, where write-back is a part of
every work step and no separate exit exists. The second is preferable because it
depends on nothing outside the skill.

## What this means past a single skill

The question asked what this could mean for agentic research tooling generally.
Four consequences reach further than the skill.

**Research output becomes reviewable.** A finding with provenance edges can be
audited by following its support back to the evidence and the probe that
produced it. Today the equivalent is reading a transcript and trusting a summary.
This converts research from something a reader must believe into something a
reader can check, and that is arguably a larger gain than the persistence the
design was built for.

**"Done" becomes computable.** An objective is complete when every question
blocking it is closed or deferred with a wake condition. A script can answer
that. Very little current agent tooling can answer whether an agent actually
finished, as opposed to stopped.

**Cost accounting becomes possible.** Probe nodes carry cost. The graph is
therefore a ledger, and questions like what a finding cost, or whether the next
probe is worth its price against its estimated information gain, become
answerable. Budget-aware research needs exactly this record.

**Handoff stops requiring conversation.** The property called asynchronous here
is that a second party, model or human, can enter a research state and continue
without talking to the first. That is a stronger claim than background
execution, and it is the one the graph actually delivers.

### The skill and system boundary

A skill is instructions loaded into context. It cannot hold state. The system
this proposal needs has three parts:

1. a store with a closed schema,
2. deterministic scripts for projection and validation,
3. a skill carrying the protocol for entry, work, and continuous write-back.

This repository already demonstrates the split in `beacon`, which keeps the
constraints a writer can act on before writing in the skill body, and moves
everything judgeable only after the text exists into `scripts/lint.py`. The same
line applies here. What the occupant must decide before acting belongs in the
skill. What can only be checked once the graph exists belongs in a script.

## Prior art worth reading before building

The schema question was largely settled decades ago and the maintenance question
was not.

- **IBIS**, Issue-Based Information Systems, from the early 1970s: issues,
  positions, and arguments, connected by support and objection relations. It is
  close to the graph proposed here.
- **Toulmin argument structure**: claim, grounds, warrant, backing, rebuttal.
  A useful check on whether the evidence-to-hypothesis edges carry enough.
- **Dung's abstract argumentation frameworks**: formal treatment of which
  positions survive a set of attack relations, relevant if contradiction handling
  is ever automated.
- **W3C PROV**: an existing vocabulary for provenance, worth borrowing from so
  the metadata does not get reinvented.
- **Zettelkasten and its software descendants**: the clearest record of what
  happens to link-based knowledge graphs maintained by humans over years.

The pattern across IBIS and its descendants is that the structures worked and
the maintenance did not. People would not keep them current, and the ontologies
grew until they stopped being usable.

That history names the bet precisely. An LLM changes the maintenance economics,
because its write cost is near zero and it does not lose interest. Whether it
maintains structure honestly under context pressure is unknown and is the thing
worth testing first.

## Staging

Four stages, each with a result that can be judged on its own.

**Stage 1: store and validator.** Node and edge tables, the closed type
registry, required metadata including `standalone`, and the rule that a deferred
question carries `wake_when`. Success: a hand-built graph of about thirty nodes
validates, and every malformed variant is rejected.

**Stage 2: frontier projection.** The entry read described above, deterministic
and bounded. Success: entry cost stays flat as the graph grows from thirty nodes
to several hundred.

**Stage 3: the protocol skill.** Entry, work, and per-probe write-back, with no
exit step. Success: an occupant given only the frontier produces valid nodes
throughout a session, including for probes that found nothing.

**Stage 4: contradiction and staleness handling.** Surfacing conflicts and
expired load-bearing evidence, and the audit view over a finding's support.
Success: a reader can trace any finding to its evidence without opening a
transcript.

Record decisions and rejected approaches as the stages proceed, per the
repository's working guidance. The reasoning behind the schema will be the part
that is hardest to reconstruct later.

## The measurement that decides this

One test settles whether the system earns its cost.

Take an objective. Run a session cold, with no graph, and record the time and
token cost to reach a specific new finding. Run a second session against the same
objective with a populated graph, and measure the same thing. Re-entry has to
beat cold start by a margin that exceeds the write-back overhead paid to build
the graph.

If re-entry does not beat cold start, the graph is overhead and the honest
result is to stop. Set that threshold before running the test.

A second measurement is worth taking at the same time: how often a cold occupant
re-runs a probe that the graph already records as yielding nothing. That number
is the direct measure of what the negative-result record is worth, and it is the
mechanism most likely to carry the whole benefit.

## Open questions for the owner

These change the design, so they are worth answering before Stage 1.

1. **Scope of a graph.** One graph per objective, one per subject area, or one
   global graph. This determines whether cross-objective evidence reuse is
   possible and how large the frontier projection has to be.
2. **Who else enters.** If a human reads the graph directly, the store should be
   text-first and diffable. If only models enter, the format can be tighter.
3. **Lifetime.** Whether findings expire, and what happens to a graph whose
   objective is closed. An unbounded store eventually needs an archive rule.
4. **Relationship to `mini-mind`.** That project already carries a graph of nodes
   with traversal and evaluation harnesses. Whether this reuses that machinery or
   stays separate is a real fork, and reuse would change Stage 1 substantially.

## A note on the name

`asynch-research` names a mechanism. The capability described is a persistent
research workspace with deferral and re-entry, and a reader meeting the name
alone would reasonably expect background job execution. Per the repository's
skill-writing guidance the description carries the triggering weight, so the
name is a secondary concern. It is worth a second look before publication so the
name does not set the wrong expectation.
