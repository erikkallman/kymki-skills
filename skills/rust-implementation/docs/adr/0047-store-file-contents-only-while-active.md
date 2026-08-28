# Store file contents only while active

SQLite stores exact file contents only for active Proposed Changes and
Recovery Records. Each stored entry includes the repository-relative path,
file type, required permissions, and content hash. The database does not store
a complete copy of the repository.

When a Run finishes and no recovery is pending, the Coordination Tool removes
its stored file contents and temporary Worker Copies. It retains the Approved
Task, Work Plan, state changes, test and check evidence, decisions, and hashes
for later inspection.

Keeping active contents inside SQLite makes each immutable proposal and
recovery set transactional. Removing those contents afterward limits database
growth and duplicate source retention, at the cost of making an old Run
auditable by hashes and evidence rather than reconstructable from the
Coordination Database alone.
