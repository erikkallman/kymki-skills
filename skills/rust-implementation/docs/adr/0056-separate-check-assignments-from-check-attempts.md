# Separate Check Assignments from Check Attempts

A Check Assignment is the durable obligation to perform one check kind for one
proposal. A Check Attempt is a replaceable authorization to satisfy that
obligation, with its own identifier, issue time, state, and private workspace.
Checker commands authorize the current attempt rather than the logical
assignment.

Each proposal has exactly one logical assignment for each required check kind.

At most one attempt per assignment may be authorized to record a result.
Replacement prepares a new attempt while the old attempt remains usable, then
atomically either accepts a result from the old attempt or revokes it and
promotes the replacement. Exactly one side of that race can win. Attempt age is
reported for coordination but does not prove agent liveness and does not cause
automatic expiry.

Keeping these identities separate preserves one logical requirement while
making stale checker credentials invalid. Updating an assignment in place
would leave its old identifier authorized, while inserting another assignment
would misrepresent one obligation as two.
