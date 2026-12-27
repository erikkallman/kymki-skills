# Put Canonical Names in the Claim id

ADR 0003 made a Claim's id the hash of its first Phrasing. That is not enough.
A quantity Claim's body carries numbers and no subject, so two measurements of
different things hashed alike. They merged into one row, their Canonical Names
merged onto the survivor, and the second writer's Falsifier and Restatement were
dropped by `INSERT OR IGNORE` without a word. Append-only made all of it
permanent.

The id is now the hash of the form, the canonical body, and the sorted Canonical
Names. The Names say what a Claim is about, so they belong in what makes two
writings the same Claim.

Separately, a second write that disagrees about the Falsifier or the Restatement
is refused and told why, instead of being ignored. Identical values stay free,
so a retry still costs nothing.

## Considered Options

**Put the Restatement in the id.** It carries the subject for a non-prose Claim.
Rejected: two Agents word a sentence differently, so every Claim would split and
the duplicate problem would move rather than go.

**Leave the id alone and refuse the merge.** The store would have to guess which
of two identical bodies meant which subject, and it has nothing to guess with.

## Consequences

Two Claims that are really one can now split, when Agents tag them with
different Names. That is the failure the search gate exists to catch, and a
duplicate is visible and fixable. The failure it replaces was silent and
permanent. Splitting is the cheaper mistake, and this ADR trades toward it
deliberately.

A Claim written before this change keeps its old id. Nothing rehashes history.

ADR 0020 changes how the search works: the store searches inside each save.
