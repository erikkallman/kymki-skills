use implementation_skills_coordinator::{Actor, CheckKind, Coordinator, Outcome, ToolResult};
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new(name: &str) -> Self {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock must be after the Unix epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-wp2-cleanup-{name}-{}-{nonce}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp2_cleanup_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .expect("test manifest should be written");
        fs::write(
            path.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    1\n}\n",
        )
        .expect("test source should be written");
        Self { path }
    }

    fn coordinator(&self) -> Coordinator {
        Coordinator::open(&self.path).expect("test coordinator should open")
    }

    fn database(&self) -> PathBuf {
        self.path
            .join(".implementation-skills/coordination.sqlite3")
    }

    fn runtime(&self) -> PathBuf {
        self.path.join(".implementation-skills")
    }

    fn instance_parent(&self) -> Option<PathBuf> {
        let connection = Connection::open(self.database()).ok()?;
        let uuid: Option<String> = connection
            .query_row(
                "SELECT value FROM metadata WHERE key = 'database_instance_uuid'",
                [],
                |row| row.get(0),
            )
            .optional()
            .ok()?
            .flatten();
        let uuid = uuid?;
        if uuid.len() != 32 || !uuid.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return None;
        }
        Some(
            std::env::temp_dir()
                .canonicalize()
                .ok()?
                .join(format!("implementation-skills-runtime-{uuid}")),
        )
    }
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if let Some(parent) = self.instance_parent() {
            if parent.exists() {
                make_tree_writable(&parent);
                fs::remove_dir_all(parent).expect("temporary Worker Copy parent should be removed");
            }
        }
        if self.path.exists() {
            make_tree_writable(&self.path);
            fs::remove_dir_all(&self.path).expect("test repository should be removed");
        }
    }
}

fn make_tree_writable(path: &Path) {
    let metadata = fs::symlink_metadata(path).expect("test path should be inspectable");
    if metadata.file_type().is_symlink() {
        return;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;

        let extra = if metadata.is_dir() { 0o700 } else { 0o600 };
        fs::set_permissions(
            path,
            fs::Permissions::from_mode(metadata.permissions().mode() | extra),
        )
        .expect("test path should become writable");
    }
    #[cfg(not(unix))]
    {
        let mut permissions = metadata.permissions();
        permissions.set_readonly(false);
        fs::set_permissions(path, permissions).expect("test path should become writable");
    }
    if metadata.is_dir() {
        for entry in fs::read_dir(path).expect("test directory should be readable") {
            make_tree_writable(&entry.expect("test entry should be readable").path());
        }
    }
}

fn integer_id(result: &ToolResult, key: &str) -> i64 {
    result
        .ids
        .get(key)
        .and_then(Value::as_i64)
        .unwrap_or_else(|| panic!("result should contain integer ID {key:?}: {result:?}"))
}

fn text_data(result: &ToolResult, key: &str) -> String {
    result
        .data
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or_else(|| panic!("result should contain text data {key:?}: {result:?}"))
        .to_owned()
}

struct PreparedProposal {
    repository: TestRepository,
    coordinator: Coordinator,
    run_id: i64,
    slice_id: i64,
    proposal_id: i64,
    proposal_hash: String,
    worker_copy: PathBuf,
    snapshot_repository: PathBuf,
    snapshot_relative_repository: String,
}

