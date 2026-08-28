use super::*;

const LEGACY_DATABASE_SCHEMA_VERSION: &str = "1";
const LEGACY_SCHEMA_KEY: &str = "schema_version";
const DATABASE_SCHEMA_KEY: &str = "database_schema_version";
const DATABASE_INSTANCE_UUID_KEY: &str = "database_instance_uuid";
static DATABASE_OPEN_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DatabaseDisposition {
    Fresh,
    V1,
    V2,
}

// Tables whose shape is unchanged between database schema versions one and two.
// Version-specific tables are deliberately separate so migration never relies
// on CREATE TABLE IF NOT EXISTS to repair or infer an existing schema.
const COMMON_SCHEMA: &str = "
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
";

const V1_VERSIONED_SCHEMA: &str = "
    CREATE TABLE check_results (
        id INTEGER PRIMARY KEY,
        assignment_id INTEGER NOT NULL UNIQUE REFERENCES check_assignments(id),
        proposal_hash TEXT NOT NULL,
        outcome TEXT NOT NULL,
        evidence TEXT NOT NULL,
        created_at INTEGER NOT NULL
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
";

const V2_VERSIONED_SCHEMA: &str = "
    CREATE TRIGGER slices_current_proposal_insert
    BEFORE INSERT ON slices
    WHEN NEW.current_proposal_id IS NOT NULL
         AND NOT EXISTS (
             SELECT 1 FROM proposals p
             WHERE p.id = NEW.current_proposal_id AND p.slice_id = NEW.id
         )
    BEGIN
        SELECT RAISE(ABORT, 'current proposal must belong to its Work Slice');
    END;

    CREATE TRIGGER slices_current_proposal_update
    BEFORE UPDATE OF current_proposal_id ON slices
    WHEN NEW.current_proposal_id IS NOT NULL
         AND NOT EXISTS (
             SELECT 1 FROM proposals p
             WHERE p.id = NEW.current_proposal_id AND p.slice_id = NEW.id
         )
    BEGIN
        SELECT RAISE(ABORT, 'current proposal must belong to its Work Slice');
    END;

    CREATE TRIGGER proposals_current_slice_update
    BEFORE UPDATE OF slice_id ON proposals
    WHEN EXISTS (
        SELECT 1 FROM slices s
        WHERE s.current_proposal_id = OLD.id AND s.id <> NEW.slice_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'current proposal must remain with its Work Slice');
    END;

    CREATE TRIGGER proposals_current_delete
    BEFORE DELETE ON proposals
    WHEN EXISTS (SELECT 1 FROM slices s WHERE s.current_proposal_id = OLD.id)
    BEGIN
        SELECT RAISE(ABORT, 'current proposal must not be deleted');
    END;

    CREATE TABLE check_attempts (
        id INTEGER PRIMARY KEY,
        assignment_id INTEGER NOT NULL REFERENCES check_assignments(id),
        state TEXT NOT NULL CHECK (
            state IN ('staging', 'assigned', 'revoked', 'submitted', 'aborted')
        ),
        created_at INTEGER NOT NULL,
        completed_at INTEGER,
        workspace_path TEXT,
        replaced_by_attempt_id INTEGER REFERENCES check_attempts(id),
        reason TEXT,
        UNIQUE(id, assignment_id),
        FOREIGN KEY(replaced_by_attempt_id, assignment_id)
            REFERENCES check_attempts(id, assignment_id)
    );

    CREATE UNIQUE INDEX check_attempts_one_staging
        ON check_attempts(assignment_id) WHERE state = 'staging';
    CREATE UNIQUE INDEX check_attempts_one_assigned
        ON check_attempts(assignment_id) WHERE state = 'assigned';

    CREATE TABLE check_results (
        id INTEGER PRIMARY KEY,
        assignment_id INTEGER NOT NULL UNIQUE REFERENCES check_assignments(id),
        attempt_id INTEGER NOT NULL UNIQUE REFERENCES check_attempts(id),
        proposal_hash TEXT NOT NULL,
        outcome TEXT NOT NULL,
        evidence TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        FOREIGN KEY(attempt_id, assignment_id)
            REFERENCES check_attempts(id, assignment_id)
    );

    CREATE TABLE operation_claims (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id),
        slice_id INTEGER REFERENCES slices(id),
        proposal_id INTEGER REFERENCES proposals(id),
        attempt_id INTEGER REFERENCES check_attempts(id),
        temporary_path TEXT,
        ownership_nonce TEXT,
        created_at INTEGER NOT NULL
    );

    CREATE TABLE evidence_snapshots (
        evidence_id INTEGER PRIMARY KEY REFERENCES evidence(id),
        algorithm TEXT NOT NULL,
        snapshot_hash TEXT NOT NULL
    );

    CREATE TABLE proposal_preparations (
        id INTEGER PRIMARY KEY,
        slice_id INTEGER NOT NULL REFERENCES slices(id),
        generation INTEGER NOT NULL,
        content_hash TEXT NOT NULL,
        operation_id INTEGER NOT NULL UNIQUE REFERENCES operation_claims(id),
        created_at INTEGER NOT NULL,
        UNIQUE (slice_id, generation),
        UNIQUE (slice_id, content_hash)
    );

    CREATE TABLE proposal_preparation_files (
        preparation_id INTEGER NOT NULL REFERENCES proposal_preparations(id),
        path TEXT NOT NULL,
        base_kind TEXT,
        base_mode INTEGER,
        base_hash TEXT,
        new_kind TEXT,
        new_mode INTEGER,
        new_hash TEXT,
        new_content BLOB,
        PRIMARY KEY (preparation_id, path)
    );

    CREATE TABLE proposal_preparation_evidence (
        preparation_id INTEGER NOT NULL REFERENCES proposal_preparations(id),
        evidence_id INTEGER NOT NULL REFERENCES evidence(id),
        PRIMARY KEY (preparation_id, evidence_id)
    );

    CREATE TABLE proposal_snapshots (
        proposal_id INTEGER PRIMARY KEY REFERENCES proposals(id),
        algorithm TEXT NOT NULL,
        snapshot_hash TEXT NOT NULL,
        relative_path TEXT NOT NULL UNIQUE,
        origin TEXT NOT NULL,
        created_at INTEGER NOT NULL
    );

    CREATE TABLE proposal_snapshot_entries (
        proposal_id INTEGER NOT NULL REFERENCES proposal_snapshots(proposal_id),
        path TEXT NOT NULL,
        kind TEXT NOT NULL,
        mode INTEGER NOT NULL,
        content_hash TEXT NOT NULL,
        logical_link_target TEXT,
        PRIMARY KEY (proposal_id, path)
    );

    CREATE TABLE legacy_worker_copy_sources (
        slice_id INTEGER PRIMARY KEY REFERENCES slices(id),
        absolute_path TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'importing', 'review', 'imported')),
        imported_path TEXT
    );

    CREATE TABLE run_plan_revisions (
        run_id INTEGER NOT NULL REFERENCES runs(id),
        revision INTEGER NOT NULL,
        plan TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (run_id, revision)
    );
";

fn initialize_or_migrate_database(connection: &mut Connection) -> Result<()> {
    let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let schema_objects = schema_objects(&transaction)?;
    if schema_objects.is_empty() {
        bootstrap_v2(&transaction)?;
    } else {
        if !schema_objects.iter().any(|name| name == "table:metadata") {
            return Err(Error::Invalid(format!(
                "coordination database is nonempty but has no schema version metadata; refusing to infer a version from objects {schema_objects:?}"
            )));
        }
        let current: Option<String> = transaction
            .query_row(
                "SELECT value FROM metadata WHERE key = ?1",
                [DATABASE_SCHEMA_KEY],
                |row| row.get(0),
            )
            .optional()?;
        let legacy: Option<String> = transaction
            .query_row(
                "SELECT value FROM metadata WHERE key = ?1",
                [LEGACY_SCHEMA_KEY],
                |row| row.get(0),
            )
            .optional()?;
        match (current.as_deref(), legacy.as_deref()) {
            (Some(DATABASE_SCHEMA_VERSION), None) => {
                validate_metadata_keys(
                    &transaction,
                    &[DATABASE_SCHEMA_KEY, DATABASE_INSTANCE_UUID_KEY],
                    "version two",
                )?;
                let instance_uuid: String = transaction.query_row(
                    "SELECT value FROM metadata WHERE key = ?1",
                    [DATABASE_INSTANCE_UUID_KEY],
                    |row| row.get(0),
                )?;
                validate_hex_identifier("database instance UUID", &instance_uuid, 32)?;
                validate_v2_schema(&transaction)?;
            }
            (Some(version), None) => {
                return Err(Error::Invalid(format!(
                    "coordination database schema {version:?} is incompatible with tool database schema {DATABASE_SCHEMA_VERSION:?}"
                )))
            }
            (None, Some(LEGACY_DATABASE_SCHEMA_VERSION)) => {
                validate_metadata_keys(&transaction, &[LEGACY_SCHEMA_KEY], "version one")?;
                migrate_v1_to_v2(&transaction)?;
            }
            (None, Some(version)) => {
                return Err(Error::Invalid(format!(
                    "legacy coordination database schema {version:?} is not the exact supported migration source {LEGACY_DATABASE_SCHEMA_VERSION:?}"
                )))
            }
            (Some(_), Some(_)) => {
                return Err(Error::Invalid(
                    "coordination database contains both legacy and current schema version metadata; refusing an ambiguous version"
                        .to_owned(),
                ))
            }
            (None, None) => {
                return Err(Error::Invalid(
                    "coordination database has a metadata table but no database schema version; refusing to infer a version"
                        .to_owned(),
                ))
            }
        }
    }
    foreign_key_check(&transaction)?;
    transaction.commit()?;
    Ok(())
}

