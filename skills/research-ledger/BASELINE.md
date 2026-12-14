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
