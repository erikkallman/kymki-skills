# The store lost

The experiment in `EXPERIMENT.md` ran on 2026-08-22 and 2026-08-23. Three
agents, same model, one at a time. The thresholds were committed before any of
them started, and nothing below moves them.

## The numbers

| run | steps | of which ledger | research steps | tool calls | tokens | wall time |
| --- | --- | --- | --- | --- | --- | --- |
| 1, builder | 41 | 19 | 22 | 97 | 140k | 18.5 min |
| 2, cold | 17 | 0 | 17 | 30 | 72k | 6.1 min |
| 3, warm | 32 | 17 | 15 | 85 | 130k | 15.4 min |

Step counts are self-reported in each agent's `WORKLOG.md`. I counted the lines
myself rather than trusting the summaries. Tokens, tool calls and wall time come
from the harness.

## The verdict

The threshold was `C - W > O`. C is 17, W is 32, O is 19.

`17 - 32 = -15`, which is not greater than 19. **The store fails.**

It does not fail narrowly. Re-entry cost more than starting cold on every
measure taken: nearly double the steps, nearly double the tokens, two and a half
times the wall time. There is no payback period, because each entry costs more
than it saves.

## Where the loss comes from

Split warm's 32 steps into research and bookkeeping.

- Warm spent **15 steps** on research. Cold spent **17**.
- Warm spent **17 steps** keeping the store current. Cold spent none.

So the store saved two steps of research and charged seventeen for the
privilege. It cost roughly eight times what it returned.

The deeper number is the first one. **The store saved 12 percent of the research
work.** Even with bookkeeping free, warm would have finished 15 steps against
cold's 17. Cutting the write cost to nothing does not rescue this. The value has
to come from questions where prior work is a much larger share of the job than
it was here.

## What cuts the other way

Three things, stated because the result is easier to quote than to qualify.

**Warm answered a bigger question than cold.** It ran six timed benchmarks to
cold's four, plus two correctness runs, and it found three things cold did not:
that the two changes do not stack, that batching loses claims a per-claim commit
keeps, and that the command line costs 217 ms per claim against a 0.24 ms
commit. So warm's 15 research steps bought more than cold's 17. On work
delivered per step, the store helped. On total cost to an answer, it lost.

**The bookkeeping cost is mostly my command line, not the design.** Every claim
is a fresh python process, 217 ms of startup before any work. That is warm's
own measurement, and it is the largest single number in the experiment.

**The question was small.** Six minutes and 30 tool calls of research. The memo
predicted this: entry cost can exceed re-research cost, and the system needs an
honest lower bound below which nobody should use it. This question is below it.

## What the experiment actually bought

Thirteen defects. 226 unit tests and a 12-test acceptance story found none of
them. Three sessions of real use found all thirteen.

The four that matter:

1. **Execution proofs do not check the script they run.** `run_state` rehashes
   only `locator` artifacts. An inline artifact is never rehashed, so an Agent
   can register a script, edit it, and every proof over it keeps passing. This
   is the system failing at the one thing it exists to do.
2. **Search is blind to quantity claims.** It folds the raw JSON body and never
   the restatement, so the duplicate gate misses exactly the claims most likely
   to duplicate. The builder wrote two near-identical measurements 90 seconds
   apart and the search did not connect them.
3. **A stored claim misled a later reader.** One claim stated a mechanism
   confidently with a number that did not transfer to warm's harness. Warm lost
   time reconciling it. This is confidence rot, observed in the wild on a store
   that is one day old.
4. **There is no front door.** No command lists hypotheses. `dossier` needs an
   id, and the only way to hold an id is to have created it. I had to hand warm
   the id in its prompt, which means the experiment could not have run without
   me standing in for a missing feature.

