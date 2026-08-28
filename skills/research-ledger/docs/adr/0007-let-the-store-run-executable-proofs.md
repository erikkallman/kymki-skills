# Let the store run executable Proofs, and never trust a stated verdict

For a Proof of kind `execution` the store runs the command and writes the Run
itself, recording exit code, output hash, input Artifact hashes, and an
environment fingerprint. An Agent may not state the verdict of an executed Run,
because an agent low on context that writes `pass` without running anything is
otherwise indistinguishable from one that did the work, and the value of the
whole store rests on that difference.

A `derivation`, a `citation`, and a `measurement` cannot be executed. An Agent
attests those, the Run records that it was attested, and attested Runs never
grade the same as executed ones.

## Consequences

- An executed Run without an environment fingerprint is a rumour with a
  timestamp. "Passed in August, fails in March" needs the fingerprint to be
  diagnosable at all.
- The store executes commands that live in the database. Anyone who can write to
  the database can run code on the machine that opens it. Never open a store you
  did not build. Sharing stores would require a sandbox, and that is a different
  project.
