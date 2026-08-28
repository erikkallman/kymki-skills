# Use tool-owned Proposal Snapshots and checker workspaces

When a Worker submits a proposal, the Coordination Tool captures one complete,
immutable, runnable Proposal Snapshot. Every check of that proposal starts from
the same snapshot, but each Check Attempt receives its own private Checker
Workspace containing a repository copy and the exact context artifacts needed
for that check.

The tool chooses, verifies, and cleans up both snapshot and workspace paths.
It durably claims each path before creating it and removes a path only after
proving that the matching claim owns it; an unowned or ambiguous collision is
left untouched and requires review.

Callers receive bounded, versioned descriptors containing paths, hashes, sizes,
and identifiers; they do not receive source bodies in Tool Results or choose an
extraction destination. Version-two Tool Results, including their trailing
newline, are limited to 16 KiB. A Checker Workspace prevents accidental sharing
between agents but is not an operating-system security sandbox.

This duplicates active repository data and requires explicit recovery and
cleanup, but it gives every checker the same runnable input without oversized
JSON responses, incomplete overlay reconstruction, or shared scratch files.
