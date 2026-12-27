# Identify a Claim by its first Phrasing

A Claim's id is the hash of the first wording anyone gave it. Later wordings
append as Phrasings and never change the id, because rewording a Claim does not
make a new Claim and its Proofs must not have to move. Two Agents who
independently write the same sentence still land on one row, so a retried write
after a dropped connection costs nothing.

## Consequences

- Writing a Claim is search then write. An Agent that fails to find the existing
  Claim writes a near-duplicate, and the Proofs of one assertion end up split
  across two rows.
- A meaning change dressed as a rephrasing is not detectable by any script. The
  only defence is that every Phrasing stays readable, with its author and
  reason, so an auditor can see what happened.

ADR 0020 changes how the search works: the store searches inside each save.
