# Bind passing evidence to Worker Snapshots

Every passing and package evidence record is bound to a versioned Worker
Snapshot: a canonical manifest of the coordinated Worker Copy's paths, entry
kinds, modes, file contents, and link targets. A proposal may use only an
ordered passing/package pair recorded after the previous proposal generation's
evidence watermark. Both records and the resulting immutable Proposal Snapshot
must have the same snapshot hash.

Each slice has exactly one historical failing record, which may be reused
across repairs. Passing and package pairs are generation-specific:
pre-recording unused pairs or changing submitted content after recording either
one cannot authorize a later proposal.

This binds claimed success to the exact content being proposed rather than
merely to a command string or an unused database row. It does not prove that a
Worker truthfully executed the reported command; command execution remains
outside this filesystem-integrity guarantee.
