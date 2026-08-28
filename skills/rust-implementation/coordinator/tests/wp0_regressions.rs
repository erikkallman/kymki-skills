use implementation_skills_coordinator::{Actor, CheckKind, Coordinator, Outcome, ToolResult};
use rusqlite::Connection;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::time::{SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");
const MAX_TOOL_RESULT_BYTES: usize = 16 * 1024;
const LARGE_SENTINEL: &str = "WP0-LARGE-PROPOSAL-SENTINEL";
const V1_FIXTURE_SQL: &str = include_str!("fixtures/v1_coordination.sql");

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new(name: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock must be after the Unix epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-wp0-{name}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository directory should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp0_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .expect("test manifest should be written");
        fs::write(
            path.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    1\n}\n",
        )
        .expect("test source should be written");
        Self { path }
    }

    fn from_v1_fixture(name: &str) -> Self {
        let repository = Self::new(name);
        let runtime = repository.path.join(".implementation-skills");
        fs::create_dir(&runtime).expect("fixture runtime directory should be created");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;

            fs::set_permissions(&runtime, fs::Permissions::from_mode(0o700))
                .expect("fixture runtime directory should be private");
        }
        let connection = Connection::open(runtime.join("coordination.sqlite3"))
            .expect("fixture database should be created");
        connection
            .execute_batch(V1_FIXTURE_SQL)
            .expect("version-one fixture SQL should be valid");
        repository
    }

    fn coordinator(&self) -> Coordinator {
        Coordinator::open(&self.path).expect("test coordinator should open")
    }

    fn database_path(&self) -> PathBuf {
        self.path
            .join(".implementation-skills/coordination.sqlite3")
    }

    fn run(&self, arguments: &[String], environment: &[(&str, &str)]) -> Output {
        let binary = std::env::var_os("WP0_COORDINATOR_BINARY")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(BINARY));
        let mut command = Command::new(binary);
        command
            .arg("--repo")
            .arg(&self.path)
            .args(arguments)
            .env_remove("CARGO_MAKEFLAGS")
            .env_remove("MAKEFLAGS")
            .env_remove("MFLAGS");
        for (key, value) in environment {
            command.env(key, value);
        }
        command
            .output()
            .expect("coordinator process should be started")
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
                "could not remove WP0 test repository {}: {error}",
                self.path.display()
            )
        });
    }
}

struct CleanupPath(PathBuf);

