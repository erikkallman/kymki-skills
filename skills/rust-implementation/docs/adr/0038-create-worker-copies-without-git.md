# Create Worker Copies without Git

The Coordination Tool creates each Worker Copy as an ordinary filesystem copy
in a temporary directory while holding the Writer Lock. It first recovers any
interrupted write, then scans, hashes, copies, and records the snapshot before
releasing the lock. This prevents a concurrent accepted change from producing
a mixed snapshot.

The copy excludes `.git`, Rust `target` directories, and Coordination Tool
state. A safe relative symbolic link remains relative. An absolute symbolic
link to an included repository path is rewritten to the matching path inside
the Worker Copy so it cannot write back into the Main Working Directory. A
broken link, a link outside the repository, or a link into an excluded path
produces `review` before a Worker starts.

This gives Workers isolated files while preserving the current working
directory, including files not recorded by version control. It uses more disk
space and copy time than hard links or worktrees, but prevents Worker writes
from changing the Main Working Directory through shared file data. The tool
does not invoke Git.