fn preflight_database(connection: &Connection) -> Result<DatabaseDisposition> {
    let schema_objects = schema_objects(connection)?;
    if schema_objects.is_empty() {
        return Ok(DatabaseDisposition::Fresh);
    }
    if !schema_objects.iter().any(|name| name == "table:metadata") {
        return Err(Error::Invalid(format!(
            "coordination database is nonempty but has no schema version metadata; refusing to infer a version from objects {schema_objects:?}"
        )));
    }
    let current: Option<String> = connection
        .query_row(
            "SELECT value FROM metadata WHERE key = ?1",
            [DATABASE_SCHEMA_KEY],
            |row| row.get(0),
        )
        .optional()?;
    let legacy: Option<String> = connection
        .query_row(
            "SELECT value FROM metadata WHERE key = ?1",
            [LEGACY_SCHEMA_KEY],
            |row| row.get(0),
        )
        .optional()?;
    match (current.as_deref(), legacy.as_deref()) {
        (Some(DATABASE_SCHEMA_VERSION), None) => {
            validate_metadata_keys(
                connection,
                &[DATABASE_SCHEMA_KEY, DATABASE_INSTANCE_UUID_KEY],
                "version two",
            )?;
            let instance_uuid: String = connection.query_row(
                "SELECT value FROM metadata WHERE key = ?1",
                [DATABASE_INSTANCE_UUID_KEY],
                |row| row.get(0),
            )?;
            validate_hex_identifier("database instance UUID", &instance_uuid, 32)?;
            let expected = schema_signature(COMMON_SCHEMA, V2_VERSIONED_SCHEMA)?;
            validate_schema_signature(connection, &expected, "version two")?;
            Ok(DatabaseDisposition::V2)
        }
        (None, Some(LEGACY_DATABASE_SCHEMA_VERSION)) => {
            validate_metadata_keys(connection, &[LEGACY_SCHEMA_KEY], "version one")?;
            let expected = schema_signature(COMMON_SCHEMA, V1_VERSIONED_SCHEMA)?;
            validate_schema_signature(connection, &expected, "version one")?;
            validate_v1_domain_data(connection)?;
            validate_v1_pending_work(connection)?;
            foreign_key_check(connection)?;
            Ok(DatabaseDisposition::V1)
        }
        (Some(version), None) => Err(Error::Invalid(format!(
            "coordination database schema {version:?} is incompatible with tool database schema {DATABASE_SCHEMA_VERSION:?}"
        ))),
        (None, Some(version)) => Err(Error::Invalid(format!(
            "legacy coordination database schema {version:?} is not the exact supported migration source {LEGACY_DATABASE_SCHEMA_VERSION:?}"
        ))),
        (Some(_), Some(_)) => Err(Error::Invalid(
            "coordination database contains both legacy and current schema version metadata; refusing an ambiguous version".to_owned(),
        )),
        (None, None) => Err(Error::Invalid(
            "coordination database has a metadata table but no database schema version; refusing to infer a version".to_owned(),
        )),
    }
}

fn bootstrap_v2(transaction: &Transaction<'_>) -> Result<()> {
    transaction.execute_batch(COMMON_SCHEMA)?;
    transaction.execute_batch(V2_VERSIONED_SCHEMA)?;
    transaction.execute(
        "INSERT INTO metadata(key, value) VALUES (?1, ?2)",
        params![DATABASE_SCHEMA_KEY, DATABASE_SCHEMA_VERSION],
    )?;
    transaction.execute(
        "INSERT INTO metadata(key, value) VALUES (?1, ?2)",
        params![DATABASE_INSTANCE_UUID_KEY, secure_random_hex(16)?],
    )?;
    validate_v2_schema(transaction)
}

fn migrate_v1_to_v2(transaction: &Transaction<'_>) -> Result<()> {
    validate_v1_schema(transaction)?;
    validate_v1_domain_data(transaction)?;
    validate_v1_pending_work(transaction)?;
    foreign_key_check(transaction)?;

    transaction.execute_batch(
        "
        ALTER TABLE check_results RENAME TO check_results_v1;
        ALTER TABLE operation_claims RENAME TO operation_claims_v1;
        ",
    )?;
    transaction.execute_batch(V2_VERSIONED_SCHEMA)?;
    transaction.execute(
        "INSERT INTO legacy_worker_copy_sources(
            slice_id, absolute_path, state, imported_path
         )
         SELECT id, worker_copy, 'pending', NULL
         FROM slices WHERE worker_copy IS NOT NULL",
        [],
    )?;
    transaction.execute(
        "UPDATE slices SET worker_copy = NULL WHERE worker_copy IS NOT NULL",
        [],
    )?;

    // The bridge preserves every v1 assignment/result ID and keeps output-v1
    // checker commands functional against the stricter v2 result schema.
    let impossible_assignments: i64 = transaction.query_row(
        "SELECT COUNT(*)
         FROM check_assignments a
         LEFT JOIN check_results_v1 r ON r.assignment_id = a.id
         WHERE a.state NOT IN ('assigned', 'submitted', 'stopped')
            OR (r.id IS NOT NULL AND a.state <> 'submitted')
            OR (r.id IS NULL AND a.state = 'submitted')",
        [],
        |row| row.get(0),
    )?;
    if impossible_assignments != 0 {
        return Err(Error::Invalid(format!(
            "cannot migrate database schema 1: {impossible_assignments} check assignment(s) have an impossible state/result combination"
        )));
    }
    transaction.execute(
        "INSERT INTO check_attempts(
            id, assignment_id, state, created_at, completed_at, reason
         )
         SELECT a.id, a.id,
                CASE
                    WHEN r.id IS NOT NULL THEN 'submitted'
                    WHEN a.state = 'assigned'
                         AND s.current_proposal_id = p.id
                         AND run.state = 'active'
                         AND (
                             (p.state = 'checking' AND s.state = 'checking')
                             OR (
                                 a.kind = 'scientific'
                                 AND s.scientific = 1
                                 AND p.state = 'review'
                                 AND s.state = 'review'
                                 AND EXISTS (
                                     SELECT 1 FROM review_events e
                                     WHERE e.proposal_id = p.id
                                       AND e.kind = 'check-review'
                                       AND e.state = 'open'
                                 )
                             )
                         )
                    THEN 'assigned'
                    ELSE 'revoked'
                END,
                a.created_at, r.created_at,
                CASE
                    WHEN r.id IS NOT NULL THEN 'submitted before database-v1 migration'
                    WHEN a.state = 'assigned'
                         AND s.current_proposal_id = p.id
                         AND run.state = 'active'
                         AND (
                             (p.state = 'checking' AND s.state = 'checking')
                             OR (
                                 a.kind = 'scientific'
                                 AND s.scientific = 1
                                 AND p.state = 'review'
                                 AND s.state = 'review'
                                 AND EXISTS (
                                     SELECT 1 FROM review_events e
                                     WHERE e.proposal_id = p.id
                                       AND e.kind = 'check-review'
                                       AND e.state = 'open'
                                 )
                             )
                         )
                    THEN 'outstanding database-v1 assignment'
                    ELSE 'terminal or stale database-v1 assignment'
                END
         FROM check_assignments a
         JOIN proposals p ON p.id = a.proposal_id
         JOIN slices s ON s.id = p.slice_id
         JOIN runs run ON run.id = s.run_id
         LEFT JOIN check_results_v1 r ON r.assignment_id = a.id",
        [],
    )?;
    transaction.execute(
        "INSERT INTO check_results(
            id, assignment_id, attempt_id, proposal_hash,
            outcome, evidence, created_at
         )
         SELECT id, assignment_id, assignment_id, proposal_hash,
                outcome, evidence, created_at
         FROM check_results_v1",
        [],
    )?;
    transaction.execute(
        "INSERT INTO run_plan_revisions(run_id, revision, plan, created_at)
         SELECT id, 1, plan, created_at FROM runs",
        [],
    )?;
    transaction.execute_batch(
        "
        DROP TABLE check_results_v1;
        DROP TABLE operation_claims_v1;
        ",
    )?;
    transaction.execute("DELETE FROM metadata WHERE key = ?1", [LEGACY_SCHEMA_KEY])?;
    transaction.execute(
        "INSERT INTO metadata(key, value) VALUES (?1, ?2)",
        params![DATABASE_SCHEMA_KEY, DATABASE_SCHEMA_VERSION],
    )?;
    transaction.execute(
        "INSERT INTO metadata(key, value) VALUES (?1, ?2)",
        params![DATABASE_INSTANCE_UUID_KEY, secure_random_hex(16)?],
    )?;
    validate_v2_schema(transaction)
}

