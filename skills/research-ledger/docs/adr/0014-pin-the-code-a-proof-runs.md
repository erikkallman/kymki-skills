# Pin the code a Proof runs

`inputs` pins the data a Proof reads, by hash. Nothing pinned the code, so an
Agent could register a script, edit it, and watch every Proof over it keep
passing. A verification system that passes over changed code has no product.

So a Run hashes every file its command names after the first, records those
hashes, and goes Stale when one of them changes or disappears.

## Considered Options

**Rehash inline Artifacts.** This is what the experiment report recommended and
it fixes nothing. An inline Artifact's bytes live in `artifact_bytes` under a
write-once trigger, so they cannot drift and `rehash` on one is true by
construction. The hole is one step over: the store holds a copy, the command
runs the original, and nothing compared them.

**Require every script to be a registered Artifact.** Closes the hole only for
scripts somebody remembered to register, which is the same discipline problem
this store exists to remove. It also leaves the copy-versus-original gap.

## Consequences

- The first element of a command is skipped. It is the interpreter or the
  program, `tools` already records its version, and hashing the binary would go
  Stale on every upgrade.
- A data file named on the command line is pinned too. It is usually already an
  input, and pinning it twice costs a hash and is never wrong.
- This pins the files named on the command line, not what those files import. A
  script whose imports moved still reads fresh. Stated here because a reader
  will otherwise assume more than it does.
- Code hashes sit inside the environment record, so no table changed and no
  store needs migrating.
