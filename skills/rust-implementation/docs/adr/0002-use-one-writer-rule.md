# Use one writer for the main working directory

Workers run at the same time in isolated Worker Copies and return Proposed
Changes, while only the Coordinator may modify the Main Working Directory. A
small SQLite database records work, dependencies, claims, starting file hashes,
and test results atomically; before applying a change, the Coordinator rejects
it if the starting state no longer matches. This gives up direct concurrent
editing and some throughput to prevent filesystem races without branches,
worktrees, or other Git operations.
