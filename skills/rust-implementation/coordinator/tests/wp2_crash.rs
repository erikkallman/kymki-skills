use rusqlite::{Connection, OptionalExtension};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::time::{SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");
const PRE_FINAL_FAILPOINTS: &[&str] = &[
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_PREPARE",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_CREATE",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_COPY",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_PROMOTE",
];
const FINAL_FAILPOINT: &str = "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_FINALIZE";
const ALL_FAILPOINTS: &[&str] = &[
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_PREPARE",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_CREATE",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_COPY",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_PROMOTE",
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_FINALIZE",
];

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
            "implementation-coordinator-wp2-crash-{name}-{}-{nonce}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp2_crash_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .expect("test manifest should be written");
        fs::write(
            path.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    1\n}\n",
        )
        .expect("test source should be written");
        Self { path }
    }

    fn database(&self) -> PathBuf {
        self.path
            .join(".implementation-skills/coordination.sqlite3")
    }

    fn runtime(&self) -> PathBuf {
        self.path.join(".implementation-skills")
    }

    fn run(
        &self,
        command: &str,
        actor: &str,
        options: &[(&str, &str)],
        failpoint: Option<&str>,
    ) -> Output {
        let mut process = Command::new(BINARY);
        process
            .arg("--repo")
            .arg(&self.path)
            .arg(command)
            .arg("--actor")
            .arg(actor)
            // A Cargo process running this test owns its jobserver. The
            // coordinator starts separate Cargo processes for fixture
            // repositories, so they must not inherit that private jobserver.
            .env_remove("CARGO_MAKEFLAGS")
            .env_remove("MAKEFLAGS")
            .env_remove("MFLAGS");
        for inherited in ALL_FAILPOINTS {
            process.env_remove(inherited);
        }
        for (name, value) in options {
            process.arg(format!("--{name}")).arg(value);
        }
        if let Some(failpoint) = failpoint {
            process.env(failpoint, "1");
        }
        process.output().expect("coordinator process should start")
    }

    fn success(&self, command: &str, actor: &str, options: &[(&str, &str)]) -> Value {
        parse_success(self.run(command, actor, options, None))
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

        let mode = if metadata.is_dir() { 0o700 } else { 0o600 };
        fs::set_permissions(path, fs::Permissions::from_mode(mode))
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

fn parse_success(output: Output) -> Value {
    assert!(
        output.status.success(),
        "command failed: stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(
        output.stderr.is_empty(),
        "successful command wrote stderr: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).expect("successful command should return JSON")
}

struct PreparedWorker {
    repository: TestRepository,
    slice_id: i64,
    token: String,
}

impl PreparedWorker {
    fn new(name: &str) -> Self {
        let repository = TestRepository::new(name);
        let run = repository.success(
            "run-create",
            "coordinator",
            &[
                ("task", "Change measured behavior"),
                ("acceptance", "The observable value changes"),
                ("plan", "One vertical Work Slice"),
            ],
        );
        let run_id = run["ids"]["run_id"]
            .as_i64()
            .expect("run-create should return a Run ID");
        let run_text = run_id.to_string();
        let baseline = repository.success(
            "run-baseline",
            "coordinator",
            &[("run", &run_text), ("owner", "wp2-crash-setup")],
        );
        assert_eq!(baseline["outcome"], "pass", "{baseline:?}");

        let focused_test = "cargo test --lib --offline";
        let slice = repository.success(
            "slice-add",
            "coordinator",
            &[
                ("run", &run_text),
                ("behavior", "Return a changed measured value"),
                ("test-boundary", "The public measured_value function"),
                ("focused-test", focused_test),
                ("compiler-check", "cargo check --all-targets --offline"),
            ],
        );
        let slice_id = slice["ids"]["slice_id"]
            .as_i64()
            .expect("slice-add should return a Work Slice ID");
        let slice_text = slice_id.to_string();
        let worker = repository.success(
            "worker-copy",
            "coordinator",
            &[("slice", &slice_text), ("owner", "wp2-crash-setup")],
        );
        let worker_copy = PathBuf::from(
            worker["data"]["worker_copy"]
                .as_str()
                .expect("worker-copy should return its path"),
        );
        let token = worker["data"]["worker_token"]
            .as_str()
            .expect("worker-copy should return its token")
            .to_owned();
        fs::write(
            worker_copy.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    2\n}\n",
        )
        .expect("Worker change should be written");

        for (kind, command, output, outcome) in [
            (
                "failing",
                focused_test,
                "focused test failed before implementation",
                "fail",
            ),
            (
                "passing",
                focused_test,
                "focused test passed after implementation",
                "pass",
            ),
            (
                "package",
                "cargo test --all-targets --offline",
                "affected package passed",
                "pass",
            ),
        ] {
            let evidence = repository.success(
                "evidence-record",
                "worker",
                &[
                    ("slice", &slice_text),
                    ("worker-token", &token),
                    ("kind", kind),
                    ("command", command),
                    ("output", output),
                    ("outcome", outcome),
                ],
            );
            assert_eq!(evidence["outcome"], "pass", "{evidence:?}");
        }

        Self {
            repository,
            slice_id,
            token,
        }
    }

    fn submit(&self, failpoint: Option<&str>) -> Output {
        let slice = self.slice_id.to_string();
        self.repository.run(
            "proposal-submit",
            "worker",
            &[
                ("slice", &slice),
                ("worker-token", &self.token),
                ("commit-suggestion", "Change measured value"),
            ],
            failpoint,
        )
    }

    fn recover(&self) -> Value {
        self.repository
            .success("recover", "coordinator", &[("owner", "wp2-crash-recovery")])
    }
}

struct SnapshotClaim {
    preparation_id: i64,
    content_hash: String,
    staging: PathBuf,
    final_path: PathBuf,
}

fn snapshot_claim(worker: &PreparedWorker) -> SnapshotClaim {
    let connection = Connection::open(worker.repository.database()).unwrap();
    let (operation_id, relative, preparation_id, content_hash): (i64, String, i64, String) =
        connection
            .query_row(
                "SELECT c.id, c.temporary_path, pp.id, pp.content_hash
                 FROM operation_claims c
                 JOIN proposal_preparations pp ON pp.operation_id = c.id
                 WHERE c.kind = 'proposal-snapshot' AND c.slice_id = ?1",
                [worker.slice_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            )
            .expect("crash should leave one durable proposal preparation");
    let final_path = worker.repository.runtime().join(relative);
    let name = final_path
        .file_name()
        .expect("claim path should have a final component");
    let staging = final_path.with_file_name(format!(".staging-{}", name.to_string_lossy()));
    assert!(operation_id > 0);
    SnapshotClaim {
        preparation_id,
        content_hash,
        staging,
        final_path,
    }
}

fn assert_no_transient_rows(connection: &Connection, context: &str) {
    for table in [
        "proposal_preparation_evidence",
        "proposal_preparation_files",
        "proposal_preparations",
    ] {
        let count: i64 = connection
            .query_row(&format!("SELECT COUNT(*) FROM {table}"), [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(count, 0, "{context}: {table} retained rows");
    }
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE kind = 'proposal-snapshot'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(claims, 0, "{context}: proposal claim retained");
}

fn assert_one_complete_generation_one(worker: &PreparedWorker, expected_hash: &str) -> i64 {
    let connection = Connection::open(worker.repository.database()).unwrap();
    assert_no_transient_rows(&connection, "complete proposal");
    let proposals: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM proposals WHERE slice_id = ?1",
            [worker.slice_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(proposals, 1);
    let (proposal_id, generation, state, content_hash): (i64, i64, String, String) = connection
        .query_row(
            "SELECT id, generation, state, content_hash
             FROM proposals WHERE slice_id = ?1",
            [worker.slice_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .unwrap();
    assert_eq!(generation, 1);
    assert_eq!(state, "checking");
    assert_eq!(content_hash, expected_hash);
    let current: i64 = connection
        .query_row(
            "SELECT current_proposal_id FROM slices WHERE id = ?1",
            [worker.slice_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(current, proposal_id);

    let file_count: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM proposal_files WHERE proposal_id = ?1",
            [proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert!(file_count > 0, "proposal must retain its changed files");
    let evidence_count: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM proposal_evidence WHERE proposal_id = ?1",
            [proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(evidence_count, 3);
    let (snapshot_hash, relative_path): (String, String) = connection
        .query_row(
            "SELECT snapshot_hash, relative_path
             FROM proposal_snapshots WHERE proposal_id = ?1",
            [proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap();
    let snapshot_entries: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM proposal_snapshot_entries WHERE proposal_id = ?1",
            [proposal_id],
            |row| row.get(0),
        )
        .unwrap();
    assert!(
        snapshot_entries > 0,
        "proposal snapshot must have a manifest"
    );
    assert_eq!(
        connection
            .query_row("PRAGMA foreign_key_check", [], |row| row
                .get::<_, String>(0))
            .optional()
            .unwrap(),
        None,
        "complete proposal must satisfy foreign keys"
    );
    let snapshot_path = worker.repository.runtime().join(relative_path);
    assert!(
        snapshot_path.is_dir(),
        "proposal snapshot must remain durable"
    );
    assert!(!snapshot_hash.is_empty());
    proposal_id
}

#[test]
fn pre_final_proposal_crashes_recover_cleanly_and_retry_as_generation_one() {
    for failpoint in PRE_FINAL_FAILPOINTS {
        let worker = PreparedWorker::new(failpoint);
        let crashed = worker.submit(Some(failpoint));
        assert!(
            !crashed.status.success(),
            "{failpoint} did not stop proposal-submit"
        );
        let claim = snapshot_claim(&worker);
        let recovery = worker.recover();
        assert_eq!(recovery["outcome"], "pass", "{failpoint}: {recovery:?}");
        assert_eq!(
            recovery["data"]["discarded_proposal_preparation_ids"],
            serde_json::json!([claim.preparation_id]),
            "{failpoint}: recovery should report the discarded preparation"
        );

        let connection = Connection::open(worker.repository.database()).unwrap();
        assert_no_transient_rows(&connection, failpoint);
        let proposal_count: i64 = connection
            .query_row(
                "SELECT COUNT(*) FROM proposals WHERE slice_id = ?1",
                [worker.slice_id],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(proposal_count, 0, "{failpoint}: partial proposal survived");
        drop(connection);
        assert!(!claim.staging.exists(), "{failpoint}: staging path leaked");
        assert!(!claim.final_path.exists(), "{failpoint}: final path leaked");

        let retried = parse_success(worker.submit(None));
        assert_eq!(retried["outcome"], "pass", "{failpoint}: {retried:?}");
        assert_eq!(retried["ids"]["proposal_hash"], claim.content_hash);
        let proposal_id = assert_one_complete_generation_one(&worker, &claim.content_hash);
        assert_eq!(retried["ids"]["proposal_id"], proposal_id);
    }
}

#[test]
fn crash_after_finalize_leaves_one_complete_proposal_and_no_transient_state() {
    let worker = PreparedWorker::new("after-finalize");
    let crashed = worker.submit(Some(FINAL_FAILPOINT));
    assert!(!crashed.status.success(), "finalize failpoint did not stop");

    let connection = Connection::open(worker.repository.database()).unwrap();
    let expected_hash: String = connection
        .query_row(
            "SELECT content_hash FROM proposals WHERE slice_id = ?1",
            [worker.slice_id],
            |row| row.get(0),
        )
        .expect("finalization should commit the proposal before crashing");
    drop(connection);
    let proposal_id = assert_one_complete_generation_one(&worker, &expected_hash);

    let recovery = worker.recover();
    assert_eq!(recovery["outcome"], "pass", "{recovery:?}");
    assert_eq!(
        recovery["data"],
        serde_json::json!({}),
        "post-final recovery should have no interrupted work: {recovery:?}"
    );
    assert_eq!(
        assert_one_complete_generation_one(&worker, &expected_hash),
        proposal_id,
        "recovery must preserve the committed proposal"
    );
}

#[test]
fn recovery_retains_an_unowned_snapshot_collision_and_reports_one_review() {
    let worker = PreparedWorker::new("unowned-collision");
    let crashed = worker.submit(Some(
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_PREPARE",
    ));
    assert!(!crashed.status.success());
    let claim = snapshot_claim(&worker);
    let parent = claim
        .staging
        .parent()
        .expect("staging path should have a parent");
    fs::create_dir(parent).expect("snapshot parent should be created");
    fs::create_dir(&claim.staging).expect("unowned collision should be created");
    fs::write(claim.staging.join("unowned-sentinel"), b"do not remove")
        .expect("collision sentinel should be written");

    for attempt in 0..2 {
        let recovery = worker.recover();
        assert_eq!(
            recovery["outcome"], "review",
            "attempt {attempt}: {recovery:?}"
        );
        assert_eq!(
            fs::read(claim.staging.join("unowned-sentinel")).unwrap(),
            b"do not remove",
            "attempt {attempt}: recovery removed an unowned path"
        );
    }

    let connection = Connection::open(worker.repository.database()).unwrap();
    let events: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE kind = 'proposal-snapshot-ambiguous' AND state = 'open'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(events, 1, "repeated recovery must not duplicate the review");
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE kind = 'proposal-snapshot'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(claims, 1, "ambiguous ownership must retain the claim");
    let preparations: i64 = connection
        .query_row("SELECT COUNT(*) FROM proposal_preparations", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(
        preparations, 1,
        "ambiguous ownership must retain preparation"
    );
}
