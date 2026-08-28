# Append every write, update nothing

Several Agents write to one store at different times and cannot coordinate.
Every write is therefore an INSERT: Claims, Phrasings, Proofs, Runs, Artifacts,
Relevances, status changes, and Leases all append, and a state change is a row
that names the row it replaces. A unique index on the pair (subject, replaced
row) arbitrates, so the loser of a race gets a constraint violation and re-reads
instead of quietly overwriting the winner.

## Considered Options

Mutable rows with a version column and compare-and-swap. Rejected for two
reasons. An edited Proof silently invalidates every Run that already passed
against it, which is the same failure that content addressing exists to prevent.
And one exception to "every write is an INSERT" invites the second.

## Consequences

- No typo fixes. Rewording appends a Phrasing (see ADR 0003).
- Current state is a query, not a column. Cheap with an index, still a query.
- The store only grows, so it will need an archive rule.
- Conflicting judgments surface as errors a writer must handle, rather than
  last-write-wins picking one in silence.