The rest: a search token is never spent, so one search buys unlimited writes;
`expect` cannot state a threshold, so a "more than five times" question cannot
be machine-checked; `_last_number` is load-bearing and undocumented, so printing
a table to stdout yields a silently wrong verdict; `readback --usable` is
rejected, tripping the only wording signal on its happy path; `search --names`
is `--name` on the command line; `record` takes one hypothesis and no command
adds a second relevance, so warm could not attach its measurements to the
builder's hypothesis; artifacts drift in shape while the store treats them as
immutable evidence; `_connect` never pins `PRAGMA synchronous`; and each run's
stdout becomes an artifact, inflating the count.

## What held up

Per-claim commit discipline. Warm reported it cost about a minute per claim and
did not get in the way. Every refusal either agent hit was its own error, and
each printed a reason it could act on.

The store also did its job across the handoff. Warm read the refuted status and
the earlier figures in one call and never re-derived that arm. One inherited
claim matched warm's own median to three decimal places, which gave it a free
check that its harness measured the same thing on the same machine.

## The research answer, since three runs agree

Batching ten records into one transaction beats switching `synchronous`. The
pragma is worth 0.99x to 1.06x, which is nothing, because macOS `fsync()` does
not flush the drive cache and SQLite leaves `fullfsync` off. My own check:
pragma 0.99x, batching 6.72x at the raw commit.

Make neither change. A commit costs 0.24 ms and the command line costs 217 ms
per claim. The flush is under 0.2 percent of the real wait. Per-claim commits
are the crash guarantee, and batching drops claims a per-claim commit keeps: 25
survived a SIGKILL unbatched, 20 batched.

Fix the 217 ms instead.

## What I would do next

Not "run it again and hope". In order:

1. Fix the four defects above. Three are correctness holes in the verification
   story, which is the whole product.
2. Give the store a way in that is not a subprocess per claim. That is the
   217 ms, and it is the bookkeeping cost.
3. Write the lower bound into `SKILL.md` as a rule, not a hint. On the evidence
   here, a question one session can answer in under ten steps should not enter
   the store at all.
4. Re-run this experiment on a question large enough that prior work is most of
   the job. That is the case the design was argued for, and it is the case that
   has never been tested.

Nothing here says the idea is wrong. It says the idea is unproven, the
implementation is expensive, and the one test run so far went against it.


---

# What changed since, 2026-09-18

The experiment above is left exactly as written. This section records what was
done about it.

## Fixed

**The code a Proof runs is pinned** (ADR 0014). A Run hashes every file its
command names and goes Stale when one changes. The fix the report recommended,
rehashing inline Artifacts, would have fixed nothing: those bytes sit under a
write-once trigger and cannot drift. The hole was that the store holds a copy
and the command runs the original.

**Search reads the restatement.** A quantity Claim is now findable by the
sentence a person would type. The raw body was unsearchable too, because `fold`
split on whitespace and JSON punctuation glued the words together.

**Writing costs less.** `observe` writes a Claim and runs its Proof in one call.
`record --from` takes a list and writes it in one transaction.

| way | ms per Claim |
| --- | --- |
| proved: `record` then `run` | 465.7 |
| proved: `observe` | 256.7 |
| written: `record` one at a time | 212.9 |
| written: `record --from` a list | 20.9 |

`record` alone at 212.9 ms lands on the 217 ms measured during the experiment,
by a different harness on a different day.

**Entry works**, **`wake` no longer runs other agents' commands on sight**, and
**`record` takes a file** rather than nine flags. Those three came out of using
the store for a real session, not from this experiment.

## Still open

A search token is still never spent. `expect` still cannot state a threshold.
`_last_number` is still load-bearing and undocumented. `readback --usable` is
still refused. Nothing still adds a second Relevance to an existing Claim.

## What this does not change

The experiment result stands. Warm took 32 steps against cold's 17, and the
store saved 12 percent of the research while charging 17 steps of bookkeeping.
Cheaper writing lowers the charge; it does not raise the saving.

The untested case is still the one the design was argued for: a question where
prior work is most of the job. Until that runs, the value of this store is
unproven, and one run went against it.
