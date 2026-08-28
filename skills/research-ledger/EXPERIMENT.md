# Does the ledger pay for itself?

Written before the experiment runs. The thresholds below are fixed from here on.

`EVALUATION.md` set one test for this system. Research once cold, research once
with a full store, and re-entry has to win by more than the cost of writing
everything down. Nobody has run it. This is that run.

## The trap this design avoids

The obvious version of the test is rigged. If the first session answers the
question and the second session reads the answer, of course the second is
faster. It read an answer.

So the memo says the second session must reach a **new** finding. The store
gives it prior work. It still has to do work of its own.

That needs three runs, not two.

## The three runs

**Run 1, the builder.** Answers question one, using the ledger, following
`SKILL.md`. This run is not part of the comparison. It exists to build the store
and to measure what building it costs.

> **Question one**: in WAL mode, does SQLite's `synchronous=NORMAL` make this
> ledger's writes more than five times faster than `synchronous=FULL`, and what
> durability does it give up? Measure the write path the ledger really uses.

**Run 2, cold.** Answers question two with no store and no notes.

**Run 3, warm.** Answers question two with run 1's store and nothing else.

> **Question two**: batching writes into fewer transactions is another way to
> cut the cost of disk flushes. Does batching ten `record` calls into one
> transaction beat switching `synchronous` from `FULL` to `NORMAL`? Answer with
> measured numbers on this machine, and say which change you would make.

Question two needs the baselines from question one, plus a measurement nobody
has taken. That is the middle ground real research sits in. If question two
repeated question one, warm would win for nothing. If it were unrelated, warm
would gain nothing.

## What gets measured

| measure | how | how solid |
| --- | --- | --- |
| wall time | I record it when I start each agent and when it reports | solid |
| steps | each agent keeps `WORKLOG.md`, one numbered line per step | self-reported |
| benchmark runs | count the harness files and results each agent leaves | solid |
| ledger overhead | steps in run 1 spent writing to the ledger, not researching | self-reported |
| correctness | I re-run each agent's benchmark myself | solid |

## The threshold

Let **C** be cold's steps, **W** be warm's steps, and **O** be the steps run 1
spent on ledger writes.

**The store passes if `C - W > O`.**

That is break-even on the first re-entry, which is strict. A store that lives
for months gets re-entered many times and pays back once per entry. Passing on
entry one is a strong result. Failing it is not fatal, and it does set the
number of entries the store needs before it earns its keep.

Second measure, from the memo: how often cold repeats a measurement the store
already holds. That number stands on its own.

Correctness is a gate. A wrong finding does not count as a fast one. If the two
runs disagree, I re-run both benchmarks and report which was right.

## Fairness

- Both runs get question two word for word.
- The runs happen one after another, never at once. Two agents flushing a disk
  at the same time would wreck both sets of numbers.
- Each agent works in its own directory and cannot see the others.
- Cold cannot reach the store. It sits outside its directory.
- No agent sees the conversation that designed this.
- All three agents run on the same model.

## Known weaknesses

The runs happen at different times on a machine doing other things. Each agent
has to repeat its measurements and report the spread.

Steps are self-reported. An agent that keeps a sloppy log makes its own side
look cheap. Wall time and benchmark count are the check on that.

One run each. This gives a direction, not a confidence interval.
