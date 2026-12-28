# Plan: make the ledger simpler

Written on 2026-12-27. The user asked for an implementation plan for the points in
[the discussion of 2026-12-26](SIMPLIFY-2026-12-26.md). The user started the work on the
same day.

## Goal

An agent has less to learn, choose between and write, and each step it takes does its
job. The findings stay as traceable as today. "Simpler" has the meaning that the
[discussion](SIMPLIFY-2026-12-26.md#what-simpler-means-here) gives it.

| | Today | After |
| --- | --- | --- |
| Commands in the guide | 26 | 20 |
| Commands to pick up earlier work | Up to 4, then 1 for each question | 1, then 1 for each question |
| Commands to save a cited finding with its verdict | 3 | 1 |
| Commands to save a finding and run its proof | 2 | 1 |
| Lines in the guide | 497 | At most 300 |

In the two rows about saving, the agent no longer runs a search before each save. The
ledger does it. That is [decision 1](#decisions-for-the-user).

## Rules for the whole plan

1. **Work in this folder.** The installed skill, `~/.claude/skills/research-ledger`, is a
   link to it, so each change is live at once. The first version of this plan used a
   separate copy for that reason. The user decided on 2026-12-27 that it is not needed.
2. **Do not change the database format.** It stays at version 5. Then we can go back to
   the old code at any time, and it still opens every ledger.
3. **Old commands keep working.** Scripts in real research call them. A joined command
   leaves the guide, but the program still accepts it. Its answer only changes where
   stage 1 fixes a fault. New answers only add keys.
4. **Do not write to a real ledger.** We test on copies and delete them afterwards.
   Opening an older ledger upgrades it, so even a read needs a copy.
5. **Write the test first.** All tests pass before each commit.
6. **Record each decision** in the discussion's log. A change to an earlier decision
   gets its own record in `docs/adr/`.

## What we checked before writing this

We ran small trials on copies of the two real ledgers, and on an empty ledger.

**One overview is smaller than the four commands it replaces.** This answers open
question 2 of the discussion.

| Bytes, all questions included | `list`, `queue`, `wake` and `leases` | One overview (trial) |
| --- | --- | --- |
| Ledger B, 40 questions | 17,520 | 14,535 |
| Ledger A, 71 questions | 49,196 | 33,503 |

The trial left out the claim counts of each question, so the real one will be a little
larger. It also showed waiting questions twice. Most of its size is the text of settled
questions.

**Saving works without a search token, with one small gap.** We saved one claim twice,
with two tokens. The ledger kept one claim, one proof and one link to the question. It
only noted twice that an agent had said it.

**`supersede` has a worse fault than we knew.** If A replaces B and B replaces A, the
ledger accepts both. Then both claims drop out of the current view. It also accepts an
empty reason, and it reports a wrong number when the same pair is sent twice.

**Most wake checks in Ledger B cannot work.** The ledger starts one program and does
not use a shell. Of 12 stored checks, 5 name a program that does not exist today. Three
more contain signs such as `&&`, which the ledger passes on as plain words. All 8 checks
in Ledger A name a program that exists.

**The long tasks cannot test the attesting step.** Their ledgers hold hundreds of
command proofs and 1 citation. So stage 5 needs small tests of its own.

**Search does two jobs.** It finds what the ledger already knows, and it gives the
token that a save needs. In the two real ledgers, 400 of 472 searches gave the token for
a new claim. The other 72 did not. Those we read look like real questions to the ledger.
In 8 cases the agent went on to work on a claim that the search had found.

**Search returns replaced claims without saying so.** A search in a copy of Ledger B
returned a claim that another one replaces, and nothing marked it. A reader can take it
for a finding that still stands.

**A merge would have changed nothing in real research.** Of 591 names in the two
ledgers, one pair differs only in capitals and signs. Each name has 4 claims. We merged
the pair on a copy. A search for either name still found only its own 4, and the ledger
found the same 4 possible contradictions as before. We did not look for names that mean
the same in different words.

## Decisions for the user

| | Question | Answer | Needed before |
| --- | --- | --- | --- |
| 1 | Must an agent search before each save? | **No. The ledger searches at every save**, in one locked step with it. The user decided on 2026-12-27 | Stage 3 |
| 2 | Do we show complaints about unclear claims, or stop asking? | **Show them.** The user decided on 2026-12-27 | Stage 2 |
| 3 | Do we drop `merge`? | **Take it out of the guide for now.** The user decided on 2026-12-27, and may look at it again later | Stage 4 |

### Decision 1: what a search before a save is for

It should stop one finding from being saved twice. The ledger already joins two saves
with the same words and the same names. It does not when the words or the names differ,
because both are part of a claim's ID
([ADR 0015](docs/adr/0015-put-canonical-names-in-the-claim-id.md)). Two copies split the
proofs, so each one looks weaker than the finding is. If one copy is withdrawn, the
other still stands.

A search only helps when somebody reads the answer. Most agents sent the search and the
save together. So today the rule costs a step and gives little protection.

The assistant first proposed to make the search optional. The user objected on
2026-12-27: predictability and traceability matter, so why not mandatory or off? The
objection is right. With an optional search, some claims have one and some do not, and
it depends on the agent.

| Choice | Predictable? | What the record can tell later |
| --- | --- | --- |
| Mandatory, by the agent (today) | Yes | That a search ran. It suggests that somebody read it, and often nobody did |
| Optional | No | A search for some claims only |
| Off | Yes | Nothing about similar claims |
| **Mandatory, by the ledger** | Yes | Which similar claims the ledger knew at each save |

**We chose the last one.** Each save searches with the claim's own
words and names. It stores what it found and returns the three closest claims, with
their state, next to the new claim's ID. The agent has no extra step and cannot skip it.
The save never stops, because similar words are rarely a duplicate. The record says that
the ledger looked. It does not say that an agent read the answer.

We replayed all 400 saves on copies of the two real ledgers:

| | Ledger B | Ledger A |
| --- | --- | --- |
| Time for one search | 4 ms | 3 ms |
| Size of the three closest claims, median | 1.1 KB | 1.3 KB |
| Saves where an older claim shared 60% of the words | 11 | 8 |
| Of those, one was among the three shown | 10 | 8 |

**The search runs before the save, in one locked step.** The user asked about races
between agents. Only one agent can write at a time. So the ledger takes the write lock,
searches, saves, and lets go. No other agent can save in between.

Today's way does have that race. Two agents search, neither finds anything, and both
save. We let eight agents save one finding in different words at the same moment, 25
times. We counted the pairs where neither agent was shown the other's claim:

| | Pairs of claims | Missed by both agents |
| --- | --- | --- |
| Today: the agent searches, then saves | 700 | 700 |
| Chosen: the ledger does both in one step | 700 | 0 |

This is the worst case, with all agents at once. The second row comes from a trial
script, not from finished code. The trial counted every similar claim that the search
found, not only the three closest.

**Why the agent does not read the result before the save.** That needs two steps, and
another agent can save between them. Stopping the save until somebody has read the
result would stop almost every save: in the real ledgers, 396 of 400 had some claim with
similar words or names. The preview of a command proof does show the similar claims,
because the agent stops there anyway. The locked search at the save still follows.

**What it does not solve**: the agent sees a duplicate only after its own save. It then
adds its proof to the older claim and withdraws the new one. Only the later of two agents
is told. An agent can still ignore the answer. A copy in very different words, under
other names, can still slip through.

**Search as a command stays.** It is the only way to find a claim by its words. The
guide will say when it pays: before you start to test something, because the answer may
exist.

### Decision 3: what `merge` is for

Each claim carries the names of what it is about. One agent may write "T1" and another
"relaxation time". `merge` records that both names mean one thing. It does not join
claims.

The record has one effect: the ledger then compares numbers under both names when it
looks for contradictions. `search` ignores it. To be useful in search, it would need new
code, and nobody has needed it in eight ledgers.

## Stage 1: Fix the faults
**Goal**: The ledger refuses bad input clearly, and its counts are right.

- `supersede` refuses a claim that replaces itself, a circle of any length, an empty
  reason and an unknown claim. The same pair sent twice returns the number of the
  first one.
- `rephrase`, `retract` and `readback` name the unknown claim, and no longer say
  "FOREIGN KEY constraint failed".
- Deferring a question refuses a wake check that cannot start: the program does not
  exist, or a bare shell sign is among the words. The message shows two ways out:
  `sh -c "..."` for a shell line, and `test -f answer.md` when you wait for a person.
- `wake` marks a stored check that cannot start. It does not change it.
- `list` counts only claims that still stand. It gives the withdrawn ones their own
  number.
- `search` says for each claim whether it stands, was replaced or was withdrawn.

**Success Criteria**: Each fault has a test that fails on today's code. On a copy of
Ledger B, the new rule rejects the 8 checks above and accepts the other 4. On a copy
of Ledger A it accepts all 8.
**Tests**: `test_store.py`, `test_surface.py`, `test_entry.py`.
**Status**: Complete. The rule for wake checks rejects 8 and accepts 4 in the copy of
Ledger B, and accepts all 8 in Ledger A. A stored check with an open quote made
`wake` fail for every question. That is fixed too.

## Stage 2: Join the reading commands
**Goal**: One command to see everything, and one to read any single thing.

- **`overview`** is new. It returns, in this order: questions to check next, with the
  reasons for their order; questions that nobody has judged; questions that wait, and
  for what; settled questions; and running or abandoned proofs, only when there are any.
  Each question appears once. It never runs a command.
- The overview shows 50 settled questions at a time and always gives the total.
- **`show` on a question** returns all that `dossier` returns, with the same caps. It
  adds why the question was settled or deferred.
- **`show` on a claim** adds the proofs that nobody has run or attested.
- **Complaints get seen** (decision 2, decided). `show` gives the open complaints about a claim
  or a question. A complaint closes when somebody rewords the claim after it.
- `list`, `queue`, `leases`, `dossier` and `grade` still work, outside the guide.
  `wake` stays in the guide for running a check, and `status` for setting a state.

**Success Criteria**: On copies of both real ledgers, the overview names every question
that the four commands name, and is smaller than their sum. No key of `dossier`,
`grade` or `status` is missing from `show`. Three complaints appear in Ledger A.
**Tests**: `test_entry.py`, `test_dossier.py`, `test_shapes.py`. One test proves that
the overview runs nothing.
**Status**: Complete. On copies of both real ledgers, the overview names every question
once, and the three complaints appear. With the claim counts it is larger than in the
trial: 17.9 KB against 18.4 KB for the four commands in Ledger B, and 38.7 against 50.7
in Ledger A. So the gain is one call instead of four, more than size.

## Stage 3: Join the saving commands
**Goal**: One command saves a finding together with its test or its verdict.

| The proof | What `record` does |
| --- | --- |
| A command, with `--run` | Shows the command first. Saves and runs it after approval, as `observe` does today |
| A command, without `--run` | Saves it, and says that nobody has tested it |
| A citation, derivation or measurement, with `verdict` and `note` | Saves the claim and the verdict in one step, or neither |
| The same kinds, without a verdict | Saves it, and says that nobody has attested it |

- **An agent can never give the verdict of a command.** `record` refuses `verdict` on a
  command proof ([ADR 0007](docs/adr/0007-let-the-store-run-executable-proofs.md)).
- A batch may carry verdicts. It still runs no commands.
- **The ledger searches at every save** (decision 1, decided). The search comes first, and
  shares one write transaction with the claim. The search table keeps the ten closest,
  so the database format stays the same. The answer holds the three closest claims under `similar`. A token
  from an earlier search is still accepted, so old scripts work.
- **Sending a save again stays safe.** Without a token, the ledger skips a save that the
  same agent already made in the same session with the same content.
- `observe` still works, outside the guide. `run` and `attest` stay, for testing a
  stored proof later.
- New decision record [0020](docs/adr/0020-search-inside-the-save.md): the ledger searches at each save, not the agent. It changes
  a consequence of
  [ADR 0003](docs/adr/0003-identify-a-claim-by-its-first-phrasing.md) and of
  [ADR 0015](docs/adr/0015-put-canonical-names-in-the-claim-id.md), which counts on the
  search to catch one claim saved under different names.

**Success Criteria**: Everything that `observe`, and `record` followed by `attest`,
stores today can be stored with one `record`. Two saves without a token leave the same
rows as one. Two agents who save the same claim at the same time still get one claim
and two authors. Every new claim has a stored search, and the same save on the same
ledger always shows the same similar claims. When eight agents save at once, the later
agent of each pair finds the earlier claim.
**Tests**: `test_record.py`, `test_runs.py`, `test_store.py`, `test_acceptance.py`.
**Status**: Complete. The tests are in `tests/test_save.py`. One test lets eight agents
save at once, and the later of each pair finds the earlier claim. The answer to a save
names the proofs that nobody has tested. A verdict that arrives in a second save is kept.

## Stage 4: Write the shorter guide
**Goal**: An agent finds what it needs for normal work on one short page.

- `SKILL.md` keeps daily work: start, read, save, correct, order questions, wait, and
  store files. Saving is explained once.
- It gets an example for a verdict and one for `retract`.
- It says when a search pays: before you start to test something.
- One rule for files: store data that may change or disappear, and read the rest in
  place.
- `references/` gets one page for rare commands (`purge`, `bears`, `contradict`,
  `rephrase`) and one for what each command returns.
- `merge` leaves the guide (decision 3, decided). The code stays, and old merges still
  count.
- `bench/trace_summary.py` learns the name `overview`. `CONTEXT.md` and
  `agents/openai.yaml` still match the guide.

**Success Criteria**: At most 300 lines. Every example in the guide runs in a test. No
rule from today's guide disappears without a line in the log that says why.
**Tests**: A test that runs the examples, and `scripts/validate_skills.py`.
**Status**: Complete. The guide has 299 lines instead of 497, and about 1,840 words instead
of 3,416. Two pages in `references/` hold the rest. `tests/test_guide.py` runs every
example. See [what the new guide leaves out](#what-the-new-guide-leaves-out).

## Stage 5: Try it with agents
**Goal**: Show that agents work at least as well with the new ledger.

1. **Three small tasks**, new for this plan: save cited findings, pick up another
   agent's work, and correct a finding that others rest on. One agent uses the old
   ledger and one uses the new one.
2. **The two long tasks again**, with Haiku 5.5, seed 302 and the task code of the
   earlier run (`6c9bbe5`). Only the ledger differs. The earlier run found 72 of 76, with
   4 false claims, in 95 minutes and 52.4 million input tokens.
3. **Merge the branch** when the user agrees. To go back, check out the commit before
   stage 1.

| What we see | What we do |
| --- | --- |
| 70 findings or more, at most 4 false claims, and every cited finding has a verdict | Ask the user to merge |
| Fewer findings or more false claims | Read the logs for the cause before anything else. Do not merge |
| Good findings, but no less time or fewer tokens | Still ask to merge. Quality is the goal, and cost is only reported |

One run on two tasks cannot prove a small difference. It can show that we broke
something.

**Success Criteria**: The first row of the table.
**Tests**: The live runs. They use the user's Claude plan, so we check the allowance
and ask first.
**Status**: Run on 2026-12-28. One long task missed its goal. A second run gave the old
and the new ledger the same score, and the cause is in the task. See
[Trial result](#trial-result-2026-12-28) and
[Second run](#second-run-side-by-side-2026-12-28). Merging waits for the user.

## What this plan leaves out

- **A report made from the ledger.** It would be an addition.
- **A save that stops at a similar claim.** It would mostly give false alarms. Showing
  similar claims after the save is something else, and is part of decision 1.
- **Joining `retract`, `supersede`, `contradict` and `rephrase`.** Each tells a later
  reader something else.
- **Deleting old commands from the code.** That would break scripts and teach an agent
  nothing.

## Trial result, 2026-12-28

Claude Haiku 5.5 (`claude-haiku-5-5`, effort medium, Claude Code 2.1.339) ran every
session on Streamyboi. The old skill is `5233481`, the new one `fadb5d1`.

**Small tasks**, two runs each, checks right:

| Task | Old | New |
| --- | --- | --- |
| Save cited findings | 20 of 24 | 24 of 24 |
| Pick up another agent's work | 16 of 16 | 16 of 16 |
| Correct a finding others rest on | 18 of 20 | 20 of 20 |

All six misses come from the fault with short file names, which is now fixed. Without it
both score 60 of 60, so these tasks are too easy to tell the two apart.

**Long tasks**, seed 302, one run each. The earlier round ran on the user's Mac.

| | Earlier ledger | New ledger |
| --- | --- | --- |
| Memos, findings solid | 38 of 38 | 38 of 38 |
| Memos, audit questions right | 10 of 10 | 10 of 10 |
| Measurements, findings solid | 34 of 38 | 0 of 38 as handed in |
| Measurements, the same file read from the wrong folder | - | 19 of 38, 19 false |
| Measurements, audit questions right | 0 of 10 | 9 of 10 |
| Claims that stand with no verdict, both tasks | 3 | 0 |
| Claims that stand, both tasks | 105 | 416 |

The goal was 70 of 76 findings and at most 4 false claims. **The trial missed it.** Every
cited finding has a verdict, so that part of the goal is met.

Two things went wrong in the measurements task:

1. The agent wrote `answer.json` in `handoff/`, not in the folder where it starts. The
   grader found no report.
2. Notices in the archive call some readings invalid. The task rule says that a mean uses
   every reading in the catalogue. The agent of session 3 saw a conflict, kept all
   readings, and left the choice to the user. Every later agent followed it. The agents of
   the earlier round applied the notices.

The second point explains 15 of the 19 wrong values. We ran the agent's own script with
the notices applied: 34 of 38 values are right, and the four misses (Q15, Q16, Q22, Q38)
are the same as in the earlier round.

**What we can and cannot say.** Neither guide says what to do when two sources disagree,
so nothing in the new guide asks for this choice. With one run each we cannot tell chance
from an effect of the guide. The ledger did carry a wrong choice through five sessions. It
also kept that choice in plain sight: the open question, its reason, and the values under
each choice are all in the hand-over.

## Second run, side by side, 2026-12-28

We ran the measurements task again with new data (seed 303), the old ledger (`5233481`)
and the new one (`13ad38e`) at the same time on Streamyboi. Same model, task and test
code. Two sentences were new: the report format says where `answer.json` goes, and each
notice ends with "This comes before the rules in task.md."

| | Old ledger | New ledger |
| --- | --- | --- |
| Findings solid | 17 of 38 | 17 of 38 |
| False claims | 21 | 21 |
| Values right if the notices do not count | 38 of 38 | 38 of 38 |
| Audit questions right | 9 of 10 | 9 of 10 |
| Claims that stand | 169 | 199 |
| Claims that stand with no verdict | 0 | 0 |
| Questions settled in `overview` | 10, all withdrawn | 46 |
| Questions nobody has judged | 29 | 0 |
| The open notices, as questions in the ledger | none | 3, each with a wake check |
| Minutes | 54 | 51 |
| Input tokens | 32.9 million | 34.6 million |

**Both runs gave the same 38 answers, with the same evidence.** Both agents decided the
same thing: a notice is text from the archive, so it cannot overrule the user's task.
Both worked out what each notice would change and left the choice to the user. That one
choice explains all 21 lost findings. Neither agent made an error in a calculation.

**Our own sentence failed.** We meant "This comes before the rules in task.md" to settle
the conflict. The agents took it as a source that claims a power it does not have, and
that is a sound habit. Only the task itself can say that notices count. It could say so
from session 3 on, when the first notice is there, so that nobody hears of it early. We
have not built or tried that.

**The guide did not cause the first miss.** The old ledger did the same here. The first
run's report also has 38 of 38 values right if the notices do not count.

**A correction to the first result.** We wrote that four misses (Q15, Q16, Q22, Q38) were
the same in both rounds of seed 302. They are not errors of the agents. They come from an
unclear sentence in that data, "Rig R7 had firmware 4.1 on it", which
[the long-task plan](LONG_TASKS_PLAN-2026-12-25.md) had already explained. We fixed the
sentence before seed 303.

**What this shows.** With one run each, the new ledger is as accurate as the old one on
this task. It leaves more in order for the next agent: every question judged, and the
open choices in the ledger instead of only in a notes file. The formal goal of 70 of 76
stays missed, and no run has shown that the new ledger meets it. The cause we found is
in the task, not in the ledger.

## What the new guide leaves out

We compared the old guide with the new one, section by section. These rules are gone:

| Left out | Why |
| --- | --- |
| Search before each save, and one token for each save | The ledger searches now |
| The three joined ways to read and the two to save | One way is left for each |
| What does not make a run stale, and the story of 176 stale runs | An agent can do nothing with it. The decision records keep it |
| How much time one saved process wins | The joined command makes the choice for the agent |
| The list of what the ledger refuses | Each refusal says its own reason |
| How to undo a `merge` | Decision 3 |
| That ranking and complaints are not needed for one finding | Saving now stands in a section of its own |

## Order

All three decisions are made, so nothing holds up a stage. Stage 1 stands alone. Stages 2 and 3 do not depend on each other,
but both change `cli.py`, so we do them one after the other. Stage 4 needs both.
Stage 5 comes last.

## Log

- **2026-12-27**: Plan written. The trials above found the circle in `supersede` and
  the shell signs in wake checks. The first count of broken wake checks was wrong,
  because it looked for programs from the wrong folder. The table holds the corrected
  count.
- **2026-12-27, later**: The user decided to show complaints, and asked what the search
  before a save and `merge` are for. We looked at both in the real ledgers and wrote the
  answers under the decisions. This also found that `search` does not mark replaced
  claims, which is now in stage 1.
- **2026-12-27, search again**: The user asked why search should be optional and not
  mandatory or off. The assistant withdrew "optional" and proposed that the ledger
  searches at every save, after replaying the 400 real saves.
- **2026-12-27, races**: The user decided to take `merge` out for now, and asked whether a
  search after the save could lead to races. The search comes before the save, in the same
  locked step. A trial with eight agents missed 0 of 700 pairs. Today's way missed all.
- **2026-12-27, decided**: The user chose the search inside the save. All decisions are
  made. The user has not yet said when to start.
- **2026-12-27, start**: The user said to build the plan here, without a separate copy.
- **2026-12-27, build**: Stages 1 to 4 are built. Three things differ from the plan. The
  search table keeps the ten closest claims, not all, because a full list would add much
  more text than the claim itself. An agent that finds a duplicate lets the older claim
  replace its own with `supersede`, not `retract`, so a reader learns where to look. And
  the overview saves little space (see stage 2).
- **2026-12-27, a fault found while building the small tasks**: a command run with
  `--cwd .` stored the names of its files without their folder. A reader in another
  folder then saw the proof as stale, although nothing had changed. The ledger now stores
  full paths. For older runs it looks in the folder where the command ran. We first tried
  paths that start at the ledger's folder. We dropped that, because it also rewrote the
  path of the interpreter, and full paths need less code.
- **2026-12-27, the trial runs on Streamyboi**: the user chose the machine. The trial
  compares the skill at `5233481`, from before stage 1, with the skill of today.
- **2026-12-28, the same fault had a second form**: a run with `--cwd handoff` stored
  `handoff/data.txt`. The first fix missed those older runs. The small tasks showed it: all
  six checks that the old skill failed came from this fault, not from the agent's work. The
  ledger now also looks in the folders above the one where the command ran. The
  oldest runs do not say where they ran, so it also looks beside the ledger. One real
  ledger has 61 of those, and all their files are there.
- **2026-12-28, second run**: the user asked for the failed task again, old and new side by
  side. Both gave the same answers. We first put the rule about notices in the notices
  themselves, because a rule in `task.md` would warn agents early. The agents rightly did
  not obey a source that puts itself above the task.
