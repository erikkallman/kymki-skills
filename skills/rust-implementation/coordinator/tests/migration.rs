use implementation_skills_coordinator::{Actor, CheckKind, Coordinator};
use rusqlite::{Connection, OptionalExtension};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::time::{SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");
const V1_FIXTURE: &str = include_str!("fixtures/v1_coordination.sql");

struct LegacyFixture {
    repository: PathBuf,
    source: PathBuf,
}

impl LegacyFixture {
    fn new(name: &str) -> Self {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let base = std::env::temp_dir().join(format!(
            "implementation-coordinator-migration-{name}-{}-{nonce}",
            std::process::id()
        ));
        let repository = base.join("main");
        let source = base.join("legacy-worker");
        fs::create_dir_all(repository.join(".implementation-skills")).unwrap();
        fs::create_dir_all(source.join("src")).unwrap();
        fs::write(source.join("src/lib.rs"), b"pub fn value() -> i32 { 2 }\n").unwrap();
        fs::write(source.join("source-sentinel"), b"legacy source survives").unwrap();
        let database = repository.join(".implementation-skills/coordination.sqlite3");
        let connection = Connection::open(database).unwrap();
        connection.execute_batch(V1_FIXTURE).unwrap();
        connection
            .execute(
                "UPDATE slices SET worker_copy = ?1, worker_token_hash = 'legacy-token'
                 WHERE id = 201",
                [source.to_str().unwrap()],
            )
            .unwrap();
        drop(connection);
        Self { repository, source }
    }

    fn database(&self) -> PathBuf {
        self.repository
            .join(".implementation-skills/coordination.sqlite3")
    }

    fn run(&self, command: &str, arguments: &[&str], failpoint: Option<&str>) -> Output {
        let mut process = Command::new(BINARY);
        process
            .arg("--repo")
            .arg(&self.repository)
            .arg(command)
            .args(arguments);
        if let Some(failpoint) = failpoint {
            process.env(failpoint, "1");
        }
        process.output().unwrap()
    }

    fn assert_source_survives(&self) {
        assert_eq!(
            fs::read(self.source.join("source-sentinel")).unwrap(),
            b"legacy source survives"
        );
        assert_eq!(
            fs::read(self.source.join("src/lib.rs")).unwrap(),
            b"pub fn value() -> i32 { 2 }\n"
        );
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

impl Drop for LegacyFixture {
    fn drop(&mut self) {
        if let Some(parent) = self.instance_parent() {
            if parent.exists() {
                make_tree_writable(&parent);
                fs::remove_dir_all(parent).unwrap();
            }
        }
        if let Some(base) = self.repository.parent() {
            if base.exists() {
                make_tree_writable(base);
                fs::remove_dir_all(base).unwrap();
            }
        }
    }
}

fn make_tree_writable(path: &Path) {
    let metadata = fs::symlink_metadata(path).unwrap();
    if metadata.file_type().is_symlink() {
        return;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = if metadata.is_dir() { 0o700 } else { 0o600 };
        fs::set_permissions(path, fs::Permissions::from_mode(mode)).unwrap();
    }
    if metadata.is_dir() {
        for child in fs::read_dir(path).unwrap() {
            make_tree_writable(&child.unwrap().path());
        }
    }
}

fn parse_success(output: &Output) -> Value {
    assert!(
        output.status.success(),
        "command failed: stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

fn imported_state(fixture: &LegacyFixture) -> (String, String, i64) {
    let connection = Connection::open(fixture.database()).unwrap();
    connection
        .query_row(
            "SELECT l.state, s.worker_copy,
                    (SELECT COUNT(*) FROM operation_claims)
             FROM legacy_worker_copy_sources l
             JOIN slices s ON s.id = l.slice_id
             WHERE l.slice_id = 201",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .unwrap()
}

#[test]
fn legacy_worker_import_recovers_across_schema_claim_and_copy_crashes() {
    for failpoint in [
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_SCHEMA_COMMIT",
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_CLAIM",
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_COPY",
    ] {
        let fixture = LegacyFixture::new(failpoint);
        let crashed = fixture.run("init", &["--actor", "coordinator"], Some(failpoint));
        assert!(
            !crashed.status.success(),
            "{failpoint} did not stop the process"
        );
        fixture.assert_source_survives();

        let stale_container = {
            let connection = Connection::open(fixture.database()).unwrap();
            let relative: Option<String> = connection
                .query_row(
                    "SELECT temporary_path FROM operation_claims
                     WHERE kind = 'legacy-worker-import'",
                    [],
                    |row| row.get(0),
                )
                .optional()
                .unwrap();
            relative.map(|relative| fixture.instance_parent().unwrap().join(relative))
        };

        parse_success(&fixture.run("init", &["--actor", "coordinator"], None));
        let (state, stored, claims) = imported_state(&fixture);
        assert_eq!(state, "imported", "{failpoint}");
        assert!(!Path::new(&stored).is_absolute(), "{failpoint}");
        assert_eq!(claims, 0, "{failpoint}");
        if let Some(stale_container) = stale_container {
            let current_container = fixture.instance_parent().unwrap().join(
                Path::new(&stored)
                    .parent()
                    .expect("stored Worker Copy must have a container"),
            );
            if stale_container != current_container {
                assert!(!stale_container.exists(), "{failpoint} leaked staging");
            }
        }
        fixture.assert_source_survives();

        let finished = parse_success(&fixture.run(
            "run-finish",
            &[
                "--actor",
                "coordinator",
                "--run",
                "101",
                "--status",
                "stopped",
                "--owner",
                "migration-test",
            ],
            None,
        ));
        assert_eq!(finished["outcome"], "pass", "{finished:?}");
        fixture.assert_source_survives();
    }
}

#[test]
fn legacy_import_never_removes_an_unowned_collision() {
    let fixture = LegacyFixture::new("unowned-collision");
    let crashed = fixture.run(
        "init",
        &["--actor", "coordinator"],
        Some("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_CLAIM"),
    );
    assert!(!crashed.status.success());
    let connection = Connection::open(fixture.database()).unwrap();
    let relative: String = connection
        .query_row(
            "SELECT temporary_path FROM operation_claims
             WHERE kind = 'legacy-worker-import'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    drop(connection);
    let instance_parent = fixture.instance_parent().unwrap();
    fs::create_dir(&instance_parent).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&instance_parent, fs::Permissions::from_mode(0o700)).unwrap();
    }
    let collision = instance_parent.join(relative);
    fs::create_dir(&collision).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&collision, fs::Permissions::from_mode(0o700)).unwrap();
    }
    fs::write(collision.join("unowned-sentinel"), b"do not remove").unwrap();

    let recovery = parse_success(&fixture.run(
        "recover",
        &["--actor", "coordinator", "--owner", "collision-test"],
        None,
    ));
    assert_eq!(recovery["outcome"], "review", "{recovery:?}");
    assert_eq!(
        fs::read(collision.join("unowned-sentinel")).unwrap(),
        b"do not remove"
    );
    fixture.assert_source_survives();
    let connection = Connection::open(fixture.database()).unwrap();
    let events: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE kind = 'legacy-worker-import' AND state = 'open'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(events, 1);
    drop(connection);

    fs::remove_file(collision.join("unowned-sentinel")).unwrap();
    fs::remove_dir(&collision).unwrap();
    let recovered = parse_success(&fixture.run(
        "recover",
        &["--actor", "coordinator", "--owner", "collision-cleared"],
        None,
    ));
    assert_eq!(recovered["outcome"], "pass", "{recovered:?}");
    assert_eq!(imported_state(&fixture).0, "imported");
    fixture.assert_source_survives();
}

#[derive(Clone, Copy)]
enum LegacyProposalScenario {
    MatchingWorker,
    MainOverlay,
    Unprovable,
}

struct LegacyProposalFixture {
    repository: PathBuf,
    source: PathBuf,
}

impl LegacyProposalFixture {
    fn new(name: &str, scenario: LegacyProposalScenario) -> Self {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let base = std::env::temp_dir().join(format!(
            "implementation-coordinator-legacy-proposal-{name}-{}-{nonce}",
            std::process::id()
        ));
        let repository = base.join("main");
        let source = base.join("legacy-worker");
        fs::create_dir_all(repository.join(".implementation-skills")).unwrap();
        fs::create_dir_all(source.join("src")).unwrap();

        let base_content = b"pub fn value() -> i32 { 1 }\n";
        let proposed_content = b"pub fn value() -> i32 { 2 }\n";
        let worker_content = match scenario {
            LegacyProposalScenario::MatchingWorker => proposed_content.as_slice(),
            LegacyProposalScenario::MainOverlay | LegacyProposalScenario::Unprovable => {
                b"pub fn value() -> i32 { 99 }\n".as_slice()
            }
        };
        fs::write(source.join("src/lib.rs"), worker_content).unwrap();

        if matches!(
            scenario,
            LegacyProposalScenario::MainOverlay | LegacyProposalScenario::Unprovable
        ) {
            fs::create_dir(repository.join("src")).unwrap();
            fs::write(repository.join("src/lib.rs"), base_content).unwrap();
        }
        if matches!(scenario, LegacyProposalScenario::Unprovable) {
            fs::write(
                repository.join("unexpected.txt"),
                b"not in the legacy manifest",
            )
            .unwrap();
        }

        set_repository_modes(&source);
        set_repository_modes(&repository);
        let manifest_root = if repository.join("src").exists() {
            &repository
        } else {
            &source
        };
        let directory_mode = stored_mode(&manifest_root.join("src"));
        let file_mode = stored_mode(&manifest_root.join("src/lib.rs"));
        let base_hash = sha256_hex(base_content);
        let proposed_hash = sha256_hex(proposed_content);
        let database = repository.join(".implementation-skills/coordination.sqlite3");
        let connection = Connection::open(database).unwrap();
        connection.execute_batch(V1_FIXTURE).unwrap();
        let transaction = connection.unchecked_transaction().unwrap();
        transaction
            .execute(
                "UPDATE slices SET worker_copy = ?1, worker_token_hash = 'legacy-token'
                 WHERE id = 201",
                [source.to_str().unwrap()],
            )
            .unwrap();
        transaction
            .execute("DELETE FROM worker_manifest WHERE slice_id = 201", [])
            .unwrap();
        transaction
            .execute(
                "INSERT INTO worker_manifest(
                    slice_id, path, kind, mode, content_hash, worker_content_hash
                 ) VALUES (201, 'src', 'directory', ?1, ?2, ?2)",
                rusqlite::params![directory_mode, sha256_hex(b"directory")],
            )
            .unwrap();
        transaction
            .execute(
                "INSERT INTO worker_manifest(
                    slice_id, path, kind, mode, content_hash, worker_content_hash
                 ) VALUES (201, 'src/lib.rs', 'file', ?1, ?2, ?2)",
                rusqlite::params![file_mode, base_hash],
            )
            .unwrap();
        transaction
            .execute(
                "UPDATE proposal_files
                 SET base_mode = ?1, base_hash = ?2,
                     new_mode = ?1, new_hash = ?3, new_content = ?4
                 WHERE proposal_id = 301 AND path = 'src/lib.rs'",
                rusqlite::params![file_mode, base_hash, proposed_hash, proposed_content],
            )
            .unwrap();
        transaction.commit().unwrap();
        drop(connection);
        Self { repository, source }
    }

    fn database(&self) -> PathBuf {
        self.repository
            .join(".implementation-skills/coordination.sqlite3")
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
        Some(
            std::env::temp_dir()
                .canonicalize()
                .ok()?
                .join(format!("implementation-skills-runtime-{uuid}")),
        )
    }
}

impl Drop for LegacyProposalFixture {
    fn drop(&mut self) {
        if let Some(parent) = self.instance_parent() {
            if parent.exists() {
                make_tree_writable(&parent);
                fs::remove_dir_all(parent).unwrap();
            }
        }
        if let Some(base) = self.repository.parent() {
            if base.exists() {
                make_tree_writable(base);
                fs::remove_dir_all(base).unwrap();
            }
        }
    }
}

fn sha256_hex(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

#[cfg(unix)]
fn stored_mode(path: &Path) -> i64 {
    use std::os::unix::fs::PermissionsExt;

    i64::from(fs::metadata(path).unwrap().permissions().mode())
}

#[cfg(not(unix))]
fn stored_mode(path: &Path) -> i64 {
    if fs::metadata(path).unwrap().permissions().readonly() {
        0o444
    } else {
        0o666
    }
}

fn set_repository_modes(root: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;

        if root.join("src").exists() {
            fs::set_permissions(root.join("src"), fs::Permissions::from_mode(0o755)).unwrap();
        }
        if root.join("src/lib.rs").exists() {
            fs::set_permissions(root.join("src/lib.rs"), fs::Permissions::from_mode(0o644))
                .unwrap();
        }
        if root.join("unexpected.txt").exists() {
            fs::set_permissions(
                root.join("unexpected.txt"),
                fs::Permissions::from_mode(0o644),
            )
            .unwrap();
        }
    }
}

fn assign_legacy_proposal(
    coordinator: &mut Coordinator,
) -> implementation_skills_coordinator::ToolResult {
    coordinator
        .assign_check(Actor::Coordinator, 301, CheckKind::Scientific)
        .expect("legacy proposal check assignment should return a structured result")
}

fn proposal_snapshot_origin(fixture: &LegacyProposalFixture) -> Option<String> {
    Connection::open(fixture.database())
        .unwrap()
        .query_row(
            "SELECT origin FROM proposal_snapshots WHERE proposal_id = 301",
            [],
            |row| row.get(0),
        )
        .optional()
        .unwrap()
}

#[test]
fn legacy_proposal_snapshot_reconstructs_from_matching_imported_worker() {
    let fixture =
        LegacyProposalFixture::new("matching-worker", LegacyProposalScenario::MatchingWorker);
    let mut coordinator = Coordinator::open(&fixture.repository).unwrap();

    let assigned = assign_legacy_proposal(&mut coordinator);
    assert_eq!(assigned.outcome, "pass", "{assigned:?}");
    assert_eq!(
        proposal_snapshot_origin(&fixture).as_deref(),
        Some("legacy-worker-reconstructed")
    );
    assert_eq!(
        fs::read(fixture.source.join("src/lib.rs")).unwrap(),
        b"pub fn value() -> i32 { 2 }\n",
        "legacy reconstruction must not mutate its imported source"
    );
}

#[test]
fn legacy_proposal_snapshot_falls_back_to_proven_main_overlay() {
    let fixture = LegacyProposalFixture::new("main-overlay", LegacyProposalScenario::MainOverlay);
    let mut coordinator = Coordinator::open(&fixture.repository).unwrap();

    let assigned = assign_legacy_proposal(&mut coordinator);
    assert_eq!(assigned.outcome, "pass", "{assigned:?}");
    assert_eq!(
        proposal_snapshot_origin(&fixture).as_deref(),
        Some("legacy-main-overlay")
    );
    assert_eq!(
        fs::read(fixture.repository.join("src/lib.rs")).unwrap(),
        b"pub fn value() -> i32 { 1 }\n",
        "overlay reconstruction must not mutate Main"
    );
}

#[test]
fn unprovable_legacy_proposal_opens_one_review_without_a_snapshot() {
    let fixture = LegacyProposalFixture::new("unprovable", LegacyProposalScenario::Unprovable);
    let mut coordinator = Coordinator::open(&fixture.repository).unwrap();

    let first = assign_legacy_proposal(&mut coordinator);
    let second = assign_legacy_proposal(&mut coordinator);
    assert_eq!(first.outcome, "review", "{first:?}");
    assert_eq!(second.outcome, "review", "{second:?}");
    assert_eq!(
        first.ids.get("review_event_id"),
        second.ids.get("review_event_id"),
        "retries must return the same open review"
    );

    let connection = Connection::open(fixture.database()).unwrap();
    let (snapshots, open_reviews, claims): (i64, i64, i64) = connection
        .query_row(
            "SELECT
                (SELECT COUNT(*) FROM proposal_snapshots WHERE proposal_id = 301),
                (SELECT COUNT(*) FROM review_events
                 WHERE proposal_id = 301
                   AND kind = 'legacy-proposal-snapshot'
                   AND state = 'open'),
                (SELECT COUNT(*) FROM operation_claims
                 WHERE proposal_id = 301 AND kind = 'proposal-snapshot')",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .unwrap();
    assert_eq!(snapshots, 0, "an unproven reconstruction must not persist");
    assert_eq!(open_reviews, 1, "retries must not duplicate the review");
    assert_eq!(claims, 0, "rejected reconstruction must release its claim");
}