fn validate_v1_pending_work(connection: &Connection) -> Result<()> {
    let operation_claims: i64 =
        connection.query_row("SELECT COUNT(*) FROM operation_claims", [], |row| {
            row.get(0)
        })?;
    let recoveries: i64 =
        connection.query_row("SELECT COUNT(*) FROM recoveries", [], |row| row.get(0))?;
    if operation_claims == 0 && recoveries == 0 {
        Ok(())
    } else {
        Err(Error::Invalid(format!(
            "cannot migrate database schema 1 with pending legacy work: {operation_claims} operation claim(s), {recoveries} recovery record(s); reopen with the v1 tool and recover first"
        )))
    }
}

fn validate_v1_domain_data(transaction: &Connection) -> Result<()> {
    validate_no_rows(
        transaction,
        "SELECT COUNT(*)
         FROM slices s
         LEFT JOIN proposals p ON p.id = s.current_proposal_id
         WHERE s.current_proposal_id IS NOT NULL
           AND (p.id IS NULL OR p.slice_id <> s.id)",
        "Work Slice current proposal is missing or belongs to another slice",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM slices WHERE scientific NOT IN (0, 1)",
        "Work Slice scientific flag is outside the boolean domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM runs
         WHERE state NOT IN (
            'baseline', 'baselining', 'baseline-fail', 'baseline-review',
            'active', 'fail', 'review', 'verifying', 'stopping',
            'stopped', 'finished'
         )",
        "Run state is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM slices
         WHERE state NOT IN (
            'planned', 'approved', 'snapshotting', 'working', 'checking',
            'review', 'failed', 'revision_requested', 'ready', 'applying',
            'applied', 'stopped'
         )",
        "Work Slice state is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM proposals
         WHERE state NOT IN (
            'checking', 'review', 'failed', 'ready', 'applying',
            'conflict', 'applied', 'superseded', 'stopped'
         )",
        "proposal state is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM check_assignments
         WHERE kind NOT IN ('task', 'rust', 'scientific')
            OR state NOT IN ('assigned', 'submitted', 'stopped')",
        "Check Assignment kind or state is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*)
         FROM check_results r
         JOIN check_assignments a ON a.id = r.assignment_id
         JOIN proposals p ON p.id = a.proposal_id
         WHERE r.outcome NOT IN ('pass', 'review', 'fail')
            OR r.proposal_hash <> p.content_hash",
        "Check Result outcome or proposal hash is invalid",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM evidence
         WHERE (kind = 'failing' AND outcome <> 'fail')
            OR (kind IN ('passing', 'package') AND outcome <> 'pass')
            OR kind NOT IN ('failing', 'passing', 'package')",
        "test evidence kind/outcome pair is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*)
         FROM proposal_evidence pe
         JOIN proposals p ON p.id = pe.proposal_id
         JOIN evidence e ON e.id = pe.evidence_id
         WHERE p.slice_id <> e.slice_id",
        "proposal evidence belongs to another Work Slice",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM review_events
         WHERE state NOT IN ('open', 'resolved', 'stopped', 'superseded')",
        "review event state is outside the version-one domain",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*)
         FROM review_events e
         LEFT JOIN slices s ON s.id = e.slice_id
         LEFT JOIN proposals p ON p.id = e.proposal_id
         WHERE (e.slice_id IS NOT NULL AND s.run_id <> e.run_id)
            OR (e.proposal_id IS NOT NULL AND (
                p.id IS NULL
                OR p.slice_id <> COALESCE(e.slice_id, p.slice_id)
                OR NOT EXISTS (
                    SELECT 1 FROM slices ps
                    WHERE ps.id = p.slice_id AND ps.run_id = e.run_id
                )
            ))",
        "review event scope does not belong to its Run",
    )?;
    validate_no_rows(
        transaction,
        "SELECT COUNT(*) FROM review_decisions d
         LEFT JOIN review_events e ON e.id = d.review_event_id
         WHERE d.decision NOT IN ('continue', 'revise', 'stop')
            OR (d.review_event_id IS NOT NULL AND e.id IS NULL)
            OR (d.proposal_id IS NOT NULL AND e.proposal_id IS NOT NULL
                AND d.proposal_id <> e.proposal_id)",
        "review decision is outside the version-one domain or scope",
    )?;
    Ok(())
}

fn validate_no_rows(transaction: &Connection, count_sql: &str, message: &str) -> Result<()> {
    let invalid: i64 = transaction.query_row(count_sql, [], |row| row.get(0))?;
    if invalid == 0 {
        Ok(())
    } else {
        Err(Error::Invalid(format!(
            "cannot migrate database schema 1: {invalid} row(s): {message}"
        )))
    }
}

fn validate_v1_schema(transaction: &Transaction<'_>) -> Result<()> {
    let expected = schema_signature(COMMON_SCHEMA, V1_VERSIONED_SCHEMA)?;
    validate_schema_signature(transaction, &expected, "version one")
}

fn validate_v2_schema(transaction: &Transaction<'_>) -> Result<()> {
    let expected = schema_signature(COMMON_SCHEMA, V2_VERSIONED_SCHEMA)?;
    validate_schema_signature(transaction, &expected, "version two")
}

fn schema_signature(common: &str, versioned: &str) -> Result<BTreeMap<String, String>> {
    let connection = Connection::open_in_memory()?;
    connection.execute_batch("PRAGMA foreign_keys = ON;")?;
    connection.execute_batch(common)?;
    connection.execute_batch(versioned)?;
    schema_sql(&connection)
}

fn validate_schema_signature(
    transaction: &Connection,
    expected: &BTreeMap<String, String>,
    version_name: &str,
) -> Result<()> {
    let actual = schema_sql(transaction)?;
    if actual == *expected {
        Ok(())
    } else {
        let missing = expected
            .keys()
            .filter(|name| !actual.contains_key(*name))
            .cloned()
            .collect::<Vec<_>>();
        let unexpected = actual
            .keys()
            .filter(|name| !expected.contains_key(*name))
            .cloned()
            .collect::<Vec<_>>();
        let changed = expected
            .iter()
            .filter_map(|(name, sql)| {
                actual
                    .get(name)
                    .filter(|actual_sql| *actual_sql != sql)
                    .map(|_| name.clone())
            })
            .collect::<Vec<_>>();
        Err(Error::Invalid(format!(
            "coordination database does not have the exact expected {version_name} schema; missing {missing:?}, unexpected {unexpected:?}, changed {changed:?}"
        )))
    }
}

fn schema_objects(connection: &Connection) -> Result<Vec<String>> {
    Ok(schema_sql(connection)?.into_keys().collect())
}

fn validate_metadata_keys(
    connection: &Connection,
    expected: &[&str],
    version_name: &str,
) -> Result<()> {
    let mut statement = connection.prepare("SELECT key FROM metadata ORDER BY key")?;
    let actual = statement
        .query_map([], |row| row.get::<_, String>(0))?
        .collect::<std::result::Result<Vec<_>, _>>()?;
    let mut expected = expected
        .iter()
        .map(|key| (*key).to_owned())
        .collect::<Vec<_>>();
    expected.sort();
    if actual == expected {
        Ok(())
    } else {
        Err(Error::Invalid(format!(
            "coordination database does not have the exact expected {version_name} metadata keys; expected {expected:?}, found {actual:?}"
        )))
    }
}

fn schema_sql(connection: &Connection) -> Result<BTreeMap<String, String>> {
    let mut statement = connection.prepare(
        "SELECT type || ':' || name, sql FROM sqlite_schema
         WHERE type IN ('table', 'view', 'index', 'trigger')
           AND name NOT LIKE 'sqlite_%'
         ORDER BY type, name",
    )?;
    let schema = statement
        .query_map([], |row| {
            Ok((
                row.get::<_, String>(0)?,
                normalize_schema_sql(&row.get::<_, String>(1)?),
            ))
        })?
        .collect::<std::result::Result<BTreeMap<_, _>, _>>()?;
    Ok(schema)
}

