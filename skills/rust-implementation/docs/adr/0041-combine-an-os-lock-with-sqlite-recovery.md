# Combine an OS lock with SQLite recovery

The Coordination Tool uses two mechanisms with separate purposes:

- an operating-system file lock provides exclusive writer access during
  repository snapshot, apply, recovery, and final-verification operations; and
- SQLite stores durable Run state, file manifests, and Recovery Records.

The Writer Lock is held while a Worker Copy is scanned and copied, while a
Proposed Change is validated and applied, while interrupted files are restored,
and from the start of final verification through the atomic Run-finish state
change. It has no time-based expiry and another Coordinator cannot steal it.
The operating system releases it if its process exits.

After obtaining the lock, every Coordinator rechecks current SQLite state and
checks for an unfinished operation before acting. It restores unfinished file
writes first. A waiting Coordinator may report the recorded owner but cannot
infer that a live lock is stale, return a workflow `review` merely because the
lock is busy, or proceed without it.

Using only an expiring database lease could allow a paused process to resume
after another process had taken over. Using only a file lock would not record
what must be restored after a crash. The combination avoids both gaps for a
Local Agent Group, while direct writes by programs that ignore the lock remain
outside the Coordination Guarantee.
