# Refuse automatic text merges

Before applying a Proposed Change, the Coordination Tool compares every target
file with the state seen by its Worker:

- a changed or deleted file must have the same content hash;
- a new file's path must still be absent; and
- a path whose kind changed, such as file to directory, is a mismatch.

Any mismatch produces `review` and requires a fresh Worker Copy. The tool does
not attempt an automatic text merge.

This is a deterministic safety result, so `continue` cannot reuse the stale
proposal. The available choices are to create a fresh Worker Copy and proposal
or to stop the Run.

Workers whose target files do not overlap may still finish and be applied in
either order. Refusing automatic merging gives up some unattended progress but
avoids silently combining changes whose meaning the deterministic tool cannot
judge.
