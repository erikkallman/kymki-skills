# Record provenance on the Artifact, not as a Proof

A four-hour benchmark supports five Claims. With one Proof per Claim (ADR 0004)
that benchmark would run five times, which is absurd. So the expensive command
is not a Proof at all: it is how an Artifact came to exist. The Artifact row
carries the command that made it, its input Artifact hashes, and its environment
fingerprint. Each of the five Claims then gets a cheap extraction Proof over
that one Artifact, exactly as ADR 0006 requires.

## Consequences

- A run that produces data and proves nothing is recorded as provenance, so no
  new entity appears for it.
- A Lease has to cover Artifact production as well as Proofs, because production
  is now the expensive thing worth not paying for twice.
