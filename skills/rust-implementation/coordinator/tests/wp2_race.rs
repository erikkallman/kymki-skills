use implementation_skills_coordinator::{Actor, Coordinator, ToolResult};
use rusqlite::Connection;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new() -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock must be after the Unix epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-wp2-race-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp2_race_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .expect("test manifest should be written");
        fs::write(
            path.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    1\n}\n",
        )
        .expect("test source should be written");
        Self { path }
    }

    fn database_path(&self) -> PathBuf {
        self.path
            .join(".implementation-skills/coordination.sqlite3")
    }
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if !self.path.exists() {
            return;
        }
        make_tree_writable(&self.path);
        fs::remove_dir_all(&self.path).unwrap_or_else(|error| {
            panic!(
                "could not remove WP2 race repository {}: {error}",
                self.path.display()
            )
        });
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

fn prepare_worker(repository: &TestRepository) -> (i64, PathBuf, String, &'static str) {
    let mut coordinator = Coordinator::open(&repository.path).expect("coordinator should open");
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
        .verify_run_baseline(Actor::Coordinator, run_id, "wp2-race")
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
    let assignment = coordinator
        .create_worker_copy(Actor::Coordinator, slice_id, "wp2-race")
        .expect("Worker Copy should be created");
    (
        slice_id,
        PathBuf::from(text_data(&assignment, "worker_copy")),
        text_data(&assignment, "worker_token"),
        focused_test,
    )
}

fn wait_for_file(path: &Path, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if path.exists() {
            return true;
        }
        thread::sleep(Duration::from_millis(5));
    }
    path.exists()
}

fn assert_race_rejection(output: &Output) {
    assert_eq!(
        output.status.code(),
        Some(2),
        "mutated evidence command should fail; stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(
        output.stdout.is_empty(),
        "failed command wrote stdout: {}",
        String::from_utf8_lossy(&output.stdout)
    );
    let error: Value = serde_json::from_slice(&output.stderr)
        .expect("rejected evidence command should write one JSON error");
    assert_eq!(error["error"]["kind"], "invalid-command-or-state");
    assert!(
        error["error"]["message"].as_str().is_some_and(
            |message| message.contains("changed while evidence content was being captured")
        ),
        "unexpected rejection: {error}"
    );
}

#[test]
fn mutation_between_evidence_scans_rejects_without_partial_database_rows() {
    let repository = TestRepository::new();
    let (slice_id, worker_copy, worker_token, focused_test) = prepare_worker(&repository);
    let pause = repository.path.join("evidence-scan-pause");
    let ready = pause.join("ready");
    let proceed = pause.join("continue");
    let slice_text = slice_id.to_string();

    let child = Command::new(BINARY)
        .arg("--repo")
        .arg(&repository.path)
        .args([
            "evidence-record",
            "--actor",
            "worker",
            "--slice",
            &slice_text,
            "--worker-token",
            &worker_token,
            "--kind",
            "failing",
            "--command",
            focused_test,
            "--output",
            "focused test failed before the implementation",
            "--outcome",
            "fail",
        ])
        .env(
            "IMPLEMENTATION_COORDINATOR_TEST_PAUSE_BETWEEN_EVIDENCE_SCANS",
            &pause,
        )
        .env_remove("CARGO_MAKEFLAGS")
        .env_remove("MAKEFLAGS")
        .env_remove("MFLAGS")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("evidence-record child should start");

    if !wait_for_file(&ready, Duration::from_secs(8)) {
        fs::create_dir_all(&pause).expect("pause directory should be recoverable");
        fs::write(&proceed, "continue").expect("timed-out child should be released");
        let output = child
            .wait_with_output()
            .expect("timed-out child should finish");
        panic!(
            "evidence-record did not reach its between-scan pause; stdout={} stderr={}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        );
    }

    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker Copy should mutate while evidence capture is paused");
    fs::write(&proceed, "continue").expect("paused evidence command should be released");
    let output = child
        .wait_with_output()
        .expect("evidence-record child should finish");
    assert_race_rejection(&output);

    let connection =
        Connection::open(repository.database_path()).expect("database should be readable");
    let evidence_count: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM evidence WHERE slice_id = ?1",
            [slice_id],
            |row| row.get(0),
        )
        .expect("evidence count should be queryable");
    let snapshot_count: i64 = connection
        .query_row("SELECT COUNT(*) FROM evidence_snapshots", [], |row| {
            row.get(0)
        })
        .expect("evidence snapshot count should be queryable");
    assert_eq!(evidence_count, 0, "rejection inserted evidence");
    assert_eq!(snapshot_count, 0, "rejection inserted an evidence snapshot");
}
