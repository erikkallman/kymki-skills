# Live handoff pilot, 2026-11-26 to 2026-11-27

The pilot exercises the launcher, interruption, source replacement, handoff,
and grader with a real agent. The fixtures are small and the results are
exploratory. The [evaluation plan](EVALUATION_PLAN.md#pilot-and-decision-gates)
defines a separate scored comparison.

## Setup

The run used the locally signed-in Codex CLI, version
`0.169.0-alpha.11.1`, with its default model. The adapter started a fresh
session for each stage and checked workspace permissions before model use.
The controller allowed 110 seconds per stage. It ran the arms serially
and killed the follow-up at the fixture barrier. The original source
revision stayed in place until the resume stage.

The solver run started before the adapter landed in `27335c7`. The two
other fixtures ran from that commit. Both launches used the same fixture
file. The order was Ledger–Cold–Notes for solver, Cold–Notes–Ledger for
pipeline, and Notes–Ledger–Cold for the reports retry. The table sums the three
session times, including adapter preflight. It excludes controller setup.

One setup attempt failed the isolation check under the shared temporary
directory. A second hit a CLI argument error. Both stopped before model
use. The results here use a fresh directory under the user's private
temporary directory and the corrected CLI invocation.

## Results

| Fixture | Arm | Score / 100 | Seconds | Tool items | Follow-up |
| --- | --- | ---: | ---: | ---: | --- |
| Solver | Cold | 100 | 47.4 | 11 | Interrupted at barrier |
| Solver | Notes | 100 | 68.8 | 17 | Interrupted at barrier |
| Solver | Ledger | 100 | 174.3 | 22 | Interrupted at barrier |
| Pipeline | Cold | 100 | 49.3 | 10 | Interrupted at barrier |
| Pipeline | Notes | 100 | 71.8 | 20 | Interrupted at barrier |
| Pipeline | Ledger | 100 | 143.0 | 23 | Interrupted at barrier |
| Reports | Cold | 100 | 57.3 | 12 | Interrupted at barrier |
| Reports | Notes | 100 | 66.0 | 8 | Interrupted at barrier |
| Reports | Ledger | 100 | 145.1 | 17 | Interrupted at barrier |

The first reports block is excluded. Notes and Ledger both scored 100,
but Codex refused Cold because the account hit its usage limit. The launcher
now stops at the first provider refusal and keeps the entire block ungraded.
The table uses the complete reports rerun after the account limit reset.

The solver Ledger database held five Claims after build and seven after
interruption. The fresh session reopened it, added an eighth Claim, and
returned the correct answer with the revised source. All nine completed
arms returned correct answers. The small fixtures let Cold recompute prior
work directly from the supplied data. Ledger took about two to four times
as long as Cold on these fixtures. The result motivates larger tasks
with meaningful prior work for the scored evaluation.

## Ledger workflow

The three Ledger runs started 62 shell tool items. Of these, 44 invoked
the ledger directly or included ledger subprocess calls in a script.
Seven of the 44 included a CLI help lookup. The JSONL logs omit shell
durations, and a shell item can launch several subprocesses. These counts
show frequent ledger interaction. They cannot establish how much time went
to Python startup, model reasoning or composing commands. The app-server
adapter now records the reported duration of completed shell items for
follow-up measurement.

## Measurement limit

The CLI reported token counts for completed turns. It omitted usage for
turns killed at the barrier. The [summary tool](bench/pilot_summary.py)
keeps those totals missing. Treat this as a check of the protocol and
an exploratory wall-time measurement. Local unit tests overlapped part
of the solver fixture, so its timing is not a controlled comparison.
Before freezing scored runs, pin the model and settings and verify that
the adapter accounts for the final model request before interruption.

A separate app-server smoke test captured an incremental snapshot before the
controller killed the process. It recorded 13,061 input tokens and 60 output
tokens with model `gpt-6.2-sol` and high reasoning effort. The launcher
records this as observed usage and keeps the full interrupted-turn total
unknown. The smoke test did not contribute to the table.

## Metered solver pilot, 2026-12-05

The solver pilot used Codex `0.169.0-alpha.11.1`, model `gpt-6.2-sol`
and high reasoning effort. It used the small solver fixture and a
150-second limit per session.

All three follow-ups reached the recheck barrier. The adapter matched
each tool call to its model response before the controller killed the
session.

| Follow-up | Model responses | Input tokens | Output tokens |
| --- | ---: | ---: | ---: |
| Cold | 6 | 85,134 | 548 |
| Notes | 5 | 72,438 | 863 |
| Ledger | 12 | 320,484 | 4,102 |

The last cumulative snapshot missed the recheck response in all three
arms. For Ledger, that response accounted for 33,507 input tokens and
130 output tokens.

Cold and Ledger scored 100. Notes scored 75 because it missed the
criterion for the change between source revisions. The Ledger build
timed out and had no complete token count. The summary rejected the block
as a source of complete cost totals.

Across the Ledger arm, completed shell commands took 3.4 seconds out of
368.8 seconds of session time. The shell durations include process
startup. This trial gives little reason to build a long-lived CLI process
to save startup time. The trace cannot tell how the remaining time splits
between model requests, tool setup and other session work.

Correction, 2026-12-24: Codex reports about 0 ms for a short command, so the
3.4 seconds is too low. The [trace](TRACE-2026-12-24.md#results-2026-12-24)
timed the commands directly. They took 7% of Ledger's time, so the conclusion
stands.

## Checking the session time limit

The previous Ledger setup hit its 150-second limit. We gave two Ledger
setups 240 seconds each and kept the same Codex version, model and
reasoning effort. Each run started with an empty handoff. The larger
setup used the public review seed of 42 and checked 48 reference cases.

| Setup | Seconds | Input tokens | Output tokens | Claims saved |
| --- | ---: | ---: | ---: | ---: |
| Small solver task | 142.5 | 411,830 | 6,118 | 4 |
| Larger solver task | 191.5 | 868,271 | 8,143 | 8 |

Both sessions finished with full token counts. The small handoff recorded
the eligible solver, the failed solver and the original policy revision.
The larger handoff recorded all three eligible solvers and both failing
reference cases. We checked those results against the source data.

These checks covered only Ledger setup on solver tasks. We chose 240
seconds per session for the larger practice comparison.

## Larger solver practice run, 2026-12-14

We tested whether a fresh session could finish the task after the
error limit changed. The first session checked five solvers against
48 reference cases. We interrupted the second session after it inspected
a new case. The third session had to apply the tighter limit and explain
which findings still held.

We ran `solver-scored-01` from the public review seed 42 on Streamyboi.
The source was `c9ec4ca`. The remote Git snapshot had its own commit
ID, `7e39ff7`. We used Codex CLI `0.177.4`, `gpt-6.2-sol` and high
reasoning effort. Schedule seed 4818 put Ledger first, then Cold and Notes.

We excluded the first attempt because the Codex installation lacked
`codex-code-mode-host`. Ledger and Cold could not run commands and missed
the interruption. We kept the logs and repeated all three methods in a
fresh directory with the matching helper installed. The runner now stops
and leaves the comparison ungraded when it detects this fault (`49c7320`).

| Method | Score / 100 | Setup (s) | Until interruption (s) | Resume (s) | Total (s) | Input tokens | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 100 | 25.3 | 23.2 | 20.9 | 69.4 | 202,336 | 2,408 |
| Notes | 100 | 63.6 | 39.3 | 48.0 | 151.0 | 382,086 | 6,124 |
| Ledger | 100 | 156.8 | 76.1 | 95.7 | 328.6 | 1,051,646 | 12,778 |

We rounded each time separately. All nine sessions stayed within the
240-second limit. Each interruption occurred after inspection and before
the recheck returned. We matched the token counts for each interrupted
session to its individual responses, including the final tool request.
Input counts include cached tokens. We did not measure fees.

All three methods returned identical answers with no critical failures.
They kept the two historical exclusions and switched from solver D to
solver B when the limit fell from 50 to 20 parts per billion. Solver D
had an error of 35. Solver B was the fastest remaining eligible solver.

Ledger took 2.2 times as long as Notes and used 2.7 times as many tokens.
Even the resume session took longer with Ledger. This task was cheap to
recompute. The 12-task comparison will test whether that pattern holds
across different kinds of work.
