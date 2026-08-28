# Let review take priority over fail

The Coordinator waits for all required Check Results and combines them in this
order:

1. if any result is `review`, pause for the user and show every finding;
2. otherwise, if any result is `fail`, return the Proposed Change to its Worker
   for a Repair Attempt; and
3. proceed only when every failure has been repaired and every review event has
   a recorded resolution.

A requested user decision may change the correct repair, so automatic repair
does not begin while any `review` remains unresolved. Findings from lower-
priority results are retained and shown rather than discarded. A `continue`
decision resolves its specific event without rewriting the historical result
as `pass`.