impl Drop for CleanupPath {
    fn drop(&mut self) {
        if !self.0.exists() {
            return;
        }
        make_tree_writable(&self.0);
        fs::remove_dir_all(&self.0).unwrap_or_else(|error| {
            panic!(
                "could not remove collision fixture {}: {error}",
                self.0.display()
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
            make_tree_writable(
                &entry
                    .expect("test directory entry should be readable")
                    .path(),
            );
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

fn authorization_id(result: &ToolResult) -> i64 {
    result
        .ids
        .get("attempt_id")
        .or_else(|| result.ids.get("assignment_id"))
        .and_then(Value::as_i64)
        .unwrap_or_else(|| panic!("check assignment should return an authorization: {result:?}"))
}

fn text_data(result: &ToolResult, key: &str) -> String {
    result
        .data
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or_else(|| panic!("result should contain text data {key:?}: {result:?}"))
        .to_owned()
}

fn create_run(coordinator: &mut Coordinator) -> i64 {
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
        .verify_run_baseline(Actor::Coordinator, run_id, "wp0-regression")
        .expect("test baseline should run");
    assert_eq!(baseline.outcome, "pass", "{baseline:?}");
    run_id
}

fn add_slice(coordinator: &mut Coordinator, run_id: i64, focused_test: &str) -> i64 {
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
    integer_id(&slice, "slice_id")
}

fn worker_assignment(coordinator: &mut Coordinator, slice_id: i64) -> (PathBuf, String) {
    let result = coordinator
        .create_worker_copy(Actor::Coordinator, slice_id, "wp0-regression")
        .expect("Worker Copy should be created");
    (
        PathBuf::from(text_data(&result, "worker_copy")),
        text_data(&result, "worker_token"),
    )
}

fn record_red(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    focused_test: &str,
    output: &str,
) {
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "failing",
            focused_test,
            output,
            Outcome::Fail,
        )
        .expect("historical red should be recorded");
}

fn record_green_pair(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    focused_test: &str,
    output: &str,
) {
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "passing",
            focused_test,
            output,
            Outcome::Pass,
        )
        .expect("passing evidence should be recorded");
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "package",
            "cargo test --all-targets --offline",
            output,
            Outcome::Pass,
        )
        .expect("package evidence should be recorded");
}

fn submit_proposal(coordinator: &mut Coordinator, slice_id: i64, token: &str) -> (i64, String) {
    let proposal = coordinator
        .submit_proposal(Actor::Worker, slice_id, token, "Change measured value")
        .expect("proposal should be submitted");
    (
        integer_id(&proposal, "proposal_id"),
        proposal.ids["proposal_hash"]
            .as_str()
            .expect("proposal hash should be text")
            .to_owned(),
    )
}

fn assignment_repository(result: &ToolResult) -> PathBuf {
    let candidates = [
        result.data.pointer("/workspace/repository"),
        result.data.pointer("/checker_workspace/repository"),
        result.data.get("repository"),
    ];
    candidates
        .into_iter()
        .flatten()
        .find_map(Value::as_str)
        .map(PathBuf::from)
        .unwrap_or_else(|| panic!("assignment should return its private repository: {result:?}"))
}

fn parse_success(output: &Output) -> Value {
    assert!(
        output.status.success(),
        "expected success, stderr was {}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).expect("successful stdout should be JSON")
}

#[test]
fn sanitized_v1_fixture_opens_with_expected_ids_states_and_foreign_keys() {
    let repository = TestRepository::from_v1_fixture("v1-fixture");
    let connection = Connection::open(repository.database_path())
        .expect("version-one fixture database should open");

    let expected_counts = [
        ("metadata", 1_i64),
        ("runs", 1_i64),
        ("slices", 1),
        ("slice_dependencies", 0),
        ("worker_manifest", 1),
        ("evidence", 3),
        ("proposals", 1),
        ("proposal_files", 1),
        ("proposal_evidence", 3),
        ("check_assignments", 2),
        ("check_results", 1),
        ("review_decisions", 0),
        ("review_events", 0),
        ("workflow_history", 1),
        ("recoveries", 0),
        ("recovery_files", 0),
        ("operation_claims", 0),
        ("apply_evidence", 0),
        ("final_evidence", 0),
        ("baseline_evidence", 0),
    ];
    for (table, expected) in expected_counts {
        let actual: i64 = connection
            .query_row(&format!("SELECT COUNT(*) FROM {table}"), [], |row| {
                row.get(0)
            })
            .expect("fixture row count should be queryable");
        assert_eq!(actual, expected, "unexpected fixture count for {table}");
    }
    let schema_version: String = connection
        .query_row(
            "SELECT value FROM metadata WHERE key = 'schema_version'",
            [],
            |row| row.get(0),
        )
        .expect("fixture schema version should be readable");
    assert_eq!(schema_version, "1");
    let run: (i64, String) = connection
        .query_row("SELECT id, state FROM runs", [], |row| {
            Ok((row.get(0)?, row.get(1)?))
        })
        .expect("fixture Run should be readable");
    assert_eq!(run, (101, "active".to_owned()));
    let slice: (i64, String, Option<i64>) = connection
        .query_row(
            "SELECT id, state, current_proposal_id FROM slices",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .expect("fixture Work Slice should be readable");
    assert_eq!(slice, (201, "checking".to_owned(), Some(301)));
    let proposal: (i64, String, i64, String) = connection
        .query_row(
            "SELECT id, content_hash, generation, state FROM proposals",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .expect("fixture proposal should be readable");
    assert_eq!(
        proposal,
        (301, "v1-proposal-hash".to_owned(), 1, "checking".to_owned())
    );
    let manifest_hashes: (String, String) = connection
        .query_row(
            "SELECT content_hash, worker_content_hash FROM worker_manifest",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .expect("fixture manifest hashes should be readable");
    assert_eq!(
        manifest_hashes,
        (
            "v1-base-file-hash".to_owned(),
            "v1-base-file-hash".to_owned()
        )
    );
    let proposal_file_hashes: (String, String) = connection
        .query_row(
            "SELECT base_hash, new_hash FROM proposal_files",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .expect("fixture proposal file hashes should be readable");
    assert_eq!(
        proposal_file_hashes,
        (
            "v1-base-file-hash".to_owned(),
            "v1-new-file-hash".to_owned()
        )
    );
    let evidence: Vec<(i64, String, String)> = {
        let mut statement = connection
            .prepare("SELECT id, kind, outcome FROM evidence ORDER BY id")
            .expect("fixture evidence should be queryable");
        statement
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))
            .expect("fixture evidence should be readable")
            .collect::<Result<_, _>>()
            .expect("fixture evidence should be valid")
    };
    assert_eq!(
        evidence,
        [
            (401, "failing".to_owned(), "fail".to_owned()),
            (402, "passing".to_owned(), "pass".to_owned()),
            (403, "package".to_owned(), "pass".to_owned()),
        ]
    );
    let proposal_evidence: Vec<(i64, i64)> = {
        let mut statement = connection
            .prepare(
                "SELECT proposal_id, evidence_id
                 FROM proposal_evidence ORDER BY evidence_id",
            )
            .expect("fixture proposal evidence should be queryable");
        statement
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
            .expect("fixture proposal evidence should be readable")
            .collect::<Result<_, _>>()
            .expect("fixture proposal evidence should be valid")
    };
    assert_eq!(proposal_evidence, [(301, 401), (301, 402), (301, 403)]);
    let assignments: Vec<(i64, String)> = {
        let mut statement = connection
            .prepare("SELECT id, state FROM check_assignments ORDER BY id")
            .expect("fixture assignments should be queryable");
        statement
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
            .expect("fixture assignments should be readable")
            .collect::<Result<_, _>>()
            .expect("fixture assignments should be valid")
    };
    assert_eq!(
        assignments,
        [(501, "submitted".to_owned()), (502, "assigned".to_owned())]
    );
    let result: (i64, i64, String) = connection
        .query_row(
            "SELECT id, assignment_id, proposal_hash FROM check_results",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .expect("fixture result should be readable");
    assert_eq!(result, (601, 501, "v1-proposal-hash".to_owned()));
    let history: (i64, String, String) = connection
        .query_row(
            "SELECT id, subject, to_state FROM workflow_history",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .expect("fixture workflow history should be readable");
    assert_eq!(history, (701, "proposal".to_owned(), "checking".to_owned()));
    let violations = connection
        .prepare("PRAGMA foreign_key_check")
        .expect("foreign-key check should prepare")
        .query_map([], |_| Ok(()))
        .expect("foreign-key check should run")
        .count();
    assert_eq!(violations, 0, "fixture foreign keys should be valid");
    drop(connection);

    let output = repository.run(
        &[
            "run-show".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--run".to_owned(),
            "101".to_owned(),
        ],
        &[],
    );
    let shown = parse_success(&output);
    assert_eq!(shown["schema_version"], "2");
    assert_eq!(shown["ids"]["run_id"], 101);
    assert_eq!(shown["state"], "active");
}

#[test]
fn migrated_outstanding_assignment_is_discoverable_and_recordable() {
    let repository = TestRepository::from_v1_fixture("v1-outstanding-check");
    // This regression exercises successful on-demand preparation. Unlike the
    // intentionally opaque migration fixture defaults, give this copy a
    // complete, byte-accurate v1 manifest so reconstruction can be proven.
    let connection = Connection::open(repository.database_path())
        .expect("version-one fixture should be writable before migration");
    connection
        .execute(
            "UPDATE worker_manifest
             SET content_hash = ?1, worker_content_hash = ?1
             WHERE slice_id = 201 AND path = 'src/lib.rs'",
            ["ec211dca0a40c22a79b47f9c08d683d74ab03cef5f753a8eb3ad1f57f5647c96"],
        )
        .unwrap();
    connection
        .execute(
            "INSERT INTO worker_manifest(
                slice_id, path, kind, mode, content_hash, worker_content_hash
             ) VALUES (201, 'Cargo.toml', 'file', 420, ?1, ?1)",
            ["394804e3e61f3248ca03e7a33aa25d4ed0673eb8924089981c7e9ae91f0685f8"],
        )
        .unwrap();
    connection
        .execute(
            "UPDATE proposal_files SET base_hash = ?1, new_hash = ?2
             WHERE proposal_id = 301 AND path = 'src/lib.rs'",
            (
                "ec211dca0a40c22a79b47f9c08d683d74ab03cef5f753a8eb3ad1f57f5647c96",
                "e33507053f08628703aaa5ba8a594e1373612cd9dc0e5b3260107313e938cd07",
            ),
        )
        .unwrap();
    drop(connection);
    let mut coordinator = repository.coordinator();

    let status = coordinator
        .proposal_status(Actor::Coordinator, 301)
        .expect("migrated proposal status should be available");
    assert_eq!(status.outcome, "pass", "{status:?}");
    assert_eq!(status.state, "checking", "{status:?}");
    assert_eq!(
        status.data["workspace_preparation_required"][0]["kind"], "rust",
        "{status:?}"
    );
    assert!(
        status
            .allowed_next_actions
            .iter()
            .any(|action| action == "check-assign"),
        "status did not advertise on-demand workspace preparation: {status:?}"
    );

    let prepared = coordinator
        .assign_check(Actor::Coordinator, 301, CheckKind::Rust)
        .expect("migrated assignment should attempt snapshot reconstruction");
    assert_eq!(prepared.outcome, "review", "{prepared:?}");
    assert_eq!(prepared.ids["proposal_id"], 301);
    assert!(prepared.ids["review_event_id"].is_i64());
    let attempt_state: String = Connection::open(repository.database_path())
        .unwrap()
        .query_row(
            "SELECT state FROM check_attempts WHERE id = 502",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(attempt_state, "assigned");
}

#[test]
fn large_proposal_and_evidence_never_enter_tool_result_json() {
    let repository = TestRepository::new("large-output");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    let sentinel = LARGE_SENTINEL.repeat(1_200);
    let source = format!(
        "pub const SENTINEL: &str = {sentinel:?};\npub fn measured_value() -> i32 {{ 2 }}\n"
    );
    fs::write(copy.join("src/lib.rs"), source).expect("large source should be written");
    record_red(&mut coordinator, slice_id, &token, focused_test, &sentinel);
    record_green_pair(&mut coordinator, slice_id, &token, focused_test, &sentinel);
    let (proposal_id, _) = submit_proposal(&mut coordinator, slice_id, &token);
    let assignment = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Task)
        .expect("Task Check should be assigned");
    let shown = coordinator
        .show_proposal(Actor::Checker, authorization_id(&assignment))
        .expect("assigned checker should receive a descriptor");
    let status = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .expect("Coordinator should receive bounded proposal status");
    let run = coordinator
        .show_run(Actor::Coordinator, run_id)
        .expect("Coordinator should receive bounded Run status");

    for (command, result) in [
        ("proposal-show", shown),
        ("proposal-status", status),
        ("run-show", run),
    ] {
        let serialized = serde_json::to_vec(&result).expect("Tool Result should serialize");
        assert!(
            serialized.len() < MAX_TOOL_RESULT_BYTES,
            "{command} emitted {} bytes plus its newline; maximum is {MAX_TOOL_RESULT_BYTES}",
            serialized.len()
        );
        assert!(
            !serialized
                .windows(LARGE_SENTINEL.len())
                .any(|window| window == LARGE_SENTINEL.as_bytes()),
            "{command} exposed sentinel proposal or evidence bytes"
        );
    }
}

#[test]
fn checkers_cannot_share_repository_or_ordinary_scratch_paths() {
    let repository = TestRepository::new("checker-isolation");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker change should be written");
    record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected red",
    );
    record_green_pair(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected green",
    );
    let (proposal_id, _) = submit_proposal(&mut coordinator, slice_id, &token);
    let task = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Task)
        .expect("Task Check should be assigned");
    let rust = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Rust)
        .expect("Rust Check should be assigned");
    let task_repository = assignment_repository(&task);
    let rust_repository = assignment_repository(&rust);

    fs::write(task_repository.join("checker-scratch.txt"), b"task")
        .expect("Task checker should write its scratch file");
    fs::write(rust_repository.join("checker-scratch.txt"), b"rust")
        .expect("Rust checker should write its scratch file");

    assert_ne!(
        task_repository, rust_repository,
        "independent checkers received the same writable repository"
    );
    assert_eq!(
        fs::read(task_repository.join("checker-scratch.txt")).unwrap(),
        b"task"
    );
    assert_eq!(
        fs::read(rust_repository.join("checker-scratch.txt")).unwrap(),
        b"rust"
    );
}

#[test]
fn replacement_revokes_the_stale_checker_authorization() {
    let repository = TestRepository::new("stale-checker");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker change should be written");
    record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected red",
    );
    record_green_pair(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected green",
    );
    let (proposal_id, proposal_hash) = submit_proposal(&mut coordinator, slice_id, &token);
    let assignment = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Task)
        .expect("Task Check should be assigned");
    let stale_attempt = authorization_id(&assignment);
    drop(coordinator);

    let mut coordinator = repository.coordinator();
    let replacement = coordinator
        .reassign_check(
            Actor::Coordinator,
            stale_attempt,
            "replace the stale WP0 checker",
        )
        .expect("the Coordinator should replace an outstanding attempt");
    let replacement_attempt = authorization_id(&replacement);
    let stale_record = coordinator.record_check(
        Actor::Checker,
        stale_attempt,
        &proposal_hash,
        Outcome::Pass,
        "stale result",
    );
    assert!(
        stale_record.is_err(),
        "revoked attempt was still allowed to record"
    );

    let replacement_record = coordinator.record_check(
        Actor::Checker,
        replacement_attempt,
        &proposal_hash,
        Outcome::Pass,
        "replacement result",
    );
    assert!(
        replacement_record.is_ok(),
        "current replacement attempt could not record: {replacement_record:?}"
    );
}

#[test]
fn mutation_after_green_and_package_requires_fresh_evidence() {
    let repository = TestRepository::new("post-evidence-mutation");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("first Worker change should be written");
    record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected red",
    );
    record_green_pair(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "green for value two",
    );
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    3\n}\n",
    )
    .expect("post-evidence mutation should be written");

    let submission = coordinator.submit_proposal(
        Actor::Worker,
        slice_id,
        &token,
        "Change measured value after evidence",
    );
    assert!(
        submission.is_err(),
        "proposal submission accepted bytes that its green evidence never described"
    );
}

