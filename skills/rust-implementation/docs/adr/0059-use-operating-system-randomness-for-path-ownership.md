# Use operating-system randomness for path ownership

Directory ownership claims use random bytes supplied by the operating system,
through the narrowly scoped `getrandom` crate, for both the persistent database
instance identifier and each operation nonce. Process IDs and timestamps may
help diagnostics but are predictable and collision-prone, so they cannot prove
that a path belongs to an operation. If secure randomness is unavailable, the
tool fails before creating a claim or directory; it has no weaker fallback.

This adds one small direct dependency and its platform bindings, but makes an
ownership marker meaningful across processes, repositories, crashes, and copied
databases. The reviewed crate is pinned by `Cargo.lock`, uses no optional
features here, and is licensed under MIT or Apache-2.0.
