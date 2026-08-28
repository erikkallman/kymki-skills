PRAGMA foreign_keys = ON;

BEGIN IMMEDIATE;

CREATE TABLE metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE runs (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    acceptance TEXT NOT NULL,
    plan TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    finished_at INTEGER
);

CREATE TABLE slices (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    behavior TEXT NOT NULL,
    test_boundary TEXT NOT NULL,
    focused_test TEXT NOT NULL,
    compiler_check TEXT NOT NULL,
    scientific INTEGER NOT NULL,
    state TEXT NOT NULL,
    worker_copy TEXT,
    worker_token_hash TEXT,
    repair_attempts INTEGER NOT NULL DEFAULT 0,
    current_proposal_id INTEGER
);

CREATE TABLE slice_dependencies (
    slice_id INTEGER NOT NULL REFERENCES slices(id),
    dependency_id INTEGER NOT NULL REFERENCES slices(id),
    PRIMARY KEY (slice_id, dependency_id),
    CHECK (slice_id <> dependency_id)
);

CREATE TABLE worker_manifest (
    slice_id INTEGER NOT NULL REFERENCES slices(id),
    path TEXT NOT NULL,
    kind TEXT NOT NULL,
    mode INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    worker_content_hash TEXT NOT NULL,
    PRIMARY KEY (slice_id, path)
);

CREATE TABLE evidence (
    id INTEGER PRIMARY KEY,
    slice_id INTEGER NOT NULL REFERENCES slices(id),
    kind TEXT NOT NULL,
    command TEXT NOT NULL,
    output TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE proposals (
    id INTEGER PRIMARY KEY,
    slice_id INTEGER NOT NULL REFERENCES slices(id),
    content_hash TEXT NOT NULL,
    commit_suggestion TEXT NOT NULL,
    generation INTEGER NOT NULL,
    state TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (slice_id, generation),
    UNIQUE (slice_id, content_hash)
);

CREATE TABLE proposal_files (
    proposal_id INTEGER NOT NULL REFERENCES proposals(id),
    path TEXT NOT NULL,
    base_kind TEXT,
    base_mode INTEGER,
    base_hash TEXT,
    new_kind TEXT,
    new_mode INTEGER,
    new_hash TEXT,
    new_content BLOB,
    PRIMARY KEY (proposal_id, path)
);

CREATE TABLE proposal_evidence (
    proposal_id INTEGER NOT NULL REFERENCES proposals(id),
    evidence_id INTEGER NOT NULL REFERENCES evidence(id),
    PRIMARY KEY (proposal_id, evidence_id)
);

CREATE TABLE check_assignments (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER NOT NULL REFERENCES proposals(id),
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (proposal_id, kind)
);

CREATE TABLE check_results (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL UNIQUE REFERENCES check_assignments(id),
    proposal_hash TEXT NOT NULL,
    outcome TEXT NOT NULL,
    evidence TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE review_decisions (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER REFERENCES proposals(id),
    review_event_id INTEGER,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE review_events (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    slice_id INTEGER REFERENCES slices(id),
    proposal_id INTEGER REFERENCES proposals(id),
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    message TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    resolved_at INTEGER
);

CREATE TABLE workflow_history (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    slice_id INTEGER REFERENCES slices(id),
    proposal_id INTEGER REFERENCES proposals(id),
    subject TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE recoveries (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER NOT NULL UNIQUE REFERENCES proposals(id),
    state TEXT NOT NULL,
    owner TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE recovery_files (
    recovery_id INTEGER NOT NULL REFERENCES recoveries(id),
    path TEXT NOT NULL,
    original_kind TEXT,
    original_mode INTEGER,
    original_hash TEXT,
    original_content BLOB,
    PRIMARY KEY (recovery_id, path)
);

CREATE TABLE operation_claims (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    run_id INTEGER REFERENCES runs(id),
    slice_id INTEGER REFERENCES slices(id),
    proposal_id INTEGER REFERENCES proposals(id),
    temporary_path TEXT,
    created_at INTEGER NOT NULL
);

CREATE TABLE apply_evidence (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER NOT NULL REFERENCES proposals(id),
    kind TEXT NOT NULL,
    command TEXT NOT NULL,
    output TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE final_evidence (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    kind TEXT NOT NULL,
    command TEXT NOT NULL,
    output TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE baseline_evidence (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    kind TEXT NOT NULL,
    command TEXT NOT NULL,
    output TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

INSERT INTO metadata(key, value) VALUES ('schema_version', '1');

INSERT INTO runs(id, task, acceptance, plan, state, created_at)
VALUES (
    101,
    'Sanitized migration task',
    'Preserve deterministic version-one state',
    'One sanitized Work Slice',
    'active',
    1700000000
);

INSERT INTO slices(
    id, run_id, behavior, test_boundary, focused_test, compiler_check,
    scientific, state, worker_copy, worker_token_hash, repair_attempts,
    current_proposal_id
) VALUES (
    201,
    101,
    'Return a deterministic value',
    'The public fixture function',
    'cargo test --lib --offline',
    'cargo check --all-targets --offline',
    0,
    'checking',
    NULL,
    NULL,
    0,
    301
);

INSERT INTO worker_manifest(
    slice_id, path, kind, mode, content_hash, worker_content_hash
) VALUES (
    201,
    'src/lib.rs',
    'file',
    420,
    'v1-base-file-hash',
    'v1-base-file-hash'
);

INSERT INTO evidence(id, slice_id, kind, command, output, outcome, created_at)
VALUES
    (401, 201, 'failing', 'cargo test --lib --offline', 'expected red', 'fail', 1700000010),
    (402, 201, 'passing', 'cargo test --lib --offline', 'expected green', 'pass', 1700000020),
    (403, 201, 'package', 'cargo test --all-targets --offline', 'package green', 'pass', 1700000030);

INSERT INTO proposals(
    id, slice_id, content_hash, commit_suggestion, generation, state, created_at
) VALUES (
    301,
    201,
    'v1-proposal-hash',
    'Return the deterministic value',
    1,
    'checking',
    1700000040
);

INSERT INTO proposal_files(
    proposal_id, path, base_kind, base_mode, base_hash,
    new_kind, new_mode, new_hash, new_content
) VALUES (
    301,
    'src/lib.rs',
    'file',
    420,
    'v1-base-file-hash',
    'file',
    420,
    'v1-new-file-hash',
    CAST('pub fn value() -> i32 { 2 }' AS BLOB)
);

INSERT INTO proposal_evidence(proposal_id, evidence_id)
VALUES (301, 401), (301, 402), (301, 403);

INSERT INTO check_assignments(id, proposal_id, kind, state, created_at)
VALUES
    (501, 301, 'task', 'submitted', 1700000050),
    (502, 301, 'rust', 'assigned', 1700000060);

INSERT INTO check_results(
    id, assignment_id, proposal_hash, outcome, evidence, created_at
) VALUES (
    601,
    501,
    'v1-proposal-hash',
    'pass',
    'sanitized task check passed',
    1700000070
);

INSERT INTO workflow_history(
    id, run_id, slice_id, proposal_id, subject,
    from_state, to_state, reason, created_at
) VALUES (
    701,
    101,
    201,
    301,
    'proposal',
    NULL,
    'checking',
    'sanitized version-one fixture',
    1700000040
);

COMMIT;
