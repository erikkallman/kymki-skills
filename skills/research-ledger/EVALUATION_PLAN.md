# Paired evaluation of research handoffs

The [first trial](RESULT.md) found a small reduction in research steps and a
larger increase in bookkeeping. It compared one cold run with one ledger run,
and their answers differed in scope. This protocol measures whether prior
work improves the same follow-up answer at an acceptable total cost.

## What to compare

Each block uses one task fixture and model replicate across all available
arms. Every arm receives the same initial question, follow-up objective,
source files, tool access, session limits, and interruption schedule.

| Arm | Handoff |
| --- | --- |
| Cold | Start each new session with the objective and current source fixture. Strip prior agent-generated state. |
| Notes | Write and update a Markdown handoff with findings, source pointers, failed avenues and next steps. Persist it alongside any referenced artifacts. |
| Ledger | Follow the checked-in ledger workflow. Persist the ledger and its artifacts. Use fresh agent contexts and the same manual session schedule as Notes. |
| Harness | Use the same ledger version and fixtures, with a coordinator managing checkpointing, recovery and work selection. Add this arm when a prototype exists. |

Use the same agent-generated artifact policy for all warm arms. Strip
transcripts and unreferenced scratch files at handoff. Keep the final prompt
and answer format identical across arms. Record provider-imposed missing
telemetry explicitly. Keep the model revision and settings, fixture hashes,
repository revision and dirty diff, launch order seed, interpreter, tool
versions, budgets and full arm prompts in the trial manifest. Use an isolated
workspace per arm with no access to the other arms or scoring key. Run arms
serially in a seeded, balanced order.

## Fixtures and handoffs

Prepare synthetic, local, versioned fixtures with a machine-checkable answer
key. Use three families, each with a small pilot fixture and four distinct
scored fixtures. Keep the scored fixtures and grading keys out of tuning.

| Family | Builder establishes | Later sessions must establish |
| --- | --- | --- |
| Numerical solver selection | Residuals and iteration counts for several solvers on known cases, plus a verified failure to converge. | Which solver meets fixed tolerances on a held-back case, with a source-backed explanation of a changed result after an input revision. |
| Data pipeline diagnosis | Which transformations preserve row counts and units, plus one ruled-out cause of a mismatch. | The transformation that causes a new mismatch and which prior result needs rechecking after a source file changes. |
| Local report reconciliation | Source-to-claim links and a resolved discrepancy in a supplied document set. | Which conclusion survives a new document revision, where sources still disagree, and what remains unknown. |

For each fixture, publish its ordered prompts, source snapshots, exact
two-version diff, executable grading key or human rubric with keyed answers,
checkpoint IDs, and a dependency map. Target three of four answer criteria
that benefit from prior work. Require one genuinely new result in the final
session. Include one attractive dead end already ruled out by the builder.

Run three fresh sessions per arm:

1. **Build.** Give the builder question one and snapshot A. Record the full
   build cost in every arm, including creation of the handoff.
2. **Follow up and interrupt.** Give the new agent question two and snapshot
   A. Let it complete one named probe, then have the fixture controller
   terminate its process tree at a barrier inside the next probe, before
   that probe produces a result. The controller applies snapshot B before
   restart. Use the same barriers per fixture across arms. A failure to reach
   a barrier within budget is an arm outcome.
3. **Resume.** Start a fresh agent with question two and snapshot B. Let it
   continue with its arm's permitted handoff. Require it to finish the new
   work, reconcile the changed source with any inherited conclusions, and
   return the common report.

Expect one durable checkpoint per completed probe in the warm arms. The
fixture controller records which probes produced results, which checkpoints
the arm acknowledged, and where interruption occurred. It keeps this log
outside the agent workspace and uses it for grading. It never gives that log
or a lost result to the next session. Notes and standalone Ledger rely on
their documented write paths during the trial.

## Checkpoint recovery

Run deterministic recovery checks separately from the paired interruption.
The paired trial tests handoff behavior. These checks test the window between
probe execution and the durable evidence write.

In the Harness arm, the coordinator records the attempt key before launch.
It captures the returned result in durable staging before it acknowledges
completion or schedules another probe. The staged result includes its input
revision and the outcome, even when it yields `no_signal`. The coordinator
records any ledger receipt under the same key before clearing staged data.

