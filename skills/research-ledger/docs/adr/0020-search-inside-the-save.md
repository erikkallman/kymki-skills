# Search inside the save, and stop asking the Agent to

ADR 0003 made writing a Claim "search then write", and the store refused a write
without a fresh search token. The rule did not do its job. In two ledgers of
real research, 308 of 400 Claims were written within two seconds of their
search. One script held both, and nobody read the answer. The record then said
that a search had been made, and suggested that somebody had looked.

It also left a race. Two Agents search, neither finds anything, and both write.
Eight Agents that wrote one finding in different words at the same moment missed
all 700 of 700 pairs.

The store now searches for every Claim itself, inside the transaction that
writes it. Only one writer holds the lock, so the later of two Agents is always
shown the earlier. The save returns the three closest Claims with their state,
and the store keeps the ten closest with the search. The save never stops for
them: in the 25 most similar pairs of those two ledgers, none was a duplicate.

## Considered Options

**Keep the rule.** It costs a step, and it records a look that did not happen.

**Make the search optional.** Some Claims would have one and some not, and it
would depend on the Agent. That is neither predictable nor traceable.

**Turn it off.** Then nobody learns of a similar Claim, although the search
costs about 4 ms.

**Stop until the Agent has read the result.** 396 of the 400 Claims had some
similar one, so almost every save would stop. Between the reading and the write
the race would be back. The preview of a command does show similar Claims,
because the Agent stops there anyway.

## Consequences

- An Agent learns of a duplicate after its own save. It adds its Proof to the
  older Claim and lets that one replace the new one. Only the later Agent is told.
- One finding in very different words, under other names, can still end up as
  two Claims (ADR 0015).
- A save sent again by the same Agent in the same Session writes nothing new and
  gives the same answer. The token used to do this.
- `search` stays, as the way to find a Claim by its words. `record` still takes
  its token, so older scripts work. The store searches for those saves as well.
- A search made by the store has a token that starts with `s_`, or ends with
  `_save` when the Agent gave a token of its own. So the record shows who looked.
