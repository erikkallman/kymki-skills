# Write every timestamp with the database clock

Every timestamp is written by the database inside the INSERT and never supplied
by the caller. Agents are separate processes with skewed clocks, and both Lease
expiry and staleness compare times: an Agent whose clock runs slow could
otherwise hold a Lease past its end, or make a Stale Run look fresh.

## Consequences

An Agent that needs to record when something happened in the world, such as when
an instrument was read, records that in its own field, kept distinct from when
the row was written.
