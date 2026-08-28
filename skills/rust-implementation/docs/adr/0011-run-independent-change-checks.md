# Run independent checks before applying a change

Every Proposed Change receives a Task Check and a Rust Quality Check, plus a
Scientific Check when it contains mathematical or numerical behavior. The
checks are read-only and run independently in parallel, and the Coordinator
keeps their results separate. This uses more agent work than one combined
review, but prevents task fit, code quality, and scientific validity from
masking one another.

The Work Plan must mark every mathematical, numerical, or statistical Work
Slice as scientific. If a Task Checking Agent finds such behavior on an
unmarked slice, it returns `review` so the Scientific Check cannot be skipped
silently.