fn normalize_schema_sql(sql: &str) -> String {
    #[derive(Clone, Copy, PartialEq, Eq)]
    enum Quote {
        Single,
        Double,
        Backtick,
        Bracket,
    }

    let mut normalized = String::new();
    let mut word = String::new();
    let mut quote = None;
    let mut characters = sql.chars().peekable();
    let flush_word = |normalized: &mut String, word: &mut String| {
        if !word.is_empty() {
            normalized.push_str("w:");
            normalized.push_str(&word.to_ascii_lowercase());
            normalized.push(';');
            word.clear();
        }
    };

    while let Some(character) = characters.next() {
        if let Some(active_quote) = quote {
            normalized.push(character);
            let closing = match active_quote {
                Quote::Single => '\'',
                Quote::Double => '"',
                Quote::Backtick => '`',
                Quote::Bracket => ']',
            };
            if character == closing {
                if active_quote != Quote::Bracket && characters.peek() == Some(&closing) {
                    normalized.push(characters.next().expect("peeked quote must exist"));
                } else {
                    quote = None;
                    normalized.push(';');
                }
            }
            continue;
        }
        if character.is_ascii_alphanumeric() || character == '_' {
            word.push(character);
            continue;
        }
        flush_word(&mut normalized, &mut word);
        if character.is_whitespace() {
            continue;
        }
        quote = match character {
            '\'' => Some(Quote::Single),
            '"' => Some(Quote::Double),
            '`' => Some(Quote::Backtick),
            '[' => Some(Quote::Bracket),
            _ => None,
        };
        if quote.is_some() {
            normalized.push_str("q:");
        } else {
            normalized.push_str("s:");
        }
        normalized.push(character);
        if quote.is_none() {
            normalized.push(';');
        }
    }
    flush_word(&mut normalized, &mut word);
    normalized
}

fn foreign_key_check(transaction: &Connection) -> Result<()> {
    let violation: Option<(String, i64, String)> = transaction
        .query_row("PRAGMA foreign_key_check", [], |row| {
            Ok((row.get(0)?, row.get(1)?, row.get(2)?))
        })
        .optional()?;
    if let Some((table, rowid, parent)) = violation {
        Err(Error::Invalid(format!(
            "coordination database foreign-key check failed for {table} row {rowid} referencing {parent}"
        )))
    } else {
        Ok(())
    }
}

impl Coordinator {
    pub fn open(repository: impl AsRef<Path>) -> Result<Self> {
        let root = canonical_repository(repository.as_ref())?;
        let runtime = root.join(RUNTIME_DIRECTORY);
        match fs::symlink_metadata(&runtime) {
            Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
                return Err(Error::Invalid(format!(
                    "runtime path {} must be a real directory, not a link or file",
                    runtime.display()
                )));
            }
            Ok(_) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                match fs::create_dir(&runtime) {
                    Ok(()) => set_mode(&runtime, 0o700)?,
                    Err(create_error) if create_error.kind() == io::ErrorKind::AlreadyExists => {
                        let metadata = fs::symlink_metadata(&runtime)?;
                        if metadata.file_type().is_symlink() || !metadata.is_dir() {
                            return Err(Error::Invalid(format!(
                                "runtime path {} changed to a link or file during initialization",
                                runtime.display()
                            )));
                        }
                    }
                    Err(create_error) => return Err(create_error.into()),
                }
            }
            Err(error) => return Err(error.into()),
        }
        set_mode(&runtime, 0o700)?;
        let lock = runtime.join("writer.lock");
        let lock_file = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(&lock)?;
        let process_lock = DATABASE_OPEN_LOCK.lock().map_err(|_| {
            Error::Invalid("database-open serialization lock was poisoned".to_owned())
        })?;
        FileExt::lock(&lock_file)?;
        let database = runtime.join("coordination.sqlite3");
        let mut connection = Connection::open(database)?;
        connection.busy_timeout(std::time::Duration::from_secs(5))?;
        let _disposition = preflight_database(&connection)?;
        connection.execute_batch(
            "
            PRAGMA foreign_keys = ON;
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = FULL;
            ",
        )?;
        initialize_or_migrate_database(&mut connection)?;
        let database_instance_uuid: String = connection.query_row(
            "SELECT value FROM metadata WHERE key = ?1",
            [DATABASE_INSTANCE_UUID_KEY],
            |row| row.get(0),
        )?;
        validate_hex_identifier("database instance UUID", &database_instance_uuid, 32)?;
        let temp_parent = initialize_database_temp_parent(&database_instance_uuid)?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_SCHEMA_COMMIT");
        let mut coordinator = Self {
            root,
            runtime,
            temp_parent,
            connection,
        };
        let _legacy_import = coordinator.resume_legacy_worker_imports(false)?;
        <File as FileExt>::unlock(&lock_file)?;
        drop(process_lock);
        set_mode(&coordinator.runtime.join("coordination.sqlite3"), 0o600)?;
        set_mode(&lock, 0o600)?;
        drop(lock_file);
        Ok(coordinator)
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub(super) fn load_proposal_files(&self, proposal_id: i64) -> Result<Vec<ProposalEntry>> {
        let mut statement = self.connection.prepare(
            "SELECT path, base_kind, base_mode, base_hash,
                    new_kind, new_mode, new_hash, new_content
             FROM proposal_files WHERE proposal_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, Option<String>>(1)?,
                row.get::<_, Option<i64>>(2)?,
                row.get::<_, Option<String>>(3)?,
                row.get::<_, Option<String>>(4)?,
                row.get::<_, Option<i64>>(5)?,
                row.get::<_, Option<String>>(6)?,
                row.get::<_, Option<Vec<u8>>>(7)?,
            ))
        })?;
        let mut entries = Vec::new();
        for row in rows {
            let (path, base_kind, base_mode, base_hash, new_kind, new_mode, new_hash, new_content) =
                row?;
            entries.push(ProposalEntry {
                path,
                base_kind: base_kind.map(|kind| EntryKind::parse(&kind)).transpose()?,
                base_mode: optional_mode(base_mode)?,
                base_hash,
                new_kind: new_kind.map(|kind| EntryKind::parse(&kind)).transpose()?,
                new_mode: optional_mode(new_mode)?,
                new_hash,
                new_content,
            });
        }
        Ok(entries)
    }
}

pub(super) fn optional_mode(value: Option<i64>) -> Result<Option<u32>> {
    value
        .map(|mode| {
            u32::try_from(mode).map_err(|_| Error::Invalid("invalid stored file mode".to_owned()))
        })
        .transpose()
}

pub(super) fn slice_run_id(connection: &Connection, slice_id: i64) -> Result<i64> {
    Ok(connection.query_row(
        "SELECT run_id FROM slices WHERE id = ?1",
        [slice_id],
        |row| row.get(0),
    )?)
}

pub(super) fn create_review_event(
    connection: &Connection,
    run_id: i64,
    slice_id: Option<i64>,
    proposal_id: Option<i64>,
    kind: &str,
    message: &str,
    details: Value,
) -> Result<i64> {
    connection.execute(
        "INSERT INTO review_events(
            run_id, slice_id, proposal_id, kind, state, message, details, created_at
         ) VALUES (?1, ?2, ?3, ?4, 'open', ?5, ?6, ?7)",
        params![
            run_id,
            slice_id,
            proposal_id,
            kind,
            message,
            serde_json::to_string(&details)?,
            now()?
        ],
    )?;
    Ok(connection.last_insert_rowid())
}

pub(super) fn ensure_no_open_review(
    connection: &Connection,
    run_id: Option<i64>,
    slice_id: Option<i64>,
    proposal_id: Option<i64>,
) -> Result<()> {
    let event: Option<(i64, String)> = connection
        .query_row(
            "SELECT id, kind FROM review_events
             WHERE state = 'open'
               AND (?1 IS NULL OR run_id = ?1)
               AND (?2 IS NULL OR slice_id = ?2)
               AND (?3 IS NULL OR proposal_id = ?3)
             ORDER BY id LIMIT 1",
            params![run_id, slice_id, proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?;
    if let Some((id, kind)) = event {
        Err(Error::Invalid(format!(
            "review event {id} ({kind}) must be resolved before this state change"
        )))
    } else {
        Ok(())
    }
}

#[allow(
    clippy::too_many_arguments,
    reason = "history records deliberately name every scope and transition field at each call site"
)]
pub(super) fn record_history(
    connection: &Connection,
    run_id: i64,
    slice_id: Option<i64>,
    proposal_id: Option<i64>,
    subject: &str,
    from_state: Option<&str>,
    to_state: &str,
    reason: &str,
) -> Result<()> {
    connection.execute(
        "INSERT INTO workflow_history(
            run_id, slice_id, proposal_id, subject, from_state,
            to_state, reason, created_at
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
        params![
            run_id,
            slice_id,
            proposal_id,
            subject,
            from_state,
            to_state,
            reason,
            now()?
        ],
    )?;
    Ok(())
}

