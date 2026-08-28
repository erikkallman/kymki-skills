# Identify an Artifact by its bytes

An Artifact's identity is the hash of its content. A path or a URL records where
a copy lives and never identifies it, because a Claim that rests on a path keeps
its passing Run after someone overwrites that path, and is then false with no
signal anywhere in the store.

## Consequences

- The store keeps bytes only below a size threshold. Above it, the store keeps
  the hash and a locator, and can re-hash the locator to detect drift.
- Point-in-time correctness is free, since a hash already fixes a point in time.
  This is why the store is not a feature store, and why the word is banned in
  `CONTEXT.md`.
- Data that was never captured cannot be pointed at. An Agent that wants to
  claim something about a file must hash it first.
