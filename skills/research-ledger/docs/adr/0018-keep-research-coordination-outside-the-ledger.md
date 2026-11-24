# Keep research coordination outside the ledger

Status — Accepted

The ledger lets one investigator establish a Claim and another inspect the
Proof, rerun it, or trace the Artifacts. The [first agent trial](../../RESULT.md)
found that the handoff worked, but its cost exceeded starting cold. Keep the
evidence model and test whether a separate coordinator earns its place.

## Decision

| Layer | Owns |
| --- | --- |
| `research-ledger` | Stable evidence IDs, append-only Claims, Proofs, Runs and provenance, evidence freshness and grading, explicit Hypothesis declarations, and retrieval. Proof leases prevent duplicate verification work. |
| Proposed `research-harness` | Research objectives and completion criteria, task dependencies and attempts, worker sessions and recovery, budgets and approvals, tool execution policy, synthesis, and the decision to stop or resume. |

A Hypothesis remains a falsifiable statement about evidence. An objective may
use several Hypotheses, and a probe may yield no Claim. The coordinator records
that attempt, including a result of `no_signal`, in its own state. The ledger
retains writer and session identifiers for provenance. Those identifiers and
Proof leases carry no worker scheduling semantics.

The coordinator uses public ledger operations and persists the returned IDs
with its attempts. On retry it reconciles committed writes before completing
the attempt, using a stable checkpoint key so a crash between the two stores
doesn't duplicate provenance. Useful observations must survive interruption at
the probe boundary. Budget exhaustion or a justified stop can leave a
Hypothesis open. A Hypothesis declaration never completes a research objective
on its own.

## Execution boundary

This decision narrows [ADR 0007](0007-let-the-store-run-executable-proofs.md).
The ledger remains responsible for evaluating Proof expectations from captured
results and preserving which Runs were executed or attested. Run data accepted
as executed must come from the trusted runner path and bind to the Proof,
approved command, working directory, inputs, and execution record.

The target for stored commands is inspection by default and explicit execution
through a trusted runner. Inspect the author, command, working directory, and
declared inputs before approving that exact request. An isolated runner must
enforce input, environment and network access, cap resources and output, and
clean up the process tree. If isolation is unavailable, autonomous execution
stays disabled. Explicitly invoked, locally trusted execution is a
compatibility path. Apply the same rules to wake checks and proof execution
through `observe`.

## Consequences

Keep the ledger independently usable and preserve stable IDs and historical
records across migrations. Start with one-machine recovery. Consult the
[assignment and attempt split](../../../rust-implementation/docs/adr/0056-separate-check-assignments-from-check-attempts.md)
and [recovery design](../../../rust-implementation/docs/adr/0041-combine-an-os-lock-with-sqlite-recovery.md)
already used in this repository before adding coordination state.

The [paired evaluation plan](../../EVALUATION_PLAN.md) governs expansion. A
failed value gate can leave the ledger as a standalone evidence tool.
