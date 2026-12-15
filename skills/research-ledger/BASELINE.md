# Research Ledger baseline

## Protocol frozen on 2026-12-14

Does saving evidence help a fresh session answer correctly and use fewer
tokens than starting over or reading notes? Run four solver tasks, four
pipeline tasks and four report tasks on Streamyboi, in that order. Within
each family, use IDs 01 through 04. This avoids starting every task in a
family with the same method. Rotate the shuffled methods once per task
with schedule seed 4818. Each method goes first four times.

Use source `9cefd212afeb35153b68006c340b6a5420db9b90` for the
[generator](bench/scored_fixtures.py), [prompts](bench/pilot_run.py),
[grader](bench/pilot_grade.py) and Ledger. Generate fixtures with seed
`2799727131`. Before launch we recomputed each answer from both snapshots
using the independent checks in [test_pilot.py](tests/test_pilot.py).
Each task has 48 historical cases and a revision that changes the answer.

| Private file | SHA-256 |
| --- | --- |
| Fixtures with keys | `5879a9696e67908244fbe3a27305c76cc9149080e65398140c9ac450819bccfd` |
| Schedule, settings and prompts | `43e5dabec00fae0696bdf7156a1e0a46187ecf7adb01c6daeda1851ffe8b54ba` |

Use Codex CLI 0.177.4 with `gpt-6.2-sol` and high reasoning effort.
Run 108 fresh sessions serially. Allow 240 seconds per session and use
the metered interruption. Retain all logs. Repeat a whole task after
an external fault. Count method failures and timeouts. Leave missing
usage unknown. Sum input (including cached tokens) and output across
all three sessions. Grade only the answer against the private key.

Apply the [published thresholds](EVALUATION_PLAN.md#pilot-and-decision-gates)
unchanged. Compare Ledger with each alternative on the same tasks.
Use 10,000 bootstrap samples with seed 4818, drawing four tasks with
replacement within each family. Report the 2.5th and 97.5th percentiles.
This comparison tests handoffs. Separate recovery tests cover durable writes.

## Results, 2026-12-15

All 36 answers scored 100. Every method identified the changed result,
the historical finding and the current sources on every task. Starting
over was fastest and used the fewest tokens on all 12 tasks. Ledger
took the longest and used the most tokens on all 12.

| Method | Median seconds per task | Total tokens | Tool calls |
| --- | ---: | ---: | ---: |
| Cold | 64.4 | 2,221,719 | 221 |
| Notes | 144.9 | 4,024,812 | 368 |
| Ledger | 317.7 | 13,939,977 | 902 |

Ledger passed the answer quality test and failed both cost comparisons.
We required at least 15% fewer tokens and at most 10% more time.
The table shows median ratios calculated within each task. A ratio
of 1 means the two methods used the same amount.

| Ledger compared with | Tokens | 95% interval for token ratio | Time |
| --- | ---: | ---: | ---: |
| Cold | 6.36× | 5.54–7.23× | 4.79× |
| Notes | 3.47× | 3.12–3.82× | 2.13× |

These intervals describe the 12 tasks. All tasks were small enough to
recompute from local files. The scores leave no room to measure a gain
in accuracy on harder work. Tokens include cached input and do not
measure fees.

### Where the time went

Each cell gives mean seconds per task and total tokens across 12 tasks.

| Stage | Cold | Notes | Ledger |
| --- | ---: | ---: | ---: |
| Build | 21.0 / 643,650 | 59.3 / 1,530,773 | 138.4 / 5,886,912 |
| Follow-up until interruption | 22.7 / 908,190 | 33.0 / 1,218,520 | 72.1 / 3,488,035 |
| Resume | 19.9 / 669,879 | 54.2 / 1,275,519 | 92.4 / 4,565,030 |

Creating the ledger added 79 seconds per task over Notes on average.
Even after setup, Ledger used 8,053,065 tokens across the remaining
sessions versus 2,494,039 for Notes. Removing setup alone would leave
a large gap. Measure the steps needed to record and retrieve evidence
before adding a coordinator.

### Results by task

Cells show elapsed seconds and tokens across all three sessions.
Family totals use unrounded times.

| Task | Cold | Notes | Ledger |
| --- | ---: | ---: | ---: |
| Solver 01 | 69.2 / 239,778 | 145.8 / 377,020 | 302.8 / 1,191,875 |
| Solver 02 | 73.1 / 176,359 | 144.0 / 247,604 | 341.7 / 1,361,423 |
| Solver 03 | 59.4 / 224,469 | 151.5 / 339,607 | 377.7 / 1,267,917 |
| Solver 04 | 64.7 / 201,854 | 141.2 / 338,019 | 316.8 / 1,292,490 |
| **Solver total** | 266.4 / 842,460 | 582.4 / 1,302,250 | 1,339.0 / 5,113,705 |
| Pipeline 01 | 64.8 / 178,105 | 152.6 / 321,479 | 327.0 / 1,125,241 |
| Pipeline 02 | 64.0 / 178,997 | 215.9 / 507,766 | 335.1 / 1,250,886 |
| Pipeline 03 | 73.0 / 155,748 | 161.6 / 317,495 | 318.6 / 1,284,065 |
| Pipeline 04 | 69.5 / 159,714 | 163.8 / 359,109 | 350.1 / 1,370,009 |
| **Pipeline total** | 271.3 / 672,564 | 693.8 / 1,505,849 | 1,330.8 / 5,030,201 |
| Reports 01 | 60.2 / 207,629 | 113.9 / 311,848 | 220.4 / 915,817 |
| Reports 02 | 60.6 / 177,506 | 134.0 / 321,506 | 231.9 / 916,925 |
| Reports 03 | 53.4 / 170,332 | 116.6 / 286,480 | 248.4 / 944,119 |
| Reports 04 | 51.6 / 151,228 | 118.0 / 296,879 | 264.1 / 1,019,210 |
| **Reports total** | 225.9 / 706,695 | 482.5 / 1,216,713 | 964.7 / 3,796,071 |

### Verification and exclusions

The provider reached its usage limit during the second pipeline task.
We excluded the entire partial attempt, including 149.7 seconds for
Notes and 263.8 seconds for Ledger. Its final token count was incomplete.
We kept the first five completed tasks and restarted task six in the
original order on December 15. We retained the failed logs on Streamyboi.

All 108 scored sessions stayed within budget. We checked their prompts
and source snapshots, verified all 36 interruptions against model usage
records and graded the saved answers again. No critical failures occurred.
These checks do not establish crash recovery between individual writes.

The [scored records](bench/baseline_results.json) omit answers, private
keys and raw logs. From the skill directory, run the following to reproduce
the scores, totals and paired comparisons from the recorded grades.

```bash
python3 bench/pilot_summary.py bench/baseline_results.json --require-complete-usage
python3 bench/paired_summary.py bench/baseline_results.json
```
