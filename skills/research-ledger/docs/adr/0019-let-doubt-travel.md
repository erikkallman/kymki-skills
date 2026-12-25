# Let doubt travel from a premise to its conclusion

On 2026-12-25 we saved finding A with an executed Proof, and finding B with a
derivation over A. Then the file behind A changed, its Proof failed, and we
retracted A. The ledger still called B supported at every step. A derivation went
stale only when somebody superseded its premise.

The ledger also could not answer the question that follows: what rests on this?
`show` on an Artifact, a file or a Claim listed nothing above it.

## The rule

A Claim stands as well as its best Proof. A derivation stands as well as its
weakest premise. So a derivation Run is:

- **fresh** while each premise is current and holds a fresh passing Run,
- **aged** when the weakest premise has only a measurement, because a conclusion
  cannot be firmer than its basis,
- **stale** in every other case. The reason names the premise.

The ledger works this out when somebody reads, as it does for every other kind
of Proof. Nothing is written when a premise falls, and a new pass restores the
conclusion.

Two Claims that rest on each other do not hold each other up. Every Claim starts
out stale and rises only on Proofs that already stand. Walking down the premises
and stopping at a Claim already seen gives answers that depend on where the walk
starts, so we did not do that.

## What rests on this

`show` on a Claim, an Artifact, a file or a cited source lists its `dependents`:
the Claims that rest on it directly, then the Claims above those. Each says
whether it is still supported.

A Proof uses a source when its command, inputs, watched paths, cited source or
measurement procedure name it as a whole word, or when one of its Runs read that
file or those bytes. A quote and the steps of a derivation do not count. They
often mention a source that the Claim does not rest on, as in "this replaces
memo-17".

The list has no cap, unlike the lists in a Dossier. A reader asks for it to learn
what falls, and a list cut short would say that the rest is safe.

## Consequences

- A conclusion over a premise that nobody proved now reads stale. It read as
  supported before, so an old ledger can lose support that it never had.
- The rule reads the lifecycle of a premise too, so a retraction reaches every
  conclusion above it.
- A premise that is not in the ledger makes the conclusion stale. The ledger does
  not refuse the write. We can change that if agents mistype IDs.
- A name match can list a Claim about another file with the same name. A longer
  path narrows it. We chose that over a rule that can leave a Claim out.
