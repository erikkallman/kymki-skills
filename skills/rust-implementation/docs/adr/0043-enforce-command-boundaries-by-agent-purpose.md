# Enforce command boundaries by agent purpose

The Coordination Tool exposes commands according to what each participating
agent needs to do:

- the Coordinator creates Runs, Work Slices, and Worker Copies; applies or
  restores Proposed Changes; and finishes Runs;
- a Worker records test evidence and packages a Proposed Change only for its
  assigned Work Slice; and
- a Checking Agent reads its assigned Proposed Change and records one Check
  Result with evidence.

Only Coordinator commands can obtain the Writer Lock or modify the Main Working
Directory. Worker and Checking Agent commands cannot perform those operations.
Every command validates the current SQLite state and rejects an invalid state
change.

These boundaries are workflow safeguards rather than protection against a
malicious local process, because all members of a Local Agent Group use the
same operating-system account. They make accidental cross-purpose actions
deterministically rejectable while keeping parallel status and evidence updates
safe through SQLite transactions.