impl PreparedProposal {
    fn new(name: &str) -> Self {
        let repository = TestRepository::new(name);
        let mut coordinator = repository.coordinator();
        let run = coordinator
            .create_run(
                Actor::Coordinator,
                "Change measured behavior",
                "The observable value changes",
                "One vertical Work Slice",
            )
            .expect("test Run should be created");
        let run_id = integer_id(&run, "run_id");
        let baseline = coordinator
            .verify_run_baseline(Actor::Coordinator, run_id, "wp2-cleanup")
            .expect("test baseline should run");
        assert_eq!(baseline.outcome, "pass", "{baseline:?}");
        let focused_test = "cargo test --lib --offline";
        let slice = coordinator
            .add_slice(
                Actor::Coordinator,
                run_id,
                "Return a changed measured value",
                "The public measured_value function",
                focused_test,
                "cargo check --all-targets --offline",
                false,
                false,
                &[],
            )
            .expect("test Work Slice should be added");
        let slice_id = integer_id(&slice, "slice_id");
        let worker = coordinator
            .create_worker_copy(Actor::Coordinator, slice_id, "wp2-cleanup")
            .expect("Worker Copy should be created");
        let worker_copy = PathBuf::from(text_data(&worker, "worker_copy"));
        let token = text_data(&worker, "worker_token");
        fs::write(
            worker_copy.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    2\n}\n",
        )
        .expect("Worker change should be written");
        for (kind, command, outcome) in [
            ("failing", focused_test, Outcome::Fail),
            ("passing", focused_test, Outcome::Pass),
            (
                "package",
                "cargo test --all-targets --offline",
                Outcome::Pass,
            ),
        ] {
            coordinator
                .record_evidence(
                    Actor::Worker,
                    slice_id,
                    &token,
                    kind,
                    command,
                    &format!("{kind} evidence for snapshot cleanup"),
                    outcome,
                )
                .unwrap_or_else(|error| panic!("{kind} evidence should be recorded: {error}"));
        }
        let proposal = coordinator
            .submit_proposal(Actor::Worker, slice_id, &token, "Change measured value")
            .expect("proposal should be submitted");
        let proposal_id = integer_id(&proposal, "proposal_id");
        let proposal_hash = proposal.ids["proposal_hash"]
            .as_str()
            .expect("proposal hash should be text")
            .to_owned();
        let connection = Connection::open(repository.database())
            .expect("coordination database should be readable");
        let snapshot_relative_repository: String = connection
            .query_row(
                "SELECT relative_path FROM proposal_snapshots WHERE proposal_id = ?1",
                [proposal_id],
                |row| row.get(0),
            )
            .expect("proposal snapshot should exist");
        let snapshot_repository = repository.runtime().join(&snapshot_relative_repository);
        assert!(snapshot_repository.is_dir());
        Self {
            repository,
            coordinator,
            run_id,
            slice_id,
            proposal_id,
            proposal_hash,
            worker_copy,
            snapshot_repository,
            snapshot_relative_repository,
        }
    }

    fn connection(&self) -> Connection {
        Connection::open(self.repository.database())
            .expect("coordination database should be readable")
    }

    fn snapshot_container(&self) -> PathBuf {
        self.snapshot_repository
            .parent()
            .expect("snapshot repository should have a container")
            .to_owned()
    }

    fn snapshot_claim_parts(&self) -> (i64, String, String) {
        let relative_container = Path::new(&self.snapshot_relative_repository)
            .parent()
            .and_then(Path::to_str)
            .expect("snapshot container should be a UTF-8 relative path")
            .to_owned();
        let name = Path::new(&relative_container)
            .file_name()
            .and_then(|name| name.to_str())
            .expect("snapshot container should have a UTF-8 name");
        let claim = name
            .strip_prefix("claim-")
            .expect("snapshot container should be a claim");
        let (operation_id, nonce) = claim
            .split_once('-')
            .expect("snapshot claim should contain an ID and nonce");
        (
            operation_id
                .parse()
                .expect("snapshot operation ID should be numeric"),
            nonce.to_owned(),
            relative_container,
        )
    }

    fn snapshot_row_count(&self) -> i64 {
        self.connection()
            .query_row(
                "SELECT COUNT(*) FROM proposal_snapshots WHERE proposal_id = ?1",
                [self.proposal_id],
                |row| row.get(0),
            )
            .expect("snapshot count should be queryable")
    }
}