#[test]
fn pre_recorded_unused_green_pairs_cannot_authorize_a_repair_generation() {
    let repository = TestRepository::new("prestocked-evidence");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("first Worker change should be written");
    record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "expected red",
    );
    record_green_pair(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "older unused pair",
    );
    record_green_pair(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
        "pair consumed by generation one",
    );
    let (proposal_id, proposal_hash) = submit_proposal(&mut coordinator, slice_id, &token);

    for (kind, outcome) in [
        (CheckKind::Task, Outcome::Fail),
        (CheckKind::Rust, Outcome::Pass),
    ] {
        let assignment = coordinator
            .assign_check(Actor::Coordinator, proposal_id, kind)
            .expect("required Check should be assigned");
        coordinator
            .record_check(
                Actor::Checker,
                authorization_id(&assignment),
                &proposal_hash,
                outcome,
                "generation-one independent result",
            )
            .expect("required Check should be recorded");
    }
    let failed = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .expect("proposal status should be derived");
    assert_eq!(failed.outcome, "fail", "{failed:?}");
    let repair =
        coordinator.submit_proposal(Actor::Worker, slice_id, &token, "Repair measured value");
    assert!(
        repair.is_err(),
        "an evidence pair recorded before generation one authorized generation two"
    );
}

#[test]
fn recovery_preserves_a_forced_unowned_directory_collision() {
    let repository = TestRepository::from_v1_fixture("directory-collision");
    let connection = Connection::open(repository.database_path())
        .expect("version-one fixture database should be writable");
    connection
        .execute(
            "INSERT INTO slices(
                id, run_id, behavior, test_boundary, focused_test,
                compiler_check, scientific, state, repair_attempts
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, 0, 'approved', 0)",
            (
                202_i64,
                101_i64,
                "Create a Worker Copy for collision testing",
                "The owned-directory allocator",
                "cargo test --lib --offline",
                "cargo check --all-targets --offline",
            ),
        )
        .expect("approved collision fixture slice should be inserted");
    drop(connection);
    let slice_id = 202_i64;

    let crashed = repository.run(
        &[
            "worker-copy".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--slice".to_owned(),
            slice_id.to_string(),
            "--owner".to_owned(),
            "wp0-collision".to_owned(),
        ],
        &[(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_WORKER_COPY_CLAIM",
            "1",
        )],
    );
    assert!(
        !crashed.status.success(),
        "failpoint should stop worker-copy"
    );

    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable after crash");
    let (relative_collision_path, instance_uuid): (String, String) = connection
        .query_row(
            "SELECT c.temporary_path,
                    (SELECT value FROM metadata
                     WHERE key = 'database_instance_uuid')
             FROM operation_claims c WHERE c.kind = 'worker-copy'",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .unwrap_or_else(|error| {
            panic!(
                "crashed worker-copy should retain its claimed path: {error}; stdout: {}; stderr: {}",
                String::from_utf8_lossy(&crashed.stdout),
                String::from_utf8_lossy(&crashed.stderr)
            )
        });
    drop(connection);
    let instance_parent = std::env::temp_dir()
        .canonicalize()
        .expect("temporary root should be canonical")
        .join(format!("implementation-skills-runtime-{instance_uuid}"));
    fs::create_dir(&instance_parent).expect("private instance parent should be created");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&instance_parent, fs::Permissions::from_mode(0o700))
            .expect("private instance parent should be mode 0700");
    }
    let collision_path = instance_parent.join(relative_collision_path);
    fs::create_dir(&collision_path).expect("unowned colliding directory should be created");
    let _cleanup = CleanupPath(instance_parent);
    fs::write(collision_path.join("unowned-sentinel"), b"do not delete")
        .expect("unowned collision sentinel should be written");

    let recovery = repository.run(
        &[
            "recover".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--owner".to_owned(),
            "wp0-collision-recovery".to_owned(),
        ],
        &[],
    );
    let recovered = parse_success(&recovery);

    assert_eq!(recovered["outcome"], "review", "{recovered:?}");
    assert_eq!(
        fs::read(collision_path.join("unowned-sentinel"))
            .expect("recovery must preserve an unowned collision"),
        b"do not delete"
    );

    let repeated = repository.run(
        &[
            "recover".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--owner".to_owned(),
            "wp0-collision-recovery-repeat".to_owned(),
        ],
        &[],
    );
    let repeated = parse_success(&repeated);
    assert_eq!(repeated["outcome"], "review", "{repeated:?}");
    let connection = Connection::open(repository.database_path()).unwrap();
    let open_ambiguity_events: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE kind = 'owned-path-ambiguous' AND state = 'open'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(
        open_ambiguity_events, 1,
        "repeated recovery must reuse the same open ambiguity event"
    );
}

#[test]
fn slice_add_rejects_two_positional_cargo_test_filters() {
    let repository = TestRepository::new("two-filter-command");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let result = coordinator.add_slice(
        Actor::Coordinator,
        run_id,
        "Exercise one focused behavior",
        "Two named tests are not one Cargo filter",
        "cargo test --lib a:: b:: --offline",
        "cargo check --all-targets --offline",
        false,
        false,
        &[],
    );

    let error = result.expect_err("slice-add should reject two positional test filters");
    let message = error.to_string();
    assert!(
        message.contains("a::"),
        "error should name the first filter"
    );
    assert!(
        message.contains("b::"),
        "error should name the second filter"
    );
}
