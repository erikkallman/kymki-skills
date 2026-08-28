use rusqlite::Connection;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::time::{SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new(name: &str, source: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock must be after the Unix epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-cli-{name}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository directory should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"cli_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .expect("test manifest should be written");
        fs::write(path.join("src/lib.rs"), source).expect("test source should be written");
        Self { path }
    }

    fn clean(name: &str) -> Self {
        Self::new(name, "pub fn measured_value() -> i32 {\n    1\n}\n")
    }

    fn run(&self, arguments: &[&str]) -> Output {
        let mut command = Command::new(BINARY);
        command
            .arg("--repo")
            .arg(&self.path)
            .args(arguments)
            // A Cargo process running this test owns its jobserver. The
            // coordinator starts separate Cargo processes for fixture
            // repositories, so they must not inherit that private jobserver.
            .env_remove("CARGO_MAKEFLAGS")
            .env_remove("MAKEFLAGS")
            .env_remove("MFLAGS");
        command
            .output()
            .expect("coordinator process should be started")
    }
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if self.path.exists() {
            make_tree_writable(&self.path);
            fs::remove_dir_all(&self.path).unwrap_or_else(|error| {
                panic!(
                    "could not remove CLI test repository {}: {error}",
                    self.path.display()
                )
            });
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
            make_tree_writable(
                &entry
                    .expect("test directory entry should be readable")
                    .path(),
            );
        }
    }
}

fn stdout_json(output: &Output) -> Value {
    assert!(
        output.status.success(),
        "expected success, stderr was {}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(
        output.stderr.is_empty(),
        "successful workflow result wrote stderr: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = String::from_utf8(output.stdout.clone()).expect("stdout should be UTF-8");
    assert_eq!(stdout.lines().count(), 1, "expected one JSON stdout line");
    serde_json::from_str(&stdout).expect("stdout should contain one JSON value")
}

fn assert_cli_error(output: Output) {
    assert_eq!(output.status.code(), Some(2));
    assert!(
        output.stdout.is_empty(),
        "invalid invocation wrote stdout: {}",
        String::from_utf8_lossy(&output.stdout)
    );
    let stderr = String::from_utf8(output.stderr).expect("stderr should be UTF-8");
    assert_eq!(stderr.lines().count(), 1, "expected one JSON stderr line");
    let error: Value = serde_json::from_str(&stderr).expect("stderr should contain JSON");
    assert_eq!(error["schema_version"], "2");
    assert!(error["error"]["kind"].is_string());
    assert!(error["error"]["message"].is_string());
}

fn create_run(repository: &TestRepository) -> i64 {
    let result = stdout_json(&repository.run(&[
        "run-create",
        "--actor",
        "coordinator",
        "--task",
        "Change measured behavior",
        "--acceptance",
        "The observable value changes",
        "--plan",
        "One approved vertical Work Slice",
    ]));
    assert_eq!(result["outcome"], "pass");
    assert_eq!(result["state"], "baseline");
    result["ids"]["run_id"]
        .as_i64()
        .expect("run-create should return a Run ID")
}

#[test]
fn unknown_command_does_not_create_runtime_state() {
    let repository = TestRepository::clean("unknown-command");
    let output = repository.run(&["unknown-command", "--actor", "coordinator"]);

    assert_cli_error(output);
    assert!(!repository.path.join(".implementation-skills").exists());
}

#[test]
fn invalid_arguments_have_one_versioned_json_error() {
    let cases: &[&[&str]] = &[
        &["init", "--actor", "coordinator", "--unknown", "value"],
        &["init", "--actor", "coordinator", "--actor", "coordinator"],
        &["init", "--actor", "coordinator", "--owner", "unused"],
        &["init", "--actor", "coordinator", "--human", "--human"],
        &["init"],
        &["init", "--actor", "worker"],
    ];

    for (index, arguments) in cases.iter().enumerate() {
        let repository = TestRepository::clean(&format!("invalid-{index}"));
        assert_cli_error(repository.run(arguments));
    }
}

#[test]
fn run_create_requires_a_nonempty_work_plan() {
    let repository = TestRepository::clean("missing-plan");
    let output = repository.run(&[
        "run-create",
        "--actor",
        "coordinator",
        "--task",
        "Change measured behavior",
        "--acceptance",
        "The observable value changes",
    ]);

    assert_cli_error(output);
}

#[test]
fn run_amend_plan_is_a_bounded_versioned_cli_command() {
    let repository = TestRepository::clean("amend-plan");
    let run_id = create_run(&repository);
    let run_text = run_id.to_string();
    let baseline = stdout_json(&repository.run(&[
        "run-baseline",
        "--actor",
        "coordinator",
        "--run",
        &run_text,
    ]));
    assert_eq!(baseline["outcome"], "pass");
    let amended = stdout_json(&repository.run(&[
        "run-amend-plan",
        "--actor",
        "coordinator",
        "--run",
        &run_text,
        "--plan",
        "A revised pre-slice plan",
    ]));
    assert_eq!(amended["schema_version"], "2");
    assert_eq!(amended["outcome"], "pass");
    assert_eq!(amended["state"], "active");
    assert_eq!(amended["ids"]["plan_revision"], 2);
    assert!(amended["allowed_next_actions"]
        .as_array()
        .unwrap()
        .iter()
        .any(|action| action == "run-amend-plan"));

    let connection = Connection::open(
        repository
            .path
            .join(".implementation-skills/coordination.sqlite3"),
    )
    .unwrap();
    let (state, plan, revisions, baseline_rows): (String, String, i64, i64) = connection
        .query_row(
            "SELECT r.state, r.plan,
                    (SELECT COUNT(*) FROM run_plan_revisions WHERE run_id = r.id),
                    (SELECT COUNT(*) FROM baseline_evidence WHERE run_id = r.id)
             FROM runs r WHERE r.id = ?1",
            [run_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .unwrap();
    assert_eq!(state, "active");
    assert_eq!(plan, "A revised pre-slice plan");
    assert_eq!(revisions, 2);
    assert!(baseline_rows >= 2);
}

#[test]
fn baseline_pass_activates_run_and_approval_is_workflow_review() {
    let repository = TestRepository::clean("baseline-pass");
    let run_id = create_run(&repository);
    let run_text = run_id.to_string();

    let baseline = stdout_json(&repository.run(&[
        "run-baseline",
        "--actor",
        "coordinator",
        "--run",
        &run_text,
    ]));
    assert_eq!(baseline["outcome"], "pass");
    assert_eq!(baseline["state"], "active");

    let slice = stdout_json(&repository.run(&[
        "slice-add",
        "--actor",
        "coordinator",
        "--run",
        &run_text,
        "--behavior",
        "Return a changed measured value",
        "--test-boundary",
        "The public measured_value function",
        "--focused-test",
        "cargo test --lib",
        "--compiler-check",
        "cargo check --all-targets",
        "--approval-required",
    ]));
    assert_eq!(slice["outcome"], "review");
    assert_eq!(slice["state"], "planned");
}

#[test]
fn baseline_failure_is_workflow_data_not_a_process_error() {
    let repository = TestRepository::new("baseline-fail", "pub fn broken( -> i32 {\n    1\n}\n");
    let run_id = create_run(&repository);
    let run_text = run_id.to_string();

    let result = stdout_json(&repository.run(&[
        "run-baseline",
        "--actor",
        "coordinator",
        "--run",
        &run_text,
    ]));
    assert_eq!(result["outcome"], "fail");
    assert_eq!(result["state"], "baseline-fail");
    assert!(result["data"]["baseline_checks"].is_array());
}