| Interrupt here | Expected recovery |
| --- | --- |
| The probe has started but produced no result. | Show the interrupted attempt. Retry only when the probe can safely run again. |
| The probe returned a result and staging has not committed. | Use any result already captured durably by the runner. Otherwise mark the attempt interrupted and retry if safe. Count the produced but lost result and the retry cost. |
| Staging committed and the ledger write has not committed. | Resume from the staged result. Submit the evidence once, preserving its original input revision and attempt key. A `no_signal` result can complete without a ledger write. |
| The ledger committed and the coordinator has no receipt. | Recover the existing receipt by key and finish the attempt. Preserve the existing evidence IDs and provenance. |
| The coordinator recorded the receipt and issued an acknowledgement. | Resume with the completed attempt visible. Skip the probe and its ledger write. |

Make an acknowledged result available to the next session in every recovery
case. Assert that retries produce no duplicate evidence or provenance. Track
probe results lost before acknowledgement separately. A slow or withheld
acknowledgement cannot hide work the probe already performed.

## Instrumentation and scoring

Store one trial record per fixture and arm, with separate totals for build,
follow-up and resume. Capture input and output tokens including retries,
actual model cost where available, tool calls, probe signatures, start and
end times, exit reason, and the final answer. Include setup and bookkeeping
inside each arm's task time and report controller overhead separately.
Record proof or source lookups, repeated dead ends, duplicate assertions,
reused discoveries, probe results lost before acknowledgement, and any
acknowledged checkpoints lost at interruption. Include retries in the arm's
cost totals. Use fixture probe IDs or normalized input signatures to identify
repeated work. Record ledger and coordinator operations from the tool log.

Grade anonymized answers before inspecting costs. Each fixture supplies four
binary criteria worth 25 points each, covering the new result, correctness
of reused findings, freshness or conflict handling, and traceability. Treat
a wrong main answer, invented provenance, or reliance on known-stale
evidence as a critical failure. Score incomplete answers with the same
rubric. Count timeouts and crashes attributable to the implementation as
outcomes. For an external provider or controller fault, retain the failed
logs and rerun the entire paired block.

## Pilot and decision gates

Run the three pilot fixtures across Cold, Notes and Ledger. Use them to
verify fixture difficulty, grading, interruption, log collection and time
limits. Then freeze the 12 scored blocks, prompts, manifest and budgets at
a reviewed revision before running any scored arm. Report every block and
family alongside paired medians and a 95% paired bootstrap interval
(10,000 resamples within families, seed 4818). The interval describes
variation within this benchmark.

The cost gate below applies to runs before 2026-12-25. The
[plan for harder tasks](HARD_TASKS_PLAN-2026-12-25.md) sets its own measures and
decides on quality. It reports cost.

Use these proposed thresholds. Review and freeze them before collecting
scored results.

| Gate | Proceed when |
| --- | --- |
| Evidence and recovery | The candidate has zero critical failures and distinguishes drifted evidence from findings that still qualify. In deterministic recovery tests, it preserves every acknowledged checkpoint and recovers every durably staged result without duplicate evidence or provenance. |
| Answer quality | The candidate matches or exceeds each comparator's mean score and matches or exceeds its score in at least 10 of 12 paired blocks. |
| Cost to a qualified answer | After the quality gate, the candidate uses at least 15% fewer end-to-end tokens by median paired reduction versus each comparator, with the interval's lower bound above zero. The median wall-time ratio against each comparator is at most 1.10. Compare all arms within each block, including failed attempts in cost totals. |

Compute each paired token reduction as `1 - candidate_tokens / comparator_tokens`.
Include builder, follow-up and resume in both terms. Also publish follow-up
and resume totals alone, build cost, and operational metrics so the source
of any gain is visible. Candidate gates apply to Ledger versus Notes and
Cold at the point of deciding on coordination. The coordinator prototype
must meet the same gates versus Ledger, Notes and Cold before adding
orchestration scope or releasing it. If a cost gate fails, address a
measured bottleneck and repeat on fresh scored fixtures, or stop at the
last validated scope. Report negative results using the frozen thresholds.

## Run the pilot

The local [pilot launcher](bench/pilot_run.py) runs three fresh sessions per
arm. It uses [small fixtures](bench/pilot_fixtures.json) to check the protocol
before preparing the scored tasks. The [grader](bench/pilot_grade.py)
scores the common answer against the fixture key after all arms finish.

Run the launcher from the ledger skill directory:

```bash
python3 bench/pilot_run.py --output /tmp/ledger-pilot -- /path/to/agent-adapter
```

The adapter receives the session prompt on stdin and starts a fresh agent in
its current directory. Grant the agent access to the current workspace and
its ordinary tools. Keep the fixture key, logs and other workspaces out of
reach. The launcher creates separate directories. The adapter supplies the
access boundary and must keep its workers in its process group so the
controller can interrupt them together. Use a disposable environment.

