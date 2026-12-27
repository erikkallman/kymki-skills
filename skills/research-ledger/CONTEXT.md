# Asynchronous Research

This context names the concepts used when several agents, working at different
times and never speaking to each other, record small verifiable claims against a
hypothesis.

## Language

**Hypothesis**:
A statement under test. Research exists to support it or break it. Every open
question enters as a Hypothesis, which forces someone to state it falsifiably
first: "which solver is fastest" is not admissible, "solver A beats solver B on
case C" is. A Hypothesis is open, deferred, supported, refuted, or withdrawn.
_Avoid_: theory, objective, goal, question

**Claim**:
One assertion, small enough to stand or fall on its own. It carries a Form, a
Falsifier, Canonical Names, at least one Proof, and at least one Relevance. Its
identity is the hash of its first Phrasing, so two Agents who write the same
sentence write one Claim.
_Avoid_: finding, note, observation, result

**Form**:
What kind of Body a Claim states. The set is closed and adding to it is a
reviewed change. **prose** is one declarative sentence. **quantity** is a value
with a unit and a tolerance. **relation** is an equation or an inequality, with
its symbols declared as Canonical Names.
_Avoid_: type, format, schema

**Body**:
The Claim as stated, in its own notation. The store routes it by Form and never
interprets it.
_Avoid_: content, text, statement text

**Relevance**:
The connection between one Claim and one Hypothesis, in one of three
directions: supports, refutes, neutral. A Relevance belongs to the pair, never
to the Claim, because one fact supports one Hypothesis and refutes another.
Neutral means the Claim bears on the Hypothesis without pushing either way.
_Avoid_: bearing, stance, link, weight, vote

**Phrasing**:
One wording of a Claim, with its author and the reason for it. Phrasings append,
so every earlier wording stays readable. The newest Phrasing is how the Claim
reads today. Rewording a Claim never makes a new Claim.
_Avoid_: revision, edit, version

**Falsifier**:
The observation that would make a Claim or Hypothesis false. Required on both. A
statement with no Falsifier is a note, and notes do not enter the store.
_Avoid_: counterexample, negative test, refutation

**Proof**:
One route by which a Claim can be established. One Claim may carry several
Proofs, and two Proofs of one Claim by different routes are corroboration, not
two Claims. The kinds are closed. **execution** is a command over named
Artifacts, and is the only kind the store runs itself. **derivation** states
premises and steps. **citation** states a source, a quote, and the date it was
read. **measurement** states an instrument reading that cannot be repeated, and
is the weakest kind by design.
_Avoid_: check, evidence, test, verification

**Run**:
One test of one Proof, at one time, with its verdict. A Proof that has never run
supports nothing. Every Run says how its verdict was reached: **executed**, when
the store itself ran the command and holds the exit code, the output hash, the
input Artifact hashes, and an environment fingerprint; or **attested**, when an
Agent judged a Proof that no machine can run, such as a derivation or a
citation. An Agent may never write the verdict of an executed Run.
_Avoid_: check run, attempt, trial, execution

**Lease**:
A time-bounded hold on one Proof, taken so two Agents do not pay for the same
expensive Run at once. A Lease is optional, and a Lease that expires unreleased
is the record that an Agent started work and died.
_Avoid_: lock, claim, reservation, mutex

**Canonical Name**:
The agreed name for an entity or symbol a Claim is about, applied when the Claim
is written. Two Claims about one thing must use one name, or no later query can
connect them. The registry is open: first use registers a name.
_Avoid_: tag, keyword, label, entity

**Merge**:
The record that two Canonical Names meant one thing all along. A Merge names the
alias and the survivor, and it appends like everything else, so the Claims that
used the old name keep their original wording.
_Avoid_: rename, alias, dedupe, correction

**Standalone Restatement**:
One sentence saying what a Claim says, written for a reader with no memory of
the session that wrote it.
_Avoid_: summary, description, abstract

**Artifact**:
A byte string a Claim or a Proof points at. Its identity is the hash of its
bytes, so an Artifact cannot change. A path or a URL says where a copy lives and
is never the identity.
_Avoid_: dataset, file, feature, blob

