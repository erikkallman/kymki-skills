# Purge bytes, and nothing else

Someone will capture an API key inside an Artifact, and append-only would keep
it forever. So the system has exactly one deletion: `purge` removes an
Artifact's bytes, keeps the hash, and appends a tombstone naming who purged it
and why. Claims, Proofs, Runs, and every other row are never deleted.

## Consequences

- Artifact bytes live in their own table, so the deletion touches nothing else
  and the rule stays checkable in one pass: no UPDATE anywhere, one DELETE, in
  purge.
- Runs resting on a purged Artifact go Stale under the existing rule. The store
  says the Artifact existed and its bytes are gone, rather than pretending it
  never existed.
