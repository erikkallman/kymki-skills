# Find the widest disagreements, not every one

The Dossier used to compare every pair of quantity Claims sharing a name, then
slice the answer down to five. That cost the square of the store: 13.73 seconds
at 800 Claims, all of it to produce a list of five.

Within one name and unit, the Claim with the largest lower bound is the outlier.
The Claims whose upper bound falls below it are the ones it contradicts, and
sorting finds them in one pass. Those are the widest disagreements, which are
the ones worth putting in front of a reader.

## Consequences

- Entry is no longer quadratic. 800 quantity Claims cost 0.13 seconds.
- The candidates all involve the outlier. A second, separate cluster of
  disagreement goes unreported until the first is resolved. The old scan did not
  report it either: it reported the first five pairs it happened to walk past,
  which is worse, because it was arbitrary rather than ordered.
- Candidates were never a complete list and are still not one. They are a
  capped view, and a declared Contradiction remains the way to record a conflict
  as a fact.

## The rest of what entry cost

Two other things made entry slow and neither needed a decision, only a fix.
`run_state` recomputed the environment fingerprint per Run, which shells out to
`git rev-parse`, so ten Runs meant twenty subprocesses. The commit and tool
lookups now come from a cache the Ledger holds. That cache lives as long as the
Ledger object, which in the command line is one command; a long-lived process
would have to clear it when the repository moves.

The Dossier also asked for each Run's state twice, once through the grade and
once for the stale list. One read now shares one memo.

Entry stays linear in the Claims bearing on the Hypothesis, because `counts` and
`evidence` are counts over all of them. A count computed from a sample would
sometimes be wrong, which is worse than a count that costs a query.
