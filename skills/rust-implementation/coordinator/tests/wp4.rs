use implementation_skills_coordinator::{
    Actor, CheckKind, Coordinator, Outcome, ToolResult, MAX_TOOL_RESULT_BYTES,
};
use rusqlite::{Connection, OptionalExtension};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const REASSIGN_PAUSE: &str = "IMPLEMENTATION_COORDINATOR_TEST_PAUSE_BEFORE_CHECK_REASSIGN_FINALIZE";
const CHECK_WORKSPACE_CRASH: &str =
    "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_WORKSPACE_CREATE";
const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");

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
            "implementation-coordinator-wp4-{name}-{}-{nonce}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp4_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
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

    fn database_path(&self) -> PathBuf {
        self.path
            .join(".implementation-skills/coordination.sqlite3")
    }

    fn instance_parent(&self) -> Option<PathBuf> {
        let connection = Connection::open(self.database_path()).ok()?;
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

impl Drop for TestRepository {
    fn drop(&mut self) {
        if let Some(parent) = self.instance_parent() {
            if parent.exists() {
                make_tree_writable(&parent);
                fs::remove_dir_all(parent).expect("owned runtime should be removed");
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

fn run_crashing_check_assign(repository: &TestRepository, proposal_id: i64) -> ExitStatus {
    let proposal_id = proposal_id.to_string();
    Command::new(BINARY)
        .arg("--repo")
        .arg(&repository.path)
        .args([
            "check-assign",
            "--actor",
            "coordinator",
            "--proposal",
            &proposal_id,
            "--kind",
            "rust",
            "--owner",
            "wp4-crash-test",
        ])
        .env(CHECK_WORKSPACE_CRASH, "1")
        .status()
        .expect("crashing coordinator child should start")
}

struct AssignedProposal {
    repository: TestRepository,
    proposal_id: i64,
    proposal_hash: String,
    assignment_id: i64,
    attempt_id: i64,
    workspace_root: PathBuf,
}

fn assigned_proposal(name: &str) -> AssignedProposal {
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
        .verify_run_baseline(Actor::Coordinator, run_id, "wp4-test")
        .expect("test baseline should run");
    assert_eq!(baseline.outcome, "pass", "{baseline:?}");
    let focused = "cargo test --lib --offline";
    let slice = coordinator
        .add_slice(
            Actor::Coordinator,
            run_id,
            "Return a changed measured value",
            "The public measured_value function",
            focused,
            "cargo check --all-targets --offline",
            false,
            false,
            &[],
        )
        .expect("test Work Slice should be added");
    let slice_id = integer_id(&slice, "slice_id");
    let worker = coordinator
        .create_worker_copy(Actor::Coordinator, slice_id, "wp4-test")
        .expect("Worker Copy should be created");
    let worker_copy = PathBuf::from(text_data(&worker, "worker_copy"));
    let token = text_data(&worker, "worker_token");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker change should be written");
    for (kind, command, outcome) in [
        ("failing", focused, Outcome::Fail),
        ("passing", focused, Outcome::Pass),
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
                &format!("{kind} evidence"),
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
    let assignment = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Task)
        .expect("Task Check should be assigned");
    let assignment_id = integer_id(&assignment, "assignment_id");
    let attempt_id = integer_id(&assignment, "attempt_id");
    let workspace_root = PathBuf::from(
        assignment.data["checker_workspace"]["root"]
            .as_str()
            .expect("assignment should expose its tool-owned workspace root"),
    );
    let environment_bytes = fs::read(workspace_root.join("context/environment.json"))
        .expect("Checker Workspace should include its Cargo environment");
    let environment: Value = serde_json::from_slice(&environment_bytes)
        .expect("Checker Workspace environment should be JSON");
    let cargo_target = PathBuf::from(
        environment["variables"]["CARGO_TARGET_DIR"]
            .as_str()
            .expect("Checker Workspace should name CARGO_TARGET_DIR"),
    );
    assert!(cargo_target.is_absolute());
    assert!(cargo_target.exists());
    assert!(!cargo_target.starts_with(&workspace_root));
    assert_eq!(
        assignment.data["checker_workspace"]["artifacts"]["environment"]["bytes"],
        environment_bytes.len()
    );
    assert_eq!(
        assignment.data["checker_workspace"]["artifacts"]["environment"]["sha256"]
            .as_str()
            .unwrap()
            .len(),
        64
    );
    drop(coordinator);
    AssignedProposal {
        repository,
        proposal_id,
        proposal_hash,
        assignment_id,
        attempt_id,
        workspace_root,
    }
}

#[test]
fn replacement_revokes_old_credential_and_preserves_logical_assignment() {
    let fixture = assigned_proposal("replacement-wins");
    let mut coordinator = fixture.repository.coordinator();
    let replacement = coordinator
        .reassign_check(
            Actor::Coordinator,
            fixture.attempt_id,
            "the first checker became unavailable",
        )
        .expect("outstanding check should be replaceable");
    assert_eq!(replacement.outcome, "pass", "{replacement:?}");
    assert_eq!(
        integer_id(&replacement, "assignment_id"),
        fixture.assignment_id
    );
    assert_eq!(
        integer_id(&replacement, "old_attempt_id"),
        fixture.attempt_id
    );
    let new_attempt_id = integer_id(&replacement, "attempt_id");
    assert_ne!(new_attempt_id, fixture.attempt_id);
    let new_workspace = PathBuf::from(
        replacement.data["checker_workspace"]["root"]
            .as_str()
            .expect("replacement should expose its private workspace"),
    );
    assert!(new_workspace.exists());
    assert!(
        !fixture.workspace_root.exists(),
        "revoked attempt workspace should be removed after authorization changes"
    );

    let old_show = coordinator.show_proposal(Actor::Checker, fixture.attempt_id);
    assert!(
        old_show.is_err(),
        "revoked checker could still load its proposal"
    );
    let old_record = coordinator.record_check(
        Actor::Checker,
        fixture.attempt_id,
        &fixture.proposal_hash,
        Outcome::Pass,
        "stale result",
    );
    assert!(old_record.is_err(), "revoked checker could still record");
    coordinator
        .show_proposal(Actor::Checker, new_attempt_id)
        .expect("replacement checker should be authorized");

    let connection = Connection::open(fixture.repository.database_path())
        .expect("coordination database should be readable");
    let old: (i64, String, Option<i64>, Option<String>) = connection
        .query_row(
            "SELECT assignment_id, state, replaced_by_attempt_id, workspace_path
             FROM check_attempts WHERE id = ?1",
            [fixture.attempt_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .expect("old attempt should remain auditable");
    assert_eq!(old.0, fixture.assignment_id);
    assert_eq!(old.1, "revoked");
    assert_eq!(old.2, Some(new_attempt_id));
    assert_eq!(old.3, None);
    let new: (i64, String) = connection
        .query_row(
            "SELECT assignment_id, state FROM check_attempts WHERE id = ?1",
            [new_attempt_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .expect("replacement attempt should exist");
    assert_eq!(new, (fixture.assignment_id, "assigned".to_owned()));
    let history: (String, i64) = connection
        .query_row(
            "SELECT reason, created_at FROM workflow_history
             WHERE proposal_id = ?1 AND subject = 'check-attempt'
             ORDER BY id DESC LIMIT 1",
            [fixture.proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .expect("replacement should be in workflow history");
    assert!(history.0.contains(&fixture.attempt_id.to_string()));
    assert!(history.0.contains(&new_attempt_id.to_string()));
    assert!(history.0.contains("first checker became unavailable"));
    assert!(history.1 > 0);
    drop(connection);

    coordinator
        .record_check(
            Actor::Checker,
            new_attempt_id,
            &fixture.proposal_hash,
            Outcome::Pass,
            "replacement result",
        )
        .expect("replacement checker should satisfy the logical assignment");
    let submitted_replacement =
        coordinator.reassign_check(Actor::Coordinator, new_attempt_id, "too late to replace");
    assert!(
        submitted_replacement.is_err(),
        "a submitted logical assignment was replaceable"
    );
}

#[test]
fn result_wins_while_replacement_stages_and_new_attempt_is_aborted() {
    let fixture = assigned_proposal("result-race");
    let barrier = std::env::temp_dir().join(format!(
        "implementation-coordinator-wp4-barrier-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock must be after the Unix epoch")
            .as_nanos()
    ));
    let recorder_attempt = fixture.attempt_id;
    let recorder_hash = fixture.proposal_hash.clone();
    // Coordinator::open briefly takes the Writer Lock for schema validation,
    // so open the independent recorder before the replacement owns that lock.
    let mut recording_coordinator = fixture.repository.coordinator();
    let attempt_id = fixture.attempt_id.to_string();
    let replacement = Command::new(BINARY)
        .arg("--repo")
        .arg(&fixture.repository.path)
        .args([
            "check-reassign",
            "--actor",
            "coordinator",
            "--attempt",
            &attempt_id,
            "--reason",
            "exercise the result/replacement race",
            "--owner",
            "wp4-result-race",
        ])
        .env(REASSIGN_PAUSE, &barrier)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("replacement child should start");

    for _ in 0..1_000 {
        if barrier.join("ready").exists() {
            break;
        }
        thread::sleep(Duration::from_millis(5));
    }
    assert!(
        barrier.join("ready").exists(),
        "replacement did not reach its pre-finalization barrier"
    );
    let recorder = thread::spawn(move || {
        recording_coordinator.record_check(
            Actor::Checker,
            recorder_attempt,
            &recorder_hash,
            Outcome::Pass,
            "the original checker won",
        )
    });
    for _ in 0..1_000 {
        let connection = Connection::open(fixture.repository.database_path())
            .expect("coordination database should be readable during the race");
        let result_exists: bool = connection
            .query_row(
                "SELECT EXISTS(
                    SELECT 1 FROM check_results WHERE assignment_id = ?1
                 )",
                [fixture.assignment_id],
                |row| row.get(0),
            )
            .expect("result commit should be observable");
        if result_exists {
            break;
        }
        thread::sleep(Duration::from_millis(5));
    }
    let result_committed: bool = Connection::open(fixture.repository.database_path())
        .expect("coordination database should be readable")
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM check_results WHERE assignment_id = ?1)",
            [fixture.assignment_id],
            |row| row.get(0),
        )
        .expect("result commit should be observable");
    assert!(
        result_committed,
        "old checker did not commit before replacement finalization"
    );
    fs::write(barrier.join("continue"), b"continue").expect("barrier should be released");
    let replacement = replacement
        .wait_with_output()
        .expect("replacement child should exit");
    let recorded = recorder.join().expect("recording thread should not panic");
    recorded.expect("old checker should remain authorized throughout staging");
    assert!(
        !replacement.status.success(),
        "replacement unexpectedly won after the old checker submitted: {}",
        String::from_utf8_lossy(&replacement.stdout)
    );

    let connection = Connection::open(fixture.repository.database_path())
        .expect("coordination database should be readable");
    let result_attempt: i64 = connection
        .query_row(
            "SELECT attempt_id FROM check_results WHERE assignment_id = ?1",
            [fixture.assignment_id],
            |row| row.get(0),
        )
        .expect("winning result should be stored");
    assert_eq!(result_attempt, fixture.attempt_id);
    let attempts = {
        let mut statement = connection
            .prepare(
                "SELECT id, state, workspace_path, replaced_by_attempt_id
                 FROM check_attempts WHERE assignment_id = ?1 ORDER BY id",
            )
            .expect("attempt history should be queryable");
        statement
            .query_map([fixture.assignment_id], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, Option<String>>(2)?,
                    row.get::<_, Option<i64>>(3)?,
                ))
            })
            .expect("attempt history rows should load")
            .collect::<std::result::Result<Vec<_>, _>>()
            .expect("attempt history should collect")
    };
    assert_eq!(attempts.len(), 2, "one replacement should have been staged");
    assert_eq!(attempts[0].0, fixture.attempt_id);
    assert_eq!(attempts[0].1, "submitted");
    assert_eq!(attempts[0].3, None);
    assert_eq!(attempts[1].1, "aborted");
    assert_eq!(attempts[1].2, None);
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE kind = 'check-workspace'",
            [],
            |row| row.get(0),
        )
        .expect("workspace claims should be countable");
    assert_eq!(claims, 0);
    drop(connection);
    if barrier.exists() {
        fs::remove_dir_all(barrier).expect("test barrier should be removed");
    }
}

#[test]
fn status_reports_bounded_attempt_history_age_and_coordinator_actions() {
    let fixture = assigned_proposal("status-history");
    let mut coordinator = fixture.repository.coordinator();
    let mut current_attempt_id = fixture.attempt_id;
    for replacement_number in 1..=7 {
        let replacement = coordinator
            .reassign_check(
                Actor::Coordinator,
                current_attempt_id,
                &format!("status history replacement {replacement_number}"),
            )
            .expect("each outstanding attempt should be replaceable");
        current_attempt_id = integer_id(&replacement, "attempt_id");
    }

    let status = coordinator
        .proposal_status(Actor::Coordinator, fixture.proposal_id)
        .expect("proposal status should be observable");
    assert_eq!(status.outcome, "pass", "{status:?}");
    assert_eq!(status.state, "checking", "{status:?}");
    assert!(status.json_line().unwrap().len() <= MAX_TOOL_RESULT_BYTES);
    let checks = status.data["required_checks"]
        .as_array()
        .expect("status should contain one view per required check");
    let task = checks
        .iter()
        .find(|check| check["kind"] == "task")
        .expect("Task Check status should be present");
    assert_eq!(task["assignment_id"], fixture.assignment_id);
    assert_eq!(task["current_attempt_id"], current_attempt_id);
    assert_eq!(task["attempt_state"], "assigned");
    assert!(task["issued_at"].as_i64().unwrap() > 0);
    assert!(task["age_seconds"].as_i64().unwrap() >= 0);
    assert_eq!(task["workspace_ready"], true);
    assert_eq!(task["total_attempts"], 8);
    let recent = task["recent_attempts"]
        .as_array()
        .expect("attempt history should be an array");
    assert_eq!(recent.len(), 5, "status history must remain bounded");
    assert!(recent.iter().all(|attempt| attempt["state"] == "revoked"));
    assert!(recent
        .iter()
        .all(|attempt| attempt["completed_at"].is_i64()));
    assert!(recent
        .iter()
        .all(|attempt| attempt["replaced_by_attempt_id"].is_i64()));

    let rust = checks
        .iter()
        .find(|check| check["kind"] == "rust")
        .expect("Rust Check status should be present");
    assert_eq!(rust["assignment_state"], "unassigned");
    assert_eq!(rust["total_attempts"], 0);
    for expected in ["check-assign", "check-reassign", "proposal-status"] {
        assert!(
            status
                .allowed_next_actions
                .iter()
                .any(|action| action == expected),
            "status did not advertise {expected}: {status:?}"
        );
    }
    assert!(status.allowed_next_actions.iter().all(|action| matches!(
        action.as_str(),
        "check-assign"
            | "check-reassign"
            | "proposal-status"
            | "recover"
            | "review-resolve"
            | "apply"
            | "run-show"
    )));
    assert!(!status
        .allowed_next_actions
        .iter()
        .any(|action| matches!(action.as_str(), "proposal-show" | "check-record")));

    coordinator
        .record_check(
            Actor::Checker,
            current_attempt_id,
            &fixture.proposal_hash,
            Outcome::Pass,
            "status lifecycle result",
        )
        .expect("current attempt should submit");
    let submitted = coordinator
        .proposal_status(Actor::Coordinator, fixture.proposal_id)
        .expect("submitted attempt should remain visible while Rust is unassigned");
    let submitted_task = submitted.data["required_checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|check| check["kind"] == "task")
        .unwrap();
    assert_eq!(submitted_task["attempt_state"], "submitted");
    assert_eq!(submitted_task["result"]["result"], "pass");
    assert_eq!(submitted_task["result"]["attempt_id"], current_attempt_id);
    assert!(submitted_task["result"]["evidence_sha256"].is_string());
    assert!(submitted
        .evidence_refs
        .iter()
        .any(|reference| reference.table == "check_results"));
}

#[test]
fn initial_staging_crash_is_aborted_and_same_assignment_retries() {
    let fixture = assigned_proposal("initial-staging-crash");
    let crashed = run_crashing_check_assign(&fixture.repository, fixture.proposal_id);
    assert!(!crashed.success(), "failpoint child unexpectedly completed");

    let connection = Connection::open(fixture.repository.database_path())
        .expect("coordination database should be readable after the crash");
    let rust_assignment_id: i64 = connection
        .query_row(
            "SELECT id FROM check_assignments
             WHERE proposal_id = ?1 AND kind = 'rust'",
            [fixture.proposal_id],
            |row| row.get(0),
        )
        .expect("crashed preparation should leave its logical assignment");
    let staging_state: String = connection
        .query_row(
            "SELECT state FROM check_attempts WHERE assignment_id = ?1",
            [rust_assignment_id],
            |row| row.get(0),
        )
        .expect("crashed preparation should leave its staging attempt");
    assert_eq!(staging_state, "staging");
    drop(connection);

    let mut coordinator = fixture.repository.coordinator();
    let staging_status = coordinator
        .proposal_status(Actor::Coordinator, fixture.proposal_id)
        .expect("interrupted staging attempt should be observable");
    let staging_rust = staging_status.data["required_checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|check| check["kind"] == "rust")
        .unwrap();
    assert_eq!(staging_rust["attempt_state"], "staging");
    assert_eq!(staging_rust["workspace_ready"], false);
    assert!(staging_status
        .allowed_next_actions
        .iter()
        .any(|action| action == "recover"));
    assert!(!staging_status
        .allowed_next_actions
        .iter()
        .any(|action| action == "check-reassign"));
    let retry = coordinator
        .assign_check(Actor::Coordinator, fixture.proposal_id, CheckKind::Rust)
        .expect("retry should recover and prepare a fresh attempt");
    assert_eq!(integer_id(&retry, "assignment_id"), rust_assignment_id);

    let connection = Connection::open(fixture.repository.database_path())
        .expect("coordination database should be readable after retry");
    let states = connection
        .prepare(
            "SELECT state FROM check_attempts
             WHERE assignment_id = ?1 ORDER BY id",
        )
        .unwrap()
        .query_map([rust_assignment_id], |row| row.get::<_, String>(0))
        .unwrap()
        .collect::<std::result::Result<Vec<_>, _>>()
        .unwrap();
    assert_eq!(states, ["aborted", "assigned"]);
    let claims: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE kind = 'check-workspace'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(claims, 0);
    drop(connection);

    let retried_status = coordinator
        .proposal_status(Actor::Coordinator, fixture.proposal_id)
        .expect("retried assignment status should be observable");
    let retried_rust = retried_status.data["required_checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|check| check["kind"] == "rust")
        .unwrap();
    assert_eq!(retried_rust["attempt_state"], "assigned");
    assert_eq!(retried_rust["recent_attempts"][0]["state"], "aborted");
}

#[test]
fn check_reassign_cli_accepts_attempt_reason_and_owner() {
    let fixture = assigned_proposal("reassign-cli");
    let attempt_id = fixture.attempt_id.to_string();
    let output = Command::new(BINARY)
        .arg("--repo")
        .arg(&fixture.repository.path)
        .args([
            "check-reassign",
            "--actor",
            "coordinator",
            "--attempt",
            &attempt_id,
            "--reason",
            "replace through the public CLI",
            "--owner",
            "wp4-cli-test",
        ])
        .output()
        .expect("coordinator CLI should start");
    assert!(
        output.status.success(),
        "CLI replacement failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let result: Value = serde_json::from_slice(&output.stdout)
        .expect("CLI replacement should return one JSON result");
    assert_eq!(result["command"], "check-reassign");
    assert_eq!(result["outcome"], "pass");
    assert_eq!(result["ids"]["old_attempt_id"], fixture.attempt_id);
    assert_ne!(result["ids"]["attempt_id"], fixture.attempt_id);
}
