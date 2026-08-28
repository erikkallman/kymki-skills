# Check the same proposal independently

After a Worker submits an immutable Proposed Change, the Coordinator starts the
required checks in parallel:

- Task Check and Rust Quality Check always run.
- Scientific Check runs for every mathematical, numerical, or statistical
  Work Slice.

The Work Plan records whether the Scientific Check is required. The Task
Checking Agent also inspects the actual proposal. If it finds relevant content
on an unmarked slice, it returns `review` and the Coordinator requires the
Scientific Check rather than silently accepting the missing mark.

Each Checking Agent receives the Approved Task, Work Slice, Proposed Change,
test evidence, documented repository rules, and only the Reference Guide needed
for its check. It cannot see another Checking Agent's result before submitting
its own.

Every Check Result records the Proposed Change's content hash. Any repair
creates a new proposal hash and invalidates all earlier results, so all required
checks run again.

This uses more checking work after even a small repair, but prevents approval
of content that was not actually reviewed and reduces anchoring between
independent checks.