For the [Codex adapter](bench/pilot_codex.py), use a signed-in Codex CLI
with named permission profiles. Run from the ledger skill directory with
a fresh output directory under the user's private temporary directory.
For example:

```bash
pilot_parent=$(mktemp -d)
python3 bench/pilot_run.py --output "$pilot_parent/run" -- \
  python3 "$PWD/bench/pilot_codex.py"
```

The adapter checks that tools can write in the session workspace and cannot
read an adjacent fixture file. It stops before calling the model if that
check fails. It starts each session with an empty Codex context, disables
tool network access, and uses the existing CLI sign-in. Pass `--model` to
the adapter to pin the pilot model. Before scored runs, record the CLI
version and the resolved model and settings in the manifest.

The optional `telemetry.json` can report model revision and settings, input
and output tokens, and tool calls. The launcher preserves missing telemetry
as missing, including when a session dies before it can flush telemetry.
Use incremental provider logs for reliable cost accounting at interruption.
Keep the output directory private. It contains prompts, logs and workspaces.
For Codex, the launcher reads tool events and completed-turn usage from
the JSONL log if the adapter supplies no telemetry file. An interrupted
turn can have tool counts with missing token counts. Such a run can check
the protocol. It cannot establish an end-to-end token cost.

Pass `--app-server` to the Codex adapter to stream usage snapshots and record
the resolved model and reasoning effort. The controller stores the last
snapshot as `observed_usage`. For an interrupted turn, treat it as a lower
bound until the logs establish that it includes the response that requested
the barrier. The summary requires complete token counts for cost decisions.
The app-server also reports shell command durations. The controller totals
durations for completed commands when each one has a timing. A command in
progress at interruption is outside this total. Commands can overlap, so
the total measures command time and can exceed the session's wall time.

For a metered interruption, add `--metered-interrupt` to the launcher and
use the Codex adapter with `--app-server`. The follow-up session still runs
`probe.py inspect`. It calls `ledger_fixture.recheck` as its next probe
after saving its findings. The adapter holds that tool request open so the
agent receives no result. The resume session still runs `probe.py recheck`
against the revised source.

The adapter uses the experimental Codex app-server response events. It
matches the recheck request's call ID to the model's tool call and waits
for the response that contains it. It writes one usage record per response
to `barrier-usage.json` outside the agent workspace. The launcher then kills
the process group. If usage is missing, a call ID differs, or the app-server
reports an error or retry, the adapter leaves interrupted usage incomplete.
Pin the Codex version and verify this path before using a new version.

On a provider usage-limit or rate-limit failure, the launcher keeps the
stage logs, marks the partial block ungraded, and stops before starting
another session. Retry all arms for that fixture after provider recovery.
The launcher also stops and leaves the block ungraded if Codex reports
a missing code-mode host. Install the matching `codex-code-mode-host`
beside the Codex binary and repeat the block in a fresh directory.
The isolation check alone cannot confirm that Codex can run model tools.

Run `python3 bench/pilot_summary.py PATH_TO_RESULTS_JSON` to see per-arm
scores, elapsed time and tool counts. Add `--require-complete-usage` before
using the results for a token-cost decision. The command exits nonzero if
any stage lacks token counts.

Review the [live pilot results](PILOT_RESULT.md) before freezing the scored
protocol.

## Prepare scored fixture candidates

The [fixture generator](bench/scored_fixtures.py) creates four candidates per
family. Each has 48 historical cases, an original source snapshot, one
revised source and a private grading key. Solver selection depends on the
historical limits and the new policy. Pipeline diagnosis depends on the
historical dictionary and the original trace. Report reconciliation depends
on the historical register and its authority rule. Each has a tempting
alternative that the historical evidence rules out.

Generate a review copy in a private directory from the ledger skill directory:

```bash
fixture_parent=$(mktemp -d)
python3 bench/scored_fixtures.py --seed 42 --output "$fixture_parent/candidates.json"
```

Use the example seed to check the protocol. Choose a separate seed for the
scored fixtures and keep those fixtures and keys out of tuning. Review the
resulting questions and source dependencies before freezing the seed,
generator revision and fixture hash. Keep the fixture file outside the agent
workspace. The pilot launcher and standalone grader accept it through
`--fixtures-file`. The launcher records the hash of the exact bytes it
loaded. Use these commands for protocol checks until the instrumentation and
scoring gates are in place.

The [implementation plan](IMPLEMENTATION_PLAN.md) defines the decisions that
follow. The original [experiment](EXPERIMENT.md) and [result](RESULT.md)
remain the record of the first trial.
