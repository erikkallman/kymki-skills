# Use one SQLite database per project

Every write is an insert (ADR 0001), so nothing here needs a server. SQLite in
WAL mode carries several Agent processes on one machine, which is where Agents
run today.

Scope is one database per research project. Not one per Hypothesis, because a
Claim bears on many Hypotheses (ADR 0005) and a per-Hypothesis file throws that
reuse away. Not one global database, because the search that stops near-
duplicate Claims (ADR 0003) gets slower and noisier as unrelated subjects share
a file.

## Consequences

Postgres becomes the answer when Agents run on separate machines, and not
before. The port is a dialect swap: the append-only tables, the unique indexes
that arbitrate races, and the conditional inserts all carry over unchanged.