#[test]
fn stop_commits_terminal_states_before_ambiguous_snapshot_cleanup() {
    let mut prepared = PreparedProposal::new("terminal-before-delete");
    fs::write(
        prepared.snapshot_container().join(".owner"),
        b"not-the-owned-nonce",
    )
    .expect("ownership marker should be made ambiguous");

    let stopped = prepared
        .coordinator
        .finish_run(
            Actor::Coordinator,
            prepared.run_id,
            "stopped",
            "wp2-cleanup-stop",
            &[],
        )
        .expect("Run stop should commit despite best-effort snapshot cleanup");
    assert_eq!(stopped.outcome, "pass", "{stopped:?}");
    assert_eq!(stopped.state, "stopped", "{stopped:?}");

    let connection = prepared.connection();
    let run_state: String = connection
        .query_row(
            "SELECT state FROM runs WHERE id = ?1",
            [prepared.run_id],
            |row| row.get(0),
        )
        .unwrap();
    let proposal_state: String = connection
        .query_row(
            "SELECT state FROM proposals WHERE id = ?1",
            [prepared.proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(run_state, "stopped");
    assert_eq!(proposal_state, "stopped");
    assert_eq!(prepared.snapshot_row_count(), 1);
    assert!(prepared.snapshot_repository.is_dir());
    let cleanup_reviews: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE proposal_id = ?1 AND kind = 'proposal-snapshot-cleanup' AND state = 'open'",
            [prepared.proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(cleanup_reviews, 1);
}

#[test]
fn terminal_attempt_with_workspace_path_blocks_snapshot_cleanup() {
    let mut prepared = PreparedProposal::new("terminal-workspace-blocks");
    let assignment = prepared
        .coordinator
        .assign_check(Actor::Coordinator, prepared.proposal_id, CheckKind::Task)
        .expect("check should be assigned");
    let assignment_id = integer_id(&assignment, "assignment_id");
    prepared
        .coordinator
        .record_check(
            Actor::Checker,
            assignment_id,
            &prepared.proposal_hash,
            Outcome::Pass,
            "terminal attempt result",
        )
        .expect("check result should make the attempt terminal");
    let connection = prepared.connection();
    connection
        .execute(
            "UPDATE check_attempts
             SET workspace_path = 'checks/attempt-terminal/repository'
             WHERE id = ?1",
            [assignment_id],
        )
        .unwrap();
    drop(connection);

    let stopped = prepared
        .coordinator
        .finish_run(
            Actor::Coordinator,
            prepared.run_id,
            "stopped",
            "wp2-cleanup-terminal-workspace",
            &[],
        )
        .expect("unsafe workspace cleanup should be workflow review data");
    assert_eq!(stopped.outcome, "review", "{stopped:?}");

    assert_eq!(prepared.snapshot_row_count(), 1);
    assert!(prepared.snapshot_repository.is_dir());
    let connection = prepared.connection();
    let attempt: (String, Option<String>) = connection
        .query_row(
            "SELECT state, workspace_path FROM check_attempts WHERE id = ?1",
            [assignment_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    assert_eq!(attempt.0, "submitted");
    assert_eq!(
        attempt.1.as_deref(),
        Some("checks/attempt-terminal/repository")
    );
    let cleanup_reviews: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE proposal_id = ?1 AND kind = 'proposal-snapshot-cleanup'",
            [prepared.proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(cleanup_reviews, 0, "blocked cleanup is not ambiguous");
}

#[test]
fn ambiguous_staging_claim_retains_valid_final_snapshot_and_one_review() {
    let mut prepared = PreparedProposal::new("ambiguous-staging");
    let original = fs::read(prepared.snapshot_repository.join("src/lib.rs"))
        .expect("snapshot content should be readable");
    let (operation_id, nonce, relative_container) = prepared.snapshot_claim_parts();
    let connection = prepared.connection();
    connection
        .execute(
            "INSERT INTO operation_claims(
                id, kind, run_id, slice_id, proposal_id,
                temporary_path, ownership_nonce, created_at
             ) VALUES (?1, 'proposal-snapshot', ?2, ?3, NULL, ?4, ?5, 1700000200)",
            params![
                operation_id,
                prepared.run_id,
                prepared.slice_id,
                relative_container,
                nonce
            ],
        )
        .expect("interrupted snapshot claim should be recreated");
    drop(connection);
    let container_name = prepared
        .snapshot_container()
        .file_name()
        .expect("snapshot container should have a name")
        .to_owned();
    let staging = prepared
        .snapshot_container()
        .with_file_name(format!(".staging-{}", container_name.to_string_lossy()));
    fs::create_dir(&staging).expect("unowned staging collision should be created");
    fs::write(staging.join("sentinel"), b"must survive")
        .expect("unowned staging sentinel should be written");

    for attempt in 0..2 {
        let recovery = prepared
            .coordinator
            .recover(Actor::Coordinator, "wp2-cleanup-ambiguous")
            .expect("recovery should report the ambiguity");
        assert_eq!(
            recovery.outcome, "review",
            "attempt {attempt}: {recovery:?}"
        );
        assert_eq!(
            fs::read(prepared.snapshot_repository.join("src/lib.rs")).unwrap(),
            original,
            "attempt {attempt}: valid final snapshot was removed or changed"
        );
        assert_eq!(
            fs::read(staging.join("sentinel")).unwrap(),
            b"must survive",
            "attempt {attempt}: unowned staging path was removed"
        );
    }

    assert_eq!(prepared.snapshot_row_count(), 1);
    let connection = prepared.connection();
    let reviews: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE run_id = ?1 AND slice_id = ?2
                   AND kind = 'proposal-snapshot-ambiguous' AND state = 'open'",
            params![prepared.run_id, prepared.slice_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(reviews, 1, "recovery must create an idempotent review");
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE id = ?1",
            [operation_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(claims, 1, "ambiguous operation must remain recoverable");
}

#[test]
fn recovery_sweep_removes_snapshot_left_after_terminal_commit() {
    let mut prepared = PreparedProposal::new("recovery-sweep");
    let connection = prepared.connection();
    connection
        .execute(
            "UPDATE proposals SET state = 'superseded' WHERE id = ?1",
            [prepared.proposal_id],
        )
        .unwrap();
    connection
        .execute(
            "UPDATE slices
             SET state = 'approved', current_proposal_id = NULL
             WHERE id = ?1",
            [prepared.slice_id],
        )
        .unwrap();
    drop(connection);

    let recovery = prepared
        .coordinator
        .recover(Actor::Coordinator, "wp2-cleanup-sweep")
        .expect("recovery sweep should succeed");
    assert_eq!(recovery.outcome, "pass", "{recovery:?}");
    assert!(!prepared.snapshot_repository.exists());
    let connection = prepared.connection();
    for table in ["proposal_snapshots", "proposal_snapshot_entries"] {
        let count: i64 = connection
            .query_row(
                &format!("SELECT COUNT(*) FROM {table} WHERE proposal_id = ?1"),
                [prepared.proposal_id],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(count, 0, "recovery sweep retained {table}");
    }
    let proposal_state: String = connection
        .query_row(
            "SELECT state FROM proposals WHERE id = ?1",
            [prepared.proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(proposal_state, "superseded");
}

#[test]
fn recovered_run_stop_revokes_attempt_and_sweeps_snapshot() {
    let mut prepared = PreparedProposal::new("recovered-run-stop");
    let assignment = prepared
        .coordinator
        .assign_check(Actor::Coordinator, prepared.proposal_id, CheckKind::Task)
        .expect("check should be assigned");
    let assignment_id = integer_id(&assignment, "assignment_id");
    let connection = prepared.connection();
    connection
        .execute(
            "UPDATE runs SET state = 'stopping' WHERE id = ?1",
            [prepared.run_id],
        )
        .unwrap();
    connection
        .execute(
            "INSERT INTO operation_claims(kind, run_id, created_at)
             VALUES ('run-stop', ?1, 1700000300)",
            [prepared.run_id],
        )
        .unwrap();
    let operation_id = connection.last_insert_rowid();
    drop(connection);

    let recovery = prepared
        .coordinator
        .recover(Actor::Coordinator, "wp2-cleanup-run-stop")
        .expect("interrupted Run stop should recover");
    assert_eq!(recovery.outcome, "pass", "{recovery:?}");
    assert_eq!(
        recovery.data["completed_stop_run_ids"],
        serde_json::json!([prepared.run_id]),
        "{recovery:?}"
    );
    assert!(!prepared.worker_copy.exists());
    assert!(!prepared.snapshot_repository.exists());
    let connection = prepared.connection();
    let states: (String, String, String, String) = connection
        .query_row(
            "SELECT r.state, s.state, p.state, t.state
             FROM runs r
             JOIN slices s ON s.run_id = r.id
             JOIN proposals p ON p.slice_id = s.id
             JOIN check_assignments a ON a.proposal_id = p.id
             JOIN check_attempts t ON t.assignment_id = a.id
             WHERE r.id = ?1 AND a.id = ?2",
            params![prepared.run_id, assignment_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .unwrap();
    assert_eq!(
        states,
        (
            "stopped".to_owned(),
            "stopped".to_owned(),
            "stopped".to_owned(),
            "revoked".to_owned(),
        )
    );
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE id = ?1",
            [operation_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(claims, 0);
    let snapshots: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM proposal_snapshots WHERE proposal_id = ?1",
            [prepared.proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(snapshots, 0);
    assert_eq!(prepared.proposal_hash.len(), 64);
}