pub(super) fn stop_unfinished_run_children(connection: &Connection, run_id: i64) -> Result<()> {
    let stopped_at = now()?;
    connection.execute(
        "UPDATE slices
         SET state = 'stopped', worker_token_hash = NULL
         WHERE run_id = ?1 AND state <> 'applied'",
        [run_id],
    )?;
    connection.execute(
        "UPDATE proposals SET state = 'stopped'
         WHERE slice_id IN (SELECT id FROM slices WHERE run_id = ?1)
               AND state <> 'applied'",
        [run_id],
    )?;
    connection.execute(
        "UPDATE check_attempts
         SET state = 'revoked', completed_at = ?1,
             reason = 'Run stopped before check completion'
         WHERE state IN ('staging', 'assigned')
           AND assignment_id IN (
               SELECT a.id FROM check_assignments a
               JOIN proposals p ON p.id = a.proposal_id
               JOIN slices s ON s.id = p.slice_id
               WHERE s.run_id = ?2
           )",
        params![stopped_at, run_id],
    )?;
    connection.execute(
        "UPDATE check_assignments SET state = 'stopped'
         WHERE proposal_id IN (
            SELECT p.id FROM proposals p
            JOIN slices s ON s.id = p.slice_id
            WHERE s.run_id = ?1
         ) AND state <> 'submitted'",
        [run_id],
    )?;
    connection.execute(
        "UPDATE review_events SET state = 'stopped', resolved_at = ?1
         WHERE run_id = ?2 AND state = 'open'",
        params![stopped_at, run_id],
    )?;
    connection.execute(
        "UPDATE proposal_files SET new_content = NULL
         WHERE proposal_id IN (
            SELECT p.id FROM proposals p
            JOIN slices s ON s.id = p.slice_id
            WHERE s.run_id = ?1 AND p.state = 'stopped'
         )",
        [run_id],
    )?;
    Ok(())
}

pub(super) fn require_state(
    connection: &Connection,
    table: &str,
    id: i64,
    allowed: &[&str],
) -> Result<String> {
    if table != "runs" && table != "slices" && table != "proposals" {
        return Err(Error::Invalid("invalid state table".to_owned()));
    }
    let sql = format!("SELECT state FROM {table} WHERE id = ?1");
    let state: Option<String> = connection
        .query_row(&sql, [id], |row| row.get(0))
        .optional()?;
    let state = state.ok_or_else(|| Error::Invalid(format!("{table} id {id} does not exist")))?;
    if allowed.contains(&state.as_str()) {
        Ok(state)
    } else {
        Err(Error::Invalid(format!(
            "{table} id {id} is {state}; expected {}",
            allowed.join(" or ")
        )))
    }
}

pub(super) fn canonical_repository(path: &Path) -> Result<PathBuf> {
    let canonical = path.canonicalize()?;
    if !canonical.is_dir() {
        return Err(Error::Invalid(format!(
            "repository root {} is not a directory",
            canonical.display()
        )));
    }
    Ok(canonical)
}

pub(super) fn now() -> Result<i64> {
    let duration = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Error::Invalid("system clock is before the Unix epoch".to_owned()))?;
    i64::try_from(duration.as_secs())
        .map_err(|_| Error::Invalid("system time does not fit in SQLite integer".to_owned()))
}

#[cfg(test)]
mod tests {
    use super::*;

    const V1_FIXTURE: &str = include_str!("../tests/fixtures/v1_coordination.sql");
    const EXPECTED_V2_TABLES: &[&str] = &[
        "apply_evidence",
        "baseline_evidence",
        "check_assignments",
        "check_attempts",
        "check_results",
        "evidence",
        "evidence_snapshots",
        "final_evidence",
        "legacy_worker_copy_sources",
        "metadata",
        "operation_claims",
        "proposal_evidence",
        "proposal_files",
        "proposal_preparation_evidence",
        "proposal_preparation_files",
        "proposal_preparations",
        "proposal_snapshot_entries",
        "proposal_snapshots",
        "proposals",
        "recoveries",
        "recovery_files",
        "review_decisions",
        "review_events",
        "run_plan_revisions",
        "runs",
        "slice_dependencies",
        "slices",
        "worker_manifest",
        "workflow_history",
    ];

