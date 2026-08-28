# Use one coordination database per repository

Every Run in a repository shares one SQLite Coordination Database. Separate
databases would let two Coordinators apply changes without seeing one another;
the shared database provides one place to claim work and enforce the One-Writer
Rule across all Approved Tasks. This couples Runs to a repository-level state
file, but each Run remains independently identifiable and inspectable after it
reaches a terminal state.