**Agent**:
A party that writes Claims and performs Runs. Agents work at different times and
never speak to each other. Whatever an Agent did not write down did not happen.
_Avoid_: occupant, worker, user, session

**Stale**:
The state of a Run whose verdict no longer applies. An executed Run goes stale
when an input Artifact or the environment fingerprint stops matching. A citation
Run goes stale after the horizon its author set. A derivation Run goes stale
when a premise Claim is retracted, is superseded, or has no fresh passing Run. A
measurement never repeats, so it ages by date and says so.
_Avoid_: expired, outdated, invalid

**Dependent**:
A Claim that rests on another Claim, an Artifact, a file or a cited source. It is
direct when one of its Proofs uses that thing, and indirect when it rests on
another dependent.
_Avoid_: child, consumer, downstream claim

**Broken**:
The state of a Claim whose Proof used to pass and now fails. A Broken Claim is
never retracted by the store. It appears in the entry view so that an Agent
decides, because a flaky test must not be able to delete a finding quietly.
_Avoid_: failing, regressed, disproved

**Retraction**:
The record that a Claim should no longer be relied on. It must cite one of three
things: a failing Run, a contradicting Claim, or a plain statement that the
author withdraws it. An unexplained Retraction erases the record this store
exists to keep.
_Avoid_: deletion, revocation, rollback

**Wake Condition**:
What has to become true for a deferred Hypothesis to be worth picking up again,
together with a cheap way to test it. A deferral without one is abandonment with
better manners, so the store refuses it.
_Avoid_: trigger, reminder, follow-up

**Overview**:
What an Agent reads first: every Hypothesis once, under what it needs next. It
runs no command.
_Avoid_: list, index, dashboard

**Dossier**:
What `show` returns for one Hypothesis. It is capped section by section, so the
cost of reading it stays flat however large the store grows.
_Avoid_: summary, report, dashboard, frontier

**Grade**:
How strongly a Claim stands: the strongest Proof kind holding a fresh passing
Run, how many distinct Agents hold one, and how many distinct Proof kinds hold
one. It is three facts and never one score, because a score hides which of the
three is missing.
_Avoid_: score, confidence, rating, weight

**Contradiction**:
Two Claims that cannot both be true. An Agent declares one, and the store keeps
it as a fact. The store separately computes *candidates* from quantity Claims
that share Canonical Names and have disjoint tolerances, and never records a
candidate as a fact. Two Claims pulling opposite ways on one Hypothesis are not
a Contradiction; that is ordinary research.
_Avoid_: conflict, disagreement, inconsistency

**Readback**:
The record that an Agent met a Claim in a Dossier and either could or could not
act on it without asking anyone. Readbacks are how wording is judged here: a
Claim that several Agents could not act on needs a new Phrasing. No word list
decides this, because a list guesses at confusion before any reader is confused.
_Avoid_: review, rating, lint, feedback

## Flagged ambiguities

**Check** and **Evidence** belong to `skills/rust-implementation/CONTEXT.md`,
where a Check is one review of a proposed code change and Evidence binds to a
worker snapshot. This context means neither. Resolution: say **Proof** for the
route and **Run** for the execution, and never say Check or Evidence here.

**Feature store** was the first word for what is now an **Artifact** store. It
is wrong here: a feature store serves point-in-time correct features to models,
and nothing in this context serves anything. A content hash already fixes a
point in time. Resolution: say Artifact, never feature.

## Example dialogue

> **Dev**: You want to record that the solver converges. Is that a Claim?
>
> **Researcher**: Not as stated. It has no Falsifier. Say it as "the solver
> reaches residual below 1e-8 within 200 iterations on the Hilbert-12 case."
> That one is false the moment it takes 201.
>
> **Dev**: And the Proof is the run that showed it?
>
> **Researcher**: The Proof is the route: this command, on this input, and what
> counts as passing. The Run is Tuesday's execution of that route, which passed.
> Someone else running it in March is a second Run of the same Proof.
>
> **Dev**: What if they instead prove it from the condition number, on paper?
>
> **Researcher**: Different route, so a second Proof on the same Claim. Two
> Proofs, two Forms of argument, one statement. That is corroboration, and it is
> why the Claim and the Proof are not one record.