    fn unique_test_repository(name: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "implementation-coordinator-unit-{name}-{}-{nanos}",
            std::process::id()
        ))
    }

    fn create_v1_database(root: &Path, schema: &str) -> PathBuf {
        let runtime = root.join(RUNTIME_DIRECTORY);
        fs::create_dir_all(&runtime).unwrap();
        let database = runtime.join("coordination.sqlite3");
        let connection = Connection::open(&database).unwrap();
        connection.execute_batch(schema).unwrap();
        connection
            .execute(
                "INSERT INTO metadata(key, value) VALUES (?1, ?2)",
                params![LEGACY_SCHEMA_KEY, LEGACY_DATABASE_SCHEMA_VERSION],
            )
            .unwrap();
        database
    }

    fn create_v1_fixture_database(root: &Path) -> PathBuf {
        let runtime = root.join(RUNTIME_DIRECTORY);
        fs::create_dir_all(&runtime).unwrap();
        let database = runtime.join("coordination.sqlite3");
        let connection = Connection::open(&database).unwrap();
        connection.execute_batch(V1_FIXTURE).unwrap();
        database
    }

    fn v1_schema() -> String {
        format!("{COMMON_SCHEMA}\n{V1_VERSIONED_SCHEMA}")
    }

    fn metadata(connection: &Connection, key: &str) -> Option<String> {
        connection
            .query_row("SELECT value FROM metadata WHERE key = ?1", [key], |row| {
                row.get(0)
            })
            .optional()
            .unwrap()
    }

    fn table_names(connection: &Connection) -> Vec<String> {
        let mut statement = connection
            .prepare(
                "SELECT name FROM sqlite_schema
                 WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                 ORDER BY name",
            )
            .unwrap();
        statement
            .query_map([], |row| row.get(0))
            .unwrap()
            .collect::<std::result::Result<_, _>>()
            .unwrap()
    }

    #[test]
    fn fresh_database_bootstraps_complete_v2_schema_with_output_v2() {
        let root = unique_test_repository("fresh-v2-schema");
        fs::create_dir(&root).unwrap();
        let coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        drop(coordinator);
        assert!(
            !temp_parent.exists(),
            "opening an idle database must not leave an empty temporary namespace"
        );

        assert_eq!(OUTPUT_SCHEMA_VERSION, "2");
        let connection =
            Connection::open(root.join(RUNTIME_DIRECTORY).join("coordination.sqlite3")).unwrap();
        assert_eq!(
            metadata(&connection, DATABASE_SCHEMA_KEY).as_deref(),
            Some(DATABASE_SCHEMA_VERSION)
        );
        assert_eq!(metadata(&connection, LEGACY_SCHEMA_KEY), None);
        assert_eq!(table_names(&connection), EXPECTED_V2_TABLES);
        let violations: i64 = connection
            .query_row("SELECT COUNT(*) FROM pragma_foreign_key_check", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(violations, 0);
        drop(connection);
        Coordinator::open(&root).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn formatted_but_structurally_identical_v1_schema_migrates() {
        let root = unique_test_repository("formatted-v1-schema");
        fs::create_dir(&root).unwrap();
        let formatted = v1_schema()
            .replace("CREATE TABLE", "cReAtE\n\tTaBlE")
            .replace("REFERENCES", "rEfErEnCeS");
        let database = create_v1_database(&root, &formatted);

        Coordinator::open(&root).unwrap();
        let connection = Connection::open(database).unwrap();
        assert_eq!(table_names(&connection), EXPECTED_V2_TABLES);
        assert_eq!(metadata(&connection, LEGACY_SCHEMA_KEY), None);
        assert_eq!(
            metadata(&connection, DATABASE_SCHEMA_KEY).as_deref(),
            Some(DATABASE_SCHEMA_VERSION)
        );
        drop(connection);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn v1_fixture_migrates_ids_attempts_results_and_plan_once() {
        let root = unique_test_repository("v1-fixture-migration");
        let database = create_v1_fixture_database(&root);

        Coordinator::open(&root).unwrap();
        Coordinator::open(&root).unwrap();
        let connection = Connection::open(database).unwrap();
        let attempts = {
            let mut statement = connection
                .prepare(
                    "SELECT id, assignment_id, state, created_at, completed_at
                     FROM check_attempts ORDER BY id",
                )
                .unwrap();
            statement
                .query_map([], |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, i64>(1)?,
                        row.get::<_, String>(2)?,
                        row.get::<_, i64>(3)?,
                        row.get::<_, Option<i64>>(4)?,
                    ))
                })
                .unwrap()
                .collect::<std::result::Result<Vec<_>, _>>()
                .unwrap()
        };
        assert_eq!(
            attempts,
            [
                (
                    501,
                    501,
                    "submitted".to_owned(),
                    1700000050,
                    Some(1700000070)
                ),
                (502, 502, "assigned".to_owned(), 1700000060, None),
            ]
        );
        let result: (i64, i64, i64, String) = connection
            .query_row(
                "SELECT id, assignment_id, attempt_id, proposal_hash FROM check_results",
                [],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            )
            .unwrap();
        assert_eq!(result, (601, 501, 501, "v1-proposal-hash".to_owned()));
        let evidence = {
            let mut statement = connection
                .prepare("SELECT id, kind, outcome FROM evidence ORDER BY id")
                .unwrap();
            statement
                .query_map([], |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                    ))
                })
                .unwrap()
                .collect::<std::result::Result<Vec<_>, _>>()
                .unwrap()
        };
        assert_eq!(
            evidence,
            [
                (401, "failing".to_owned(), "fail".to_owned()),
                (402, "passing".to_owned(), "pass".to_owned()),
                (403, "package".to_owned(), "pass".to_owned()),
            ]
        );
        let proposal_evidence = {
            let mut statement = connection
                .prepare(
                    "SELECT proposal_id, evidence_id
                     FROM proposal_evidence ORDER BY evidence_id",
                )
                .unwrap();
            statement
                .query_map([], |row| Ok((row.get::<_, i64>(0)?, row.get::<_, i64>(1)?)))
                .unwrap()
                .collect::<std::result::Result<Vec<_>, _>>()
                .unwrap()
        };
        assert_eq!(proposal_evidence, [(301, 401), (301, 402), (301, 403)]);
        let plan: (i64, i64, String, i64) = connection
            .query_row(
                "SELECT run_id, revision, plan, created_at FROM run_plan_revisions",
                [],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            )
            .unwrap();
        assert_eq!(
            plan,
            (101, 1, "One sanitized Work Slice".to_owned(), 1700000000)
        );
        assert_eq!(metadata(&connection, LEGACY_SCHEMA_KEY), None);
        drop(connection);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn migration_authorizes_only_live_checking_or_scientific_review_attempts() {
        let cases = [
            (
                "ready",
                "UPDATE proposals SET state = 'ready' WHERE id = 301;
                 UPDATE slices SET state = 'ready' WHERE id = 201;",
                "revoked",
            ),
            (
                "noncurrent",
                "UPDATE slices SET current_proposal_id = NULL WHERE id = 201;",
                "revoked",
            ),
            (
                "stopped-run",
                "UPDATE runs SET state = 'stopped', finished_at = 1700000080 WHERE id = 101;",
                "revoked",
            ),
            (
                "superseded",
                "UPDATE proposals SET state = 'superseded' WHERE id = 301;
                 UPDATE slices SET state = 'revision_requested' WHERE id = 201;",
                "revoked",
            ),
            (
                "applied",
                "UPDATE proposals SET state = 'applied' WHERE id = 301;
                 UPDATE slices SET state = 'applied' WHERE id = 201;",
                "revoked",
            ),
            (
                "scientific-review",
                "UPDATE check_assignments SET kind = 'scientific' WHERE id = 502;
                 UPDATE proposals SET state = 'review' WHERE id = 301;
                 UPDATE slices SET state = 'review', scientific = 1 WHERE id = 201;
                 INSERT INTO review_events(
                    id, run_id, slice_id, proposal_id, kind, state,
                    message, details, created_at
                 ) VALUES (
                    801, 101, 201, 301, 'check-review', 'open',
                    'scientific relevance discovered', '{}', 1700000080
                 );",
                "assigned",
            ),
        ];

        for (name, setup, expected) in cases {
            let root = unique_test_repository(&format!("v1-attempt-{name}"));
            let database = create_v1_fixture_database(&root);
            let connection = Connection::open(&database).unwrap();
            connection.execute_batch(setup).unwrap();
            drop(connection);

            Coordinator::open(&root).unwrap();
            let connection = Connection::open(&database).unwrap();
            let state: String = connection
                .query_row(
                    "SELECT state FROM check_attempts WHERE id = 502",
                    [],
                    |row| row.get(0),
                )
                .unwrap();
            assert_eq!(state, expected, "unexpected attempt state for {name}");
            drop(connection);
            fs::remove_dir_all(root).unwrap();
        }
    }

    #[test]
    fn migration_imports_a_legacy_worker_copy_without_touching_its_source() {
        let root = unique_test_repository("v1-worker-import");
        let database = create_v1_fixture_database(&root);
        let legacy = unique_test_repository("v1-worker-source");
        fs::create_dir_all(legacy.join("src")).unwrap();
        fs::write(legacy.join("src/lib.rs"), b"pub fn value() -> i32 { 2 }\n").unwrap();
        fs::write(legacy.join("binary.bin"), [0_u8, 1, 2, 255]).unwrap();
        let connection = Connection::open(&database).unwrap();
        connection
            .execute(
                "UPDATE slices SET worker_copy = ?1, worker_token_hash = 'preserved-token'
                 WHERE id = 201",
                [legacy.to_str().unwrap()],
            )
            .unwrap();
        drop(connection);

        let coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        let (stored, token, source_state, source_path, imported_path): (
            String,
            String,
            String,
            String,
            String,
        ) = coordinator
            .connection
            .query_row(
                "SELECT s.worker_copy, s.worker_token_hash, l.state,
                        l.absolute_path, l.imported_path
                 FROM slices s
                 JOIN legacy_worker_copy_sources l ON l.slice_id = s.id
                 WHERE s.id = 201",
                [],
                |row| {
                    Ok((
                        row.get(0)?,
                        row.get(1)?,
                        row.get(2)?,
                        row.get(3)?,
                        row.get(4)?,
                    ))
                },
            )
            .unwrap();
        assert!(!Path::new(&stored).is_absolute());
        assert_eq!(stored, imported_path);
        assert_eq!(token, "preserved-token");
        assert_eq!(source_state, "imported");
        assert_eq!(source_path, legacy.to_str().unwrap());
        let imported = coordinator.resolve_worker_copy(&stored).unwrap();
        assert_eq!(
            fs::read(imported.join("src/lib.rs")).unwrap(),
            b"pub fn value() -> i32 { 2 }\n"
        );
        assert_eq!(
            fs::read(imported.join("binary.bin")).unwrap(),
            [0_u8, 1, 2, 255]
        );
        assert_eq!(
            fs::read(legacy.join("src/lib.rs")).unwrap(),
            b"pub fn value() -> i32 { 2 }\n",
            "migration must not change or remove the legacy source"
        );
        let claims: i64 = coordinator
            .connection
            .query_row("SELECT COUNT(*) FROM operation_claims", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(claims, 0);

        coordinator.remove_worker_copy_path(&imported).unwrap();
        drop(coordinator);
        if temp_parent.exists() {
            fs::remove_dir(&temp_parent).unwrap();
        }
        fs::remove_dir_all(legacy).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn unavailable_legacy_worker_copy_enters_idempotent_review_and_blocks_mutation() {
        let root = unique_test_repository("v1-worker-review");
        let database = create_v1_fixture_database(&root);
        let missing = unique_test_repository("missing-v1-worker-source");
        let connection = Connection::open(&database).unwrap();
        connection
            .execute(
                "UPDATE slices SET worker_copy = ?1 WHERE id = 201",
                [missing.to_str().unwrap()],
            )
            .unwrap();
        drop(connection);

        let mut coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        let source_state: String = coordinator
            .connection
            .query_row(
                "SELECT state FROM legacy_worker_copy_sources WHERE slice_id = 201",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(source_state, "review");
        assert!(coordinator
            .legacy_import_barrier("check-record")
            .unwrap()
            .is_some());
        let first_events: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM review_events
                 WHERE kind = 'legacy-worker-import' AND state = 'open'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(first_events, 1);
        let recovery = coordinator
            .recover(Actor::Coordinator, "legacy-import-test")
            .unwrap();
        assert_eq!(recovery.outcome, "review");
        let repeated_events: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM review_events
                 WHERE kind = 'legacy-worker-import' AND state = 'open'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(repeated_events, 1);
        let claims: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM operation_claims
                 WHERE kind = 'legacy-worker-import'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(claims, 0);
        drop(coordinator);
        if temp_parent.exists() {
            fs::remove_dir(&temp_parent).unwrap();
        }
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn migration_refuses_corrupt_authorization_domains_before_schema_change() {
        let cases = [
            (
                "cross-slice-current",
                "UPDATE slices SET current_proposal_id = 999 WHERE id = 201;",
                "current proposal",
            ),
            (
                "result-hash",
                "UPDATE check_results SET proposal_hash = 'wrong' WHERE id = 601;",
                "proposal hash",
            ),
            (
                "future-run-state",
                "UPDATE runs SET state = 'future-state' WHERE id = 101;",
                "Run state",
            ),
        ];

        for (name, setup, expected_message) in cases {
            let root = unique_test_repository(&format!("v1-domain-{name}"));
            let database = create_v1_fixture_database(&root);
            let connection = Connection::open(&database).unwrap();
            connection.execute_batch(setup).unwrap();
            let journal_before: String = connection
                .query_row("PRAGMA journal_mode", [], |row| row.get(0))
                .unwrap();
            drop(connection);

            let error = Coordinator::open(&root).err().unwrap();
            assert!(error.to_string().contains(expected_message), "{error}");
            let connection = Connection::open(&database).unwrap();
            let journal_after: String = connection
                .query_row("PRAGMA journal_mode", [], |row| row.get(0))
                .unwrap();
            assert_eq!(journal_after, journal_before);
            assert_eq!(
                metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
                Some(LEGACY_DATABASE_SCHEMA_VERSION)
            );
            assert_eq!(metadata(&connection, DATABASE_SCHEMA_KEY), None);
            assert!(!table_names(&connection).contains(&"check_attempts".to_owned()));
            drop(connection);
            fs::remove_dir_all(root).unwrap();
        }
    }

    #[test]
    fn migration_foreign_key_failure_rolls_back_every_schema_change() {
        let root = unique_test_repository("migration-rollback");
        fs::create_dir(&root).unwrap();
        let database = create_v1_database(&root, &v1_schema());
        let connection = Connection::open(&database).unwrap();
        connection
            .execute_batch("PRAGMA foreign_keys = OFF;")
            .unwrap();
        connection
            .execute(
                "INSERT INTO evidence(
                    id, slice_id, kind, command, output, outcome, created_at
                 ) VALUES (1, 999, 'failing', 'cargo test', 'red', 'fail', 1)",
                [],
            )
            .unwrap();
        drop(connection);

        let error = Coordinator::open(&root).err().unwrap();
        assert!(error.to_string().contains("foreign-key check"), "{error}");
        let connection = Connection::open(database).unwrap();
        assert_eq!(
            metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
            Some(LEGACY_DATABASE_SCHEMA_VERSION)
        );
        assert_eq!(metadata(&connection, DATABASE_SCHEMA_KEY), None);
        assert!(!table_names(&connection).contains(&"check_attempts".to_owned()));
        let result_columns: Vec<String> = {
            let mut statement = connection
                .prepare("PRAGMA table_info(check_results)")
                .unwrap();
            statement
                .query_map([], |row| row.get(1))
                .unwrap()
                .collect::<std::result::Result<_, _>>()
                .unwrap()
        };
        assert!(!result_columns.contains(&"attempt_id".to_owned()));
        drop(connection);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn migration_refuses_changed_unknown_newer_and_missing_schemas() {
        let changed_root = unique_test_repository("changed-v1-schema");
        fs::create_dir(&changed_root).unwrap();
        let changed_database = create_v1_database(&changed_root, &v1_schema());
        let connection = Connection::open(&changed_database).unwrap();
        connection
            .execute("ALTER TABLE runs ADD COLUMN unexpected TEXT", [])
            .unwrap();
        let journal_before: String = connection
            .query_row("PRAGMA journal_mode", [], |row| row.get(0))
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&changed_root).err().unwrap();
        assert!(error
            .to_string()
            .contains("exact expected version one schema"));
        let connection = Connection::open(&changed_database).unwrap();
        let journal_after: String = connection
            .query_row("PRAGMA journal_mode", [], |row| row.get(0))
            .unwrap();
        assert_eq!(journal_after, journal_before);
        assert_eq!(
            metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
            Some(LEGACY_DATABASE_SCHEMA_VERSION)
        );
        drop(connection);
        fs::remove_dir_all(changed_root).unwrap();

        let unknown_root = unique_test_repository("unknown-v1-schema");
        fs::create_dir(&unknown_root).unwrap();
        let unknown_database = create_v1_database(&unknown_root, &v1_schema());
        let connection = Connection::open(&unknown_database).unwrap();
        connection
            .execute(
                "UPDATE metadata SET value = '0' WHERE key = ?1",
                [LEGACY_SCHEMA_KEY],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&unknown_root).err().unwrap();
        assert!(error
            .to_string()
            .contains("exact supported migration source"));
        fs::remove_dir_all(unknown_root).unwrap();

        let newer_root = unique_test_repository("newer-v2-schema");
        fs::create_dir(&newer_root).unwrap();
        Coordinator::open(&newer_root).unwrap();
        let newer_database = newer_root
            .join(RUNTIME_DIRECTORY)
            .join("coordination.sqlite3");
        let connection = Connection::open(&newer_database).unwrap();
        connection
            .execute(
                "UPDATE metadata SET value = '3' WHERE key = ?1",
                [DATABASE_SCHEMA_KEY],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&newer_root).err().unwrap();
        assert!(error.to_string().contains("incompatible"));
        fs::remove_dir_all(newer_root).unwrap();

        let missing_root = unique_test_repository("missing-v2-schema");
        fs::create_dir(&missing_root).unwrap();
        Coordinator::open(&missing_root).unwrap();
        let missing_database = missing_root
            .join(RUNTIME_DIRECTORY)
            .join("coordination.sqlite3");
        let connection = Connection::open(&missing_database).unwrap();
        connection.execute("DELETE FROM metadata", []).unwrap();
        drop(connection);
        let error = Coordinator::open(&missing_root).err().unwrap();
        assert!(error.to_string().contains("no database schema version"));
        fs::remove_dir_all(missing_root).unwrap();
    }

    #[test]
    fn databases_with_extra_metadata_fail_closed() {
        let v1_root = unique_test_repository("v1-extra-metadata");
        fs::create_dir(&v1_root).unwrap();
        let v1_database = create_v1_database(&v1_root, &v1_schema());
        let connection = Connection::open(&v1_database).unwrap();
        connection
            .execute(
                "INSERT INTO metadata(key, value) VALUES ('future_flag', '1')",
                [],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&v1_root).err().unwrap();
        assert!(error
            .to_string()
            .contains("exact expected version one metadata"));
        let connection = Connection::open(v1_database).unwrap();
        assert_eq!(
            metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
            Some(LEGACY_DATABASE_SCHEMA_VERSION)
        );
        assert_eq!(metadata(&connection, DATABASE_SCHEMA_KEY), None);
        drop(connection);
        fs::remove_dir_all(v1_root).unwrap();

        let v2_root = unique_test_repository("v2-extra-metadata");
        fs::create_dir(&v2_root).unwrap();
        Coordinator::open(&v2_root).unwrap();
        let v2_database = v2_root.join(RUNTIME_DIRECTORY).join("coordination.sqlite3");
        let connection = Connection::open(&v2_database).unwrap();
        connection
            .execute(
                "INSERT INTO metadata(key, value) VALUES ('future_flag', '1')",
                [],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&v2_root).err().unwrap();
        assert!(error
            .to_string()
            .contains("exact expected version two metadata"));
        fs::remove_dir_all(v2_root).unwrap();
    }

    #[test]
    fn check_result_attempt_must_belong_to_its_assignment() {
        let root = unique_test_repository("result-attempt-assignment");
        fs::create_dir(&root).unwrap();
        let coordinator = Coordinator::open(&root).unwrap();
        coordinator
            .connection
            .execute_batch(
                "
                INSERT INTO runs(id, task, acceptance, plan, state, created_at)
                VALUES (1, 'task', 'acceptance', 'plan', 'active', 1);
                INSERT INTO run_plan_revisions(run_id, revision, plan, created_at)
                VALUES (1, 1, 'plan', 1);
                INSERT INTO slices(
                    id, run_id, behavior, test_boundary, focused_test,
                    compiler_check, scientific, state
                ) VALUES (
                    1, 1, 'behavior', 'boundary', 'cargo test',
                    'cargo check', 0, 'checking'
                );
                INSERT INTO proposals(
                    id, slice_id, content_hash, commit_suggestion,
                    generation, state, created_at
                ) VALUES (1, 1, 'hash', 'suggestion', 1, 'checking', 1);
                UPDATE slices SET current_proposal_id = 1 WHERE id = 1;
                INSERT INTO check_assignments(id, proposal_id, kind, state, created_at)
                VALUES (1, 1, 'task', 'assigned', 1),
                       (2, 1, 'rust', 'assigned', 1);
                INSERT INTO check_attempts(id, assignment_id, state, created_at)
                VALUES (10, 1, 'assigned', 1),
                       (20, 2, 'assigned', 1);
                ",
            )
            .unwrap();
        let error = coordinator.connection.execute(
            "INSERT INTO check_results(
                assignment_id, attempt_id, proposal_hash,
                outcome, evidence, created_at
             ) VALUES (1, 20, 'hash', 'pass', 'wrong assignment', 2)",
            [],
        );
        assert!(error.is_err(), "cross-assignment attempt was accepted");
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn migration_refuses_pending_legacy_operation_or_recovery() {
        let operation_root = unique_test_repository("pending-v1-operation");
        fs::create_dir(&operation_root).unwrap();
        let operation_database = create_v1_database(&operation_root, &v1_schema());
        let connection = Connection::open(&operation_database).unwrap();
        connection
            .execute(
                "INSERT INTO operation_claims(id, kind, created_at)
                 VALUES (1, 'run-finish', 1)",
                [],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&operation_root).err().unwrap();
        assert!(error.to_string().contains("recover first"));
        let connection = Connection::open(&operation_database).unwrap();
        assert_eq!(
            metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
            Some(LEGACY_DATABASE_SCHEMA_VERSION)
        );
        drop(connection);
        fs::remove_dir_all(operation_root).unwrap();

        let recovery_root = unique_test_repository("pending-v1-recovery");
        fs::create_dir(&recovery_root).unwrap();
        let recovery_database = create_v1_database(&recovery_root, &v1_schema());
        let connection = Connection::open(&recovery_database).unwrap();
        connection
            .execute(
                "INSERT INTO runs(id, task, acceptance, plan, state, created_at)
                 VALUES (1, 'task', 'acceptance', 'plan', 'active', 1)",
                [],
            )
            .unwrap();
        connection
            .execute(
                "INSERT INTO slices(
                    id, run_id, behavior, test_boundary, focused_test,
                    compiler_check, scientific, state, current_proposal_id
                 ) VALUES (1, 1, 'behavior', 'boundary', 'cargo test',
                           'cargo check', 0, 'checking', 1)",
                [],
            )
            .unwrap();
        connection
            .execute(
                "INSERT INTO proposals(
                    id, slice_id, content_hash, commit_suggestion,
                    generation, state, created_at
                 ) VALUES (1, 1, 'hash', 'suggestion', 1, 'checking', 1)",
                [],
            )
            .unwrap();
        connection
            .execute(
                "INSERT INTO recoveries(id, proposal_id, state, owner, created_at)
                 VALUES (1, 1, 'applying', 'owner', 1)",
                [],
            )
            .unwrap();
        drop(connection);
        let error = Coordinator::open(&recovery_root).err().unwrap();
        assert!(error.to_string().contains("recover first"));
        let connection = Connection::open(&recovery_database).unwrap();
        assert_eq!(
            metadata(&connection, LEGACY_SCHEMA_KEY).as_deref(),
            Some(LEGACY_DATABASE_SCHEMA_VERSION)
        );
        drop(connection);
        fs::remove_dir_all(recovery_root).unwrap();
    }

    #[test]
    fn new_run_stores_revision_one_in_the_creation_transaction() {
        let root = unique_test_repository("new-run-plan-revision");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let result = coordinator
            .create_run(
                Actor::Coordinator,
                "task",
                "acceptance",
                "durable initial plan",
            )
            .unwrap();
        let run_id = result.ids["run_id"].as_i64().unwrap();
        let stored: (String, i64, String, i64, i64) = coordinator
            .connection
            .query_row(
                "SELECT r.plan, pr.revision, pr.plan, r.created_at, pr.created_at
                 FROM runs r
                 JOIN run_plan_revisions pr ON pr.run_id = r.id
                 WHERE r.id = ?1",
                [run_id],
                |row| {
                    Ok((
                        row.get(0)?,
                        row.get(1)?,
                        row.get(2)?,
                        row.get(3)?,
                        row.get(4)?,
                    ))
                },
            )
            .unwrap();
        assert_eq!(
            stored,
            (
                "durable initial plan".to_owned(),
                1,
                "durable initial plan".to_owned(),
                stored.3,
                stored.3,
            )
        );
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn stopping_run_revokes_every_live_attempt_with_its_logical_assignment() {
        let root = unique_test_repository("stop-revokes-attempts");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        coordinator
            .connection
            .execute_batch(
                "
                INSERT INTO runs(id, task, acceptance, plan, state, created_at)
                VALUES (1, 'task', 'acceptance', 'plan', 'active', 1);
                INSERT INTO run_plan_revisions(run_id, revision, plan, created_at)
                VALUES (1, 1, 'plan', 1);
                INSERT INTO slices(
                    id, run_id, behavior, test_boundary, focused_test,
                    compiler_check, scientific, state
                ) VALUES (
                    1, 1, 'behavior', 'boundary', 'cargo test',
                    'cargo check', 0, 'checking'
                );
                INSERT INTO proposals(
                    id, slice_id, content_hash, commit_suggestion,
                    generation, state, created_at
                ) VALUES (1, 1, 'hash', 'suggestion', 1, 'checking', 1);
                UPDATE slices SET current_proposal_id = 1 WHERE id = 1;
                INSERT INTO check_assignments(id, proposal_id, kind, state, created_at)
                VALUES (1, 1, 'task', 'assigned', 1),
                       (2, 1, 'rust', 'assigned', 2);
                INSERT INTO check_attempts(
                    id, assignment_id, state, created_at, reason
                ) VALUES (1, 1, 'assigned', 1, 'initial'),
                         (2, 2, 'staging', 2, 'replacement');
                ",
            )
            .unwrap();
        let transaction = coordinator
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .unwrap();
        stop_unfinished_run_children(&transaction, 1).unwrap();
        transaction.commit().unwrap();

        let attempts = {
            let mut statement = coordinator
                .connection
                .prepare(
                    "SELECT state, completed_at IS NOT NULL, reason
                     FROM check_attempts ORDER BY id",
                )
                .unwrap();
            statement
                .query_map([], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, bool>(1)?,
                        row.get::<_, String>(2)?,
                    ))
                })
                .unwrap()
                .collect::<std::result::Result<Vec<_>, _>>()
                .unwrap()
        };
        assert_eq!(
            attempts,
            [
                (
                    "revoked".to_owned(),
                    true,
                    "Run stopped before check completion".to_owned(),
                ),
                (
                    "revoked".to_owned(),
                    true,
                    "Run stopped before check completion".to_owned(),
                ),
            ]
        );
        let live_attempts: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM check_attempts
                 WHERE state IN ('staging', 'assigned')",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(live_attempts, 0);
        let stopped_assignments: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM check_assignments WHERE state = 'stopped'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(stopped_assignments, 2);
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn nonempty_unversioned_database_is_not_stamped_as_current() {
        let root = unique_test_repository("unversioned-schema");
        let runtime = root.join(RUNTIME_DIRECTORY);
        fs::create_dir_all(&runtime).unwrap();
        let database = runtime.join("coordination.sqlite3");
        let connection = Connection::open(&database).unwrap();
        connection
            .execute_batch("CREATE TABLE unrelated_data(value TEXT);")
            .unwrap();
        drop(connection);

        let error = Coordinator::open(&root).err().unwrap();
        assert!(
            error.to_string().contains("nonempty")
                && error.to_string().contains("no schema version"),
            "{error}"
        );
        let connection = Connection::open(&database).unwrap();
        let objects = {
            let mut statement = connection
                .prepare(
                    "SELECT name FROM sqlite_schema
                     WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     ORDER BY name",
                )
                .unwrap();
            let objects = statement
                .query_map([], |row| row.get::<_, String>(0))
                .unwrap()
                .collect::<std::result::Result<Vec<_>, _>>()
                .unwrap();
            objects
        };
        assert_eq!(objects, ["unrelated_data"]);
        drop(connection);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn concurrent_first_open_uses_one_schema_bootstrap() {
        use std::sync::{Arc, Barrier};
        use std::thread;

        let root = unique_test_repository("concurrent-schema");
        fs::create_dir(&root).unwrap();
        let barrier = Arc::new(Barrier::new(8));
        let handles = (0..8)
            .map(|_| {
                let root = root.clone();
                let barrier = Arc::clone(&barrier);
                thread::spawn(move || {
                    barrier.wait();
                    Coordinator::open(root).unwrap();
                })
            })
            .collect::<Vec<_>>();
        for handle in handles {
            handle.join().unwrap();
        }
        Coordinator::open(&root).unwrap();
        fs::remove_dir_all(root).unwrap();
    }
}
