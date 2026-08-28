# Attach Relevance to the pair, not the Claim

Direction belongs to a Claim and a Hypothesis together, never to the Claim
alone: the measurement that supports "the preconditioner works" refutes "the
failure is numerical". A Relevance row holds the pair and one direction, so one
Claim can bear on many Hypotheses while its Proofs stay in one place.

## Consequences

- Work done once counts everywhere it applies. Under the rejected alternative,
  an Agent proving the same sentence for a second Hypothesis writes it again,
  and the corroboration count that ADR 0004 exists to produce is destroyed by
  the split.
- A Claim can now exist attached to nothing. A rule handles that rather than the
  schema: a Claim enters with at least one Relevance and may gain more.
