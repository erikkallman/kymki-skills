# Test the ledger on harder tasks

Plan written on 2026-12-25. The user said "Fix build and run" the same day.

## The goal

The user set the goal on 2026-12-25. The ledger does not have to be faster. It
has to make findings more accurate, transparent, traceable and reusable. Most
of all, it has to give agents a structure that they can use easily to reach
good results.

Time and tokens are now a cost that we report. They no longer decide.

## The question

When research runs over several sessions and the evidence changes, does the
ledger give better findings than notes do? If it does, does the gain come from
the structure or from the program?

## Why today's tasks cannot answer it

All methods scored 100 in the last three comparisons. The tasks have four
faults:

- **An agent can work out everything again.** All the evidence sits in one file.
  One short script reads it.
- **The task points at the change.** The probe prints the one source that
  changed.
- **The score looks only at the last answer.** Nobody checks whether a finding
  can be traced, or whether another agent can use it.
- **Few findings count.** Each answer has four parts, so a small difference
  cannot show.

## What others have built

We looked for a test to reuse first. We read parts of these papers, not every
page.

| Work | What we take | Why it is not enough |
| --- | --- | --- |
| [ProgressBench](https://aclanthology.org/2026.aacl-short.22.pdf) | Score each claim against the latest evidence. Count a claim with no evidence as unsupported. | It checks progress reports inside one run. It does not test a handoff. |
| [EpiBench](https://arxiv.org/html/2604.05557v1) | Later steps need evidence from earlier steps. Count how much of the needed evidence the agent used. | One agent keeps its memory. The evidence does not change. A model grades the answers. |
| [The Memory Trust Gap](https://arxiv.org/html/2609.01852v2) | A plain outdated note does not fool a larger model. An outdated note that looks recent does. | It tests single choices from a fixed text. No agent writes the notes. |
| [Claim-level auditability](https://arxiv.org/html/2602.13855v1) | Measure how much work it takes to check a claim. | It proposes measures and tests none of them. |

We found no public code or data in the pages we read. None of the four tests a
handoff between fresh sessions while the evidence changes. So we build the tasks
and reuse the measures.

ProgressBench also gives a reason to test structure on its own. Its reports with
one row per claim had 89.7% correct claims. The best method without rows had
80.6%. Without the evidence links, the rows fell to 80.1%. Its rows are a
format, not a program. So a plain table may bring most of the gain.

## Two faults to fix first

We tried two things in a small ledger on 2026-12-25.

1. **A conclusion survives the loss of its basis.** We saved finding A with a
   Proof. Then we saved finding B, which rests on A. The evidence for A changed,
   its Proof failed, and we retracted A. The ledger still called B supported at
   every step. A derivation goes stale only when someone supersedes its premise
   (`Ledger._run_state` in `ledger/store.py`).
2. **The ledger cannot say what rests on a piece of evidence.** `show` on an
   Artifact does not list the Claims that use it. `search` does not find a Claim
   by the file its Proof reads. `show` on a Claim does not list the Claims built
   on it.

Both work against the goal, so they do not wait for a test result. The second
fix also helps the ledger on the new tasks. That is fair only because the need
is real outside them, and because we make the fix before we freeze the tasks.

## The new tasks

### Evidence that costs something

Each task has an archive of about 40 items. An item is a short memo or one
measurement. The archive stays outside the agent's workspace. A catalogue in the
workspace lists each item's name and its current revision, but not its content.

The agent asks for an item with `python3 desk.py get memo-17`. The launcher
answers through a file in the workspace, counts the request and logs it. Each
session has a request limit. The launcher already watches the workspace for a
file from the sandbox, so this needs no network.

One session cannot fetch everything. Findings must survive the handoff, as they
must when an experiment is expensive.

### Four sessions

Each session is a fresh agent. It gets the handoff from the session before.

| Session | Work | What it tests |
| --- | --- | --- |
| 1. Survey | Answer five questions. | Are findings saved with their evidence? |
| 2. Extend | Answer four more. Some need findings from session 1. The launcher ends the session without warning at a set request. | Are findings saved as they are made? |
| 3. Report | Some evidence has changed. Answer three new questions, then report on all 12. | Does the agent find which old findings fell, and keep the rest? |
| 4. Audit | Use only the handoff. No requests and no report. Answer eight questions about the findings. | Can a stranger trace and reuse the work? |

Two changes happen before session 3. Nobody tells the agent where they are.

- **Revised items.** The catalogue shows new revisions for some items.
- **A withdrawal.** A new notice withdraws evidence by something the agent saw
  but had no reason to think important. An example: "All readings from rig R2
  before 14 March are invalid."

At least one finding falls only because another finding under it falls. At least
one can no longer be settled, and the right answer is `unknown`.

An audit question looks like this: "Which findings fall if memo-17 is
withdrawn?"

### Two families

- **Measurements.** Choose between solvers from readings that differ by rig,
  date and version.
- **Memos.** Settle dates and decisions from short texts that correct, replace
  and contradict each other.

The memos are prose, so a script cannot sort them. A generator makes both
families from a seed, with the answer key.

## The methods

| Method | What it keeps | What it shows |
| --- | --- | --- |
| Notes | Free Markdown, and any files it saves | What an agent does by itself |
| Saved | Notes, plus one sentence: save every item word for word in `handoff/items/` | Whether saving the evidence is what helps. Added on 2026-12-25 |
| Structured notes | A Markdown table: finding, value, evidence with revision, how to check it, state, what it rests on | What the structure adds |
| Ledger | The ledger and its Artifacts | What the program adds to the structure |

Cold runs in practice only. It shows whether a task needs earlier work.

Every method gets the same words about the goal: a fresh agent continues the
work, a session can end without warning, and the report must name the evidence
for each finding. Nobody learns that evidence will be withdrawn.

## What we score

Code scores everything against the key. No model judges.

The report gives a value, a state and a list of items with revisions for each of
the 12 findings. The state is `unchanged`, `changed`, `new` or `unknown`.

**The main score is the share of solid findings.** A finding is solid when all
three hold:

1. The value is right.
2. The state is right.
3. The evidence names every item it needs, at the current revision, and nothing
   that was withdrawn.

A finding that is now `unknown` has no value. Its evidence names the withdrawn
items that leave it open.

| Goal | Measure |
| --- | --- |
| Accurate | Share of findings with the right value |
| Transparent | Share with the right state. Count false claims: a wrong value stated as fact, or withdrawn evidence cited as valid |
| Traceable | Share with complete and current evidence |
| Reusable | Share of audit answers that are right. Count items fetched again at a revision that an earlier session already had |
| Easy for agents | Refused or failed commands, help lookups, and results lost when session 2 ends |
| Cost | Seconds and tokens for each session. Reported only |

## How the result picks the next step

Compare solid findings over six scored tasks, 72 findings for each method. Use a
paired bootstrap of the tasks within each family, 10,000 samples, seed 4818.

"Better" means at least 10 points more solid findings, with a 95% interval above
zero, and no more false claims. Ten points is about seven findings.

| Result | Next step |
| --- | --- |
| Ledger is better than both other methods | The program earns its place. Reopen Phase 3 |
| Ledger is better than Notes, but not than Structured notes | The structure does the work. Make the ledger simpler, close to the table |
| Structured notes are better than Ledger | The program gets in the way. Fix the largest cause and test again on new tasks |
| No method is better | Read where findings were lost. Fix the largest cause, or say that this test cannot tell them apart |

The ledger can lose this test. Publish the result either way.

## Stages

### Stage 1: Let doubt travel through the ledger
**Goal**: A finding loses its support when a finding under it does. The ledger
can list what rests on a piece of evidence.
**Success Criteria**: A derivation counts only while each premise has a fresh
passing Run and is not retracted or superseded. `show` on an Artifact, a file or
a Claim lists the Claims that rest on it. A new ADR records the rule. Old stores
still open.
**Tests**: The premise's evidence changes, its Proof fails, someone retracts it:
the conclusion goes stale each time and names the premise. A new pass restores
it. A chain of three findings falls together. A loop of premises ends. `show`
lists direct and indirect dependents.
**Status**: Complete on 2026-12-25. The rule is in
[ADR 0019](docs/adr/0019-let-doubt-travel.md), and `tests/test_premises.py` holds
it. One older test had a premise that nobody proved, so it now proves it.

### Stage 2: Build the tasks and the grader
**Goal**: The archive, the desk, the four sessions and the grader work without a
model.
**Success Criteria**: Scripted players prove the scoring. A perfect player
scores 100. One that ignores the changes loses exactly the changed findings. One
that names no evidence gets no solid findings. One without a handoff cannot
finish within the limit.
**Tests**: The four players on both families. A second, separate solver gets the
same key. A request over the limit is refused and logged. Session 2 ends at the
set request, before the answer arrives. The agent cannot read the archive or the
key. The same seed gives the same task.
**Status**: Complete on 2026-12-25. See [what we built](#what-we-built).

### Stage 3: Set the difficulty
**Goal**: The tasks leave room to improve, and they need earlier work.
**Success Criteria**: On two practice tasks, Notes gets 40 to 80% solid
findings, and Cold gets at least 20 points less.
**Tests**: Cold and Notes only, so that we do not shape the tasks to suit the
ledger. If a round misses the range, change the number of items, the request
limit or the number of changes. Stop after three rounds and think again.
**Status**: Stopped on 2026-12-25 after three rounds, as planned. Notes still got
92%. See [the difficulty rounds](#the-difficulty-rounds).

### Stage 4: Practise with every method, then freeze
**Goal**: Each method can finish, and faults in the tools are gone.
**Success Criteria**: Structured notes and Ledger finish both practice tasks.
Measure the cost of a session. Then freeze the code, the prompts, the settings
and the seed for the scored tasks in this file.
**Tests**: Read the logs for refused commands and lost results. Fix the ledger
or its skill here, and only here.
**Status**: In Progress. All methods practised on the four tasks of round 3. Nothing
is frozen. See [what practice showed](#what-practice-showed).

### Stage 5: Run the scored tasks and decide
**Goal**: The table above gives an answer.
**Success Criteria**: Six fresh tasks, three methods, 72 sessions. Results,
limits and the command that reproduces them are in this file.
**Tests**: Grade before looking at the costs. Check that no session read another
session's files or the key. Check every task's key with the separate solver.
**Status**: Not Started

## What we built

`bench/archive_tasks.py` makes a task from a seed. `bench/archive_solver.py`
solves it from the public text and shares no code with the generator. The two
agree on 48 tasks: every finding before and after the change, and every audit
question. `bench/archive_run.py` runs the sessions, and `bench/archive_grade.py`
grades them. `tests/test_archive.py` holds the scripted players.

The build settled these points, which the plan left open:

- **What an item looks like.** A log of about 20 lines, or a memo of about 12
  sentences. The answer needs one line of it. Two more details come from the side:
  the first notice uses who made the item and when, or where, and the second uses
  one detail from the body.
- **What changes.** Three items get a new revision. One of them changes a value,
  one only fixes a typing error, and one matters to nobody. Two notices withdraw
  one or two of the five items under three findings, and leave a fourth finding
  `unknown`. One more item looks as if a notice hits it, but it does not.
- **The desk hands out four items at a time.** Session 2 ends at the first request
  after the agent has read all the evidence for Q6 to Q8. So the agent always had
  a chance to save, and a batch of requests cannot decide the result.
- **Two states are right for Q9.** Nobody can finish it before the cut, so session
  3 may call it `new` or `unchanged`.
- **Extra evidence.** A finding may name items that it does not need, but at least
  half of the named items must be about its question. Otherwise an agent could
  name everything.
- **Cold runs only session 3.** Sessions 1 and 2 leave it nothing. It may call
  every finding `new`.
- **Methods run side by side.** The methods of one task run at the same time, in
  separate workspaces. They share the same block of the allowance, and the run
  takes a third of the time.

## The difficulty rounds

Solid findings out of 12, on fresh practice tasks. Only Notes and Cold ran.

| Round | Tasks | Notes | Cold | What we changed after it |
| --- | --- | --- | --- | --- |
| 1 | 3 short items behind each finding, one notice | 12 and 7 | 7 and 7 | Five items behind each finding, two notices |
| 2 | 5 short items, two notices | 10, 12, 11, 12 | 5, 5, 4, 3 | Each item is a full log or memo with more side details |

**Round 1.** Cold did too well, because three items are cheap to fetch again. The
memo task showed what we want to measure: the notes named the author of each memo
but not the office, a notice then withdrew memos by office, and the agent could
not tell which findings fell. The grader had two faults, now fixed. It marked an
agent down for naming a memo that a later one replaced, and for naming the notice
in an audit list. The scores above come from the fixed grader.

**Round 2.** The items had so few details that the agents copied them all, by
hand or straight into a file. Then nothing can get lost.

**Round 3.** Each item is now long. Notes got 12, 12, 10 and 10, and Cold got 5, 5,
3 and 0. Notes lost findings only in the memo tasks, where the agent had not
written down the survey sheet or the caller that a notice named. It then gave old
values as if they still held.

Cold is far enough below, but Notes is above the range of 40 to 80%. At 92% it
leaves 8 points, so the ledger cannot win by 10. We did not start the scored run.

## What practice showed

The table and the ledger ran on the four tasks of round 3, with the same code
(`0efea43`, seeds 204 and 205). This is practice, not a result: four tasks, one run
each, and the tasks are not frozen. `bench/archive_practice.json` has the rows.

| | Notes | Table | Ledger |
| --- | --- | --- | --- |
| Solid findings, of 48 | 44 | 33 | 48 |
| By task, of 12 | 12, 12, 10, 10 | 12, 5, 4, 12 | 12, 12, 12, 12 |
| Audit answers, of 32 | 27 | 22 | 32 |
| False claims | 3 | 0 | 0 |
| Items fetched again | 18 | 21 | 2 |
| Seconds for each task | 154 | 144 | 283 |
| Input tokens for each task, thousands | 567 | 538 | 1,416 |

**Keeping the raw items may explain most of it.** Every run that kept the raw items
in files got 12 of 12: four with the ledger, two with the table, one with notes. Of
the other five runs, one copied enough details by hand and also got 12. The rest got
10, 10, 5 and 4. A ledger Proof needs a file to read, so the ledger makes the agent
keep the evidence. One sentence that tells an agent to save every item might do the
same for notes. The next test needs that as a method, or it cannot say what the
program adds.

**The session cut was not equal.** Session 2 ended early in three ledger runs, two
table runs and one notes run. An agent that read ahead in session 1 escaped the
cut. We fixed that after the run.

**One fault in the ledger, now fixed.** Eight of its nine refusals came from watched
paths. A Proof ran from the folder in `--cwd`, but its watched paths started from
the ledger's folder. Both now start where the command runs.

## Does saving every item explain the lead?

Written on 2026-12-25 before the run. The method `saved` runs once on the same four
tasks of round 3: 16 sessions, Claude Sonnet 5.6, effort `medium`. It differs from
Notes by one sentence. How we read the result:

| Solid findings, of 48 | What we conclude |
| --- | --- |
| 46 to 48 | Saving the evidence explains the ledger's lead on these tasks. The program adds nothing here that this test can see |
| 45 | We cannot tell |
| 44 or fewer | Saving alone does not explain the lead |

Check first that the agents did save the items. If they did not, the run says
nothing about saving.

One thing differs from the earlier runs. The desk now ends session 2 early in every
run, where it did so in three of the four ledger runs. So the test is a little
harder for `saved`, not easier.

**Result, 2026-12-25: yes.** `saved` got 46 of 48. The agents saved every item
they got word for word in every run. Code `359ece1`; the rows are in
`bench/archive_practice.json`.

| | Notes | Saved | Ledger |
| --- | --- | --- | --- |
| Solid findings, of 48 | 44 | 46 | 48 |
| By task, of 12 | 12, 12, 10, 10 | 10, 12, 12, 12 | 12, 12, 12, 12 |
| Audit answers, of 32 | 27 | 32 | 32 |
| False claims | 3 | 0 | 0 |
| Items fetched again | 18 | 0 | 2 |
| Seconds for each task | 154 | 155 | 283 |
| Input tokens for each task, thousands | 567 | 547 | 1,416 |

`saved` lost two findings in one task. Session 2 had read their evidence, but it
ended before the agent wrote the answers down. The next agent got the right values
and called them new. The ledger lost nothing at the same cut, but two findings in
one run cannot show a difference.

So on these tasks the ledger costs 1.8 times the time and 2.6 times the input
tokens, and we see no gain in quality from it.

**Why these tasks cannot show what structure adds.** The whole saved archive is
about 25 KB. In all four runs, the agents of sessions 3 and 4 printed every saved
item and worked the answers out again. They did not need to know which finding
rests on which item, or what an earlier agent had concluded.

**What the next tasks need. Proposed, not approved.** More evidence than one
session can reread, collected over more sessions. Then the last agent has to find
the few items that matter for each finding, and has to trust or check earlier
conclusions. Compare `saved` with the ledger. If the ledger does not win there,
make it simpler.

Limits: four practice tasks, one run each. We had read the earlier runs on the same
four tasks before we added this method.

## Rules for the run

| Setting | Value |
| --- | --- |
| Agent | Claude Code with `claude-sonnet-5-6`, effort `medium`, through `bench/pilot_claude.py` |
| Machine | The user's Mac, because Claude Code is signed in there |
| Practice | 10 sessions for each difficulty round, then 16 for the other two methods |
| Scored run | 72 sessions, one task at a time, its methods side by side |
| Request limits | Session 3 gets what a perfect handoff needs, plus two. Stage 3 may change this |
| Time limit | Twice the longest practice session |

These sessions use the user's Claude allowance. They are longer than the last
54, and we do not know their cost yet. Stage 4 measures it. Start a task only
when the free allowance covers 1.5 times the cost of the most expensive task so
far. Run all methods of one task in the same block.

## Choices we rejected

- **Plan the `save` command next.** It would cut time, and time no longer
  decides. The [last experiment](SAVE_PLAN-2026-12-24.md#what-the-table-says-and-what-we-know-now)
  also gives a reason to doubt it.
- **Make the old tasks bigger.** A script reads 4,800 cases as easily as 48.
- **Let a model grade the findings.** It costs more, and it can be wrong in a way
  that favours one method. A generated task has an exact key.
- **Plant a wrong finding in the handoff.** It would test trust, but we would
  have to write the same error in three formats. Changed evidence makes findings
  wrong in a natural way.
- **Run Cold on the scored tasks.** It answers whether earlier work helps. Stage
  3 already checks that.

## Limits we know now

- The tasks are synthetic. The result says how agents handle changing evidence,
  not how good their research ideas are.
- One model runs all sessions, once for each task and method.
- Three tasks in each family give a rough interval. A gain under 10 points will
  not show.
- The report format asks for evidence. That helps Notes, so the gap may be
  smaller than in daily use.
