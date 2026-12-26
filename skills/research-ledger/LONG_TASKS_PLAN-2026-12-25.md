# Test the ledger on long research

Plan written on 2026-12-25. The user asked for "Bigger task tests" the same day.
It follows [the harder tasks](HARD_TASKS_PLAN-2026-12-25.md).

## The question

When research has too much evidence to read again, does the ledger give better
findings than notes that save every item?

## Why the last tasks could not answer it

The whole archive was about 25 KB. The last agents printed all of it and worked
the answers out again. They did not need to know what an earlier agent had
concluded, or which finding rests on which item. Notes that saved every item got
46 of 48 findings, and the ledger got 48.

## What others have found

We read the abstracts, and parts of the first paper.

| Work | What it says | What we take |
| --- | --- | --- |
| [PACMI](https://arxiv.org/abs/2610.05732) | When a memory goes out of date, mark what depends on it. | It gives the links to the method. It says that its tests never hold a finding that should survive a change below it. In our tasks the agents make the links, and some findings must survive. |
| [Agent-controlled search over raw chat logs](https://arxiv.org/abs/2608.12888) | Search over raw text rivals structured memory. | Notes that save every item are the method to beat. |
| [MOOSEDev](https://arxiv.org/abs/2608.13662) | A structured project memory for coding agents. | A search summary says that structure helped only on tasks that need it. We did not check that in the paper. |

## The tasks

| | Harder tasks | Long tasks |
| --- | --- | --- |
| Archive items | 57 | About 150 |
| Archive text | 25 KB | About 400 KB |
| Findings | 12 | 38 |
| Steps from an item to the last finding | 3 | 5 |
| Sessions | 4 | 8 |
| Times that the archive changes | 1 | 3 |
| Audit questions | 8 | 10 |

- **Sessions.** Six work sessions, a report and an audit. The archive changes
  before sessions 3, 5 and 7. Session 4 ends without warning.
- **Findings.** 24 base findings, each on five items. Then 14 that build on other
  findings: seven on base findings, three on those, and four on top.
- **Changes.** Each change brings a notice, which withdraws items by one detail,
  and new revisions of some items. A notice also counts for items that a later
  session gets, so its rule has to travel.
- **Findings that must survive.** Some findings keep their value although
  something below them changed. An agent must not mark them as changed.
- **Items.** A log or a letter of about 3 KB. Each one says the same thing in
  different words. It also names probes, sheets or people that it did not use, so
  a text search finds too much.
- **Evidence in the report.** A finding names the items that it reads itself. The
  audit asks what rests on what through other findings.

**Can an agent still reread everything?** Claude Sonnet 5.6 holds 1 million tokens,
about 2.5 million characters. So it could. An archive that big would cost more
than the allowance. We rely on effort instead: one command prints at most about
30 KB, so all the text takes about 15 commands. We measure how much of the archive
the report session prints. If agents still print most of it, we add a limit.

## How we set the difficulty

Only `saved` sets the difficulty, so the tasks are not shaped to suit the ledger.
The target is 40 to 80% solid findings. We allow three rounds. Then the ledger
runs on the same tasks. A finding is solid when its value, state and evidence are
right, as before.

| What practice shows | Next step |
| --- | --- |
| `saved` stays above 80% after three rounds | Notes that save every item are enough for this kind of work. Make the ledger simpler, and stop adding to it |
| `saved` lands in the range, and the ledger is at least 10 points better | Freeze the tasks and plan the scored run |
| `saved` lands in the range, and the ledger is not better | Read where the ledger lost findings. Fix the largest cause, or make it simpler |

## Stage 1: Build the tasks
**Goal**: A generator, a separate solver, a runner and the grader for long tasks.
**Success Criteria**: The solver agrees with every key. A scripted perfect player
gets every finding within the limits. Players that ignore changes, forget a
notice or name no evidence lose findings.
**Tests**: `tests/test_long.py`. The older tasks stay the same for the same seed.
**Status**: Complete

## Stage 2: Set the difficulty
**Goal**: `saved` gets 40 to 80% of the findings.
**Success Criteria**: Two fresh tasks for each round, one from each family.
**Tests**: Read the logs. Check that agents saved every item, and count how much of
the archive the report session printed.
**Status**: Stopped on 2026-12-25 after two rounds. `saved` stayed above 80%. See
[the difficulty rounds](#the-difficulty-rounds).

## Stage 3: Practise with the ledger
**Goal**: The ledger on the same tasks.
**Success Criteria**: Findings, audit answers, false claims, time and tokens beside
those of `saved`. Refused and failed commands read and sorted by cause.
**Tests**: A test for each fault that we fix.
**Status**: Complete. See [the ledger runs](#the-ledger-runs) and
[what we decide](#what-we-decide).

## The difficulty rounds

**Round 1, Sonnet 5.6, seed 301, code `f1547d7`.** `saved` got 32 and 26 of 38, but
all 76 values were right. The rest was our fault:

- **State.** We told the agent that `changed` means different from an earlier
  session. All 16 wrong states compare with the last session, and our key compares
  with the first answer. Now the format says so, and every session hears it.
- **Evidence.** We did not say what a finding needs as evidence when it is unknown
  because of a finding under it. Now it needs none.
- **Items.** Two items said that they used a survey sheet and that it was missing.
  The agent noticed. Now an item never names the thing it used as unused.

Fairly read, `saved` got 38 of 38 in both tasks. The report sessions reread none of
the 121 and 124 items that the agents had saved. So more evidence did not make the
task hard. The agents kept a list of rules in force, the evidence of each finding
and a small script.

They lost one thing, the history. Both audits asked for the first answer to a
finding that had changed since, and neither handoff still had it.

**What we changed for round 2.** Sonnet 5.6 is at the ceiling, and more text will not
change that. Smaller agents may need structure more. So round 2 uses Claude
Haiku 5.5 at effort `medium`. Whatever we find then holds for that model.

**Round 2, Haiku 5.5, seed 302, code `6c9bbe5`.** `saved` got 32 and 38 of 38, and all
20 audit answers. The report sessions reread none of the 124 saved items.

All six lost findings go back to two sentences in our items: "I took a board out of
batch B-12" and "Rig R7 had firmware 4.1 on it". Haiku decided that these do not say
which board or rig made the reading, so it kept items that our key drops. It wrote
that judgement into the handoff. The reading is fair, so we made the sentences
plain.

**We stop here, one round early.** With both models, every loss that we traced came
from our own wording. A third round would have to bend the tasks until notes fail,
and then the result would say more about the bending than about research.

## The ledger runs

The ledger ran with Haiku 5.5 on the two tasks of round 2, on the same code
(`6c9bbe5`). We stopped both runs on 2026-12-25 when the allowance ran low, and
finished them the same evening. Each went on from the handoff of its last finished
session, and the half-done session started again.

| Both tasks together | Saved | Ledger |
| --- | --- | --- |
| Solid findings, of 76 | 70 | 72 |
| False claims | 6 | 4 |
| Audit answers, of 20 | 20 | 10 (19 with the misplaced file) |
| Minutes | 52 | 95 |
| Input tokens | 21.4 million | 52.4 million |
| Output tokens | 0.70 million | 1.18 million |

**The ledger does not give better findings here.** On the memo task both methods got
everything. On the measurement task both lost the same four findings to the
sentence "Rig R7 had firmware 4.1 on it". The ledger is two findings ahead because
its agent took "I took a board out of batch B-12" to mean the board of the reading.
That is a reading of my sentence, and the ledger had no part in it. Both handoffs
name these open questions and give values for the other reading.

**One audit went into the wrong folder.** The agent wrote `handoff/answer.json`, so
the grader found nothing and gave 0 of 10. That file holds nine right answers. The
tenth lists Q32, whose item a notice had withdrawn. We keep the 0 as the score.

**The ledger was a second copy.** In the measurement task a script in the handoff
worked out the answers, from the saved items. The audit agent wrote a second script
like it, and read the ledger only with `list`. Then it recorded its ten answers as
claims. The memo audit did read claims with `show`.

**No fault in the ledger itself.** We read every refusal in the work sessions. Each
one was right: unknown fields, a missing file, an unknown option, a claim that does
not exist, or a state that the evidence did not support.

**What we fixed in the test.**

- **A lost first answer.** Session 4 was cut before the ledger agent saved an
  answer. Session 5 answered Q19 first, after the archive had changed, so its
  `unchanged` was true. The grader now accepts that when the session was cut. This
  moved the ledger from 33 to 34. It also moved the two Sonnet runs of `saved` from
  32 to 34 and from 26 to 29. No other saved run moved.
- **Audit questions.** They no longer ask for the first answer of the cut session.
- **The place of the answer.** `questions.md` now says that answer.json goes next to
  it, not in `handoff/`.

**What this does not show.** Each method ran once on two tasks with this model. The
planned cut hit only one of the four runs, the ledger on the measurement task. The
other agents asked for everything before the cut could come. We also did not test
work by several agents at the same time, or agents who distrust each other's
findings.

## What we decide

The first row of the table in [how we set the difficulty](#how-we-set-the-difficulty)
applies, although we stopped after two rounds. Notes that save every item are enough
for this kind of work. So we stop adding to the ledger and make it simpler. What to
keep is the next plan, and the user decides whether to start it.

On 2026-12-26 we began to [discuss what simpler means](SIMPLIFY-2026-12-26.md). That
document also says where this rule is weak.

## Rules for the run

Claude Sonnet 5.6 at effort `medium` in round 1, and Claude Haiku 5.5 from round 2,
through the user's Claude plan.
Raw logs stay private in `~/.research-ledger-claude/`. Practice tasks never count
as scored tasks. Check the allowance before each round.
