# Resolve review with continue, revise, or stop

When a Check Result or workflow condition produces `review`, the user chooses
one recorded outcome:

- `continue` records the decision that resolves the stated question without
  rewriting the historical `review` result as `pass`;
- `revise` gives direction to the Worker, which submits a new immutable
  Proposed Change for fresh checks; or
- `stop` ends the Run without applying the current proposal.

`continue` does not turn missing compiler or test evidence into `pass`.
Provisional Apply and final verification still require every command to run
successfully. It is also unavailable for deterministic safety conditions such
as a stale starting hash, an unsafe symbolic link, or an incomplete recovery;
those require a fresh Worker Copy, a corrected path, completed recovery, or
`stop`.

Every review is stored as a specific event. The decision resolves that event,
so later status checks cannot bypass an unresolved review or lose its evidence.
This preserves an explicit human decision point without making required
technical checks optional.
