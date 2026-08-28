# Version storage, output, and hashes independently

The Coordination Tool versions its database schema, JSON Tool Results, proposal
hash, and Worker Snapshot hash as separate contracts. A representation changes
only its own version: storage migration does not force an output change, and a
new snapshot identity does not reinterpret hashes already stored for proposals.

Coordinator version two uses database schema version 2 and output schema
version 2. Existing proposal hashes remain proposal-hash version 1, while the
new canonical Worker and Proposal Snapshot identity begins at snapshot-hash
version 1. Database upgrades are explicit and transactional; they preserve
existing identifiers and hashes, and missing, unknown, or newer versions fail
closed.

Independent versions add several compatibility checks, but avoid coupling
unrelated changes and prevent a migration from silently changing the meaning of
durable evidence or proposal identity.
