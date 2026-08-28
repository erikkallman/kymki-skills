use implementation_skills_coordinator::{Actor, CheckKind, Coordinator, Outcome, ToolResult};
use serde_json::Value;
use std::fs;
use std::path::PathBuf;
use std::process::{Command, ExitStatus};
use std::sync::{Arc, Barrier};
use std::thread;
use std::time::{SystemTime, UNIX_EPOCH};

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new(name: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-test-{name}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).unwrap();
        fs::create_dir(path.join("src")).unwrap();
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .unwrap();
        fs::write(
            path.join("src/lib.rs"),
            "pub fn measured_value() -> i32 {\n    1\n}\n",
        )
        .unwrap();
        Self { path }
    }

    fn coordinator(&self) -> Coordinator {
        Coordinator::open(&self.path).unwrap()
    }
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if !self.path.exists() {
            return;
        }
        #[cfg(unix)]
        make_tree_writable(&self.path);
        fs::remove_dir_all(&self.path).unwrap_or_else(|error| {
            panic!(
                "could not remove test repository {}: {error}",
                self.path.display()
            )
        });
    }
}

#[cfg(unix)]
fn make_tree_writable(path: &std::path::Path) {
    use std::os::unix::fs::PermissionsExt;

    let metadata = fs::symlink_metadata(path).unwrap();
    if metadata.file_type().is_symlink() {
        return;
    }
    if metadata.is_dir() {
        fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
        for entry in fs::read_dir(path).unwrap() {
            make_tree_writable(&entry.unwrap().path());
        }
    } else {
        fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
    }
}

fn integer_id(result: &ToolResult, key: &str) -> i64 {
    result.ids.get(key).and_then(Value::as_i64).unwrap()
}

fn text_data(result: &ToolResult, key: &str) -> String {
    result
        .data
        .get(key)
        .and_then(Value::as_str)
        .unwrap()
        .to_owned()
}

fn create_run(coordinator: &mut Coordinator) -> i64 {
    let run_id = integer_id(
        &coordinator
            .create_run(
                Actor::Coordinator,
                "Change measured behavior",
                "The observable value changes",
                "One vertical slice",
            )
            .unwrap(),
        "run_id",
    );
    let baseline = coordinator
        .verify_run_baseline(Actor::Coordinator, run_id, "baseline-test")
        .unwrap();
    assert_eq!(baseline.outcome, "pass", "{baseline:?}");
    assert_eq!(baseline.state, "active");
    run_id
}

fn add_approved_slice(coordinator: &mut Coordinator, run_id: i64, focused_test: &str) -> i64 {
    let slice_id = integer_id(
        &coordinator
            .add_slice(
                Actor::Coordinator,
                run_id,
                "Return a changed measured value",
                "The public measured_value function",
                focused_test,
                "cargo check --all-targets --offline",
                false,
                true,
                &[],
            )
            .unwrap(),
        "slice_id",
    );
    coordinator
        .approve_slice(Actor::Coordinator, slice_id)
        .unwrap();
    slice_id
}

fn worker_assignment(coordinator: &mut Coordinator, slice_id: i64) -> (PathBuf, String) {
    let result = coordinator
        .create_worker_copy(Actor::Coordinator, slice_id, "test-coordinator")
        .unwrap();
    (
        PathBuf::from(text_data(&result, "worker_copy")),
        text_data(&result, "worker_token"),
    )
}

fn record_valid_evidence(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    focused_test: &str,
) {
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "failing",
            focused_test,
            "test ran and failed on the expected assertion",
            Outcome::Fail,
        )
        .unwrap();
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "passing",
            focused_test,
            "test ran and passed",
            Outcome::Pass,
        )
        .unwrap();
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            "package",
            "cargo test --all-targets --offline",
            "affected package passed",
            Outcome::Pass,
        )
        .unwrap();
}

fn submit_and_pass_checks(coordinator: &mut Coordinator, slice_id: i64, token: &str) -> i64 {
    let proposal = coordinator
        .submit_proposal(Actor::Worker, slice_id, token, "Change measured value")
        .unwrap();
    let proposal_id = integer_id(&proposal, "proposal_id");
    let proposal_hash = proposal
        .ids
        .get("proposal_hash")
        .and_then(Value::as_str)
        .unwrap()
        .to_owned();
    for kind in [CheckKind::Task, CheckKind::Rust] {
        let assignment = coordinator
            .assign_check(Actor::Coordinator, proposal_id, kind)
            .unwrap();
        let assignment_id = integer_id(&assignment, "assignment_id");
        coordinator
            .record_check(
                Actor::Checker,
                assignment_id,
                &proposal_hash,
                Outcome::Pass,
                "The proposal satisfies this independent check",
            )
            .unwrap();
    }
    let status = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .unwrap();
    assert_eq!(status.outcome, "pass");
    assert_eq!(status.state, "ready");
    proposal_id
}

fn run_crashing_child(
    repository: &TestRepository,
    arguments: &[String],
    failpoint: &str,
) -> ExitStatus {
    Command::new(env!("CARGO_BIN_EXE_implementation-coordinator"))
        .arg("--repo")
        .arg(&repository.path)
        .args(arguments)
        .env(failpoint, "1")
        .status()
        .unwrap()
}

fn prepare_check_review(
    coordinator: &mut Coordinator,
    run_id: i64,
    focused_test: &str,
) -> (i64, PathBuf, i64) {
    let slice_id = add_approved_slice(coordinator, run_id, focused_test);
    let (copy, token) = worker_assignment(coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    4\n}\n",
    )
    .unwrap();
    record_valid_evidence(coordinator, slice_id, &token, focused_test);
    let proposal = coordinator
        .submit_proposal(Actor::Worker, slice_id, &token, "Change measured value")
        .unwrap();
    let proposal_id = integer_id(&proposal, "proposal_id");
    let proposal_hash = proposal.ids["proposal_hash"].as_str().unwrap().to_owned();
    for (kind, outcome) in [
        (CheckKind::Task, Outcome::Review),
        (CheckKind::Rust, Outcome::Pass),
    ] {
        let assignment = coordinator
            .assign_check(Actor::Coordinator, proposal_id, kind)
            .unwrap();
        coordinator
            .record_check(
                Actor::Checker,
                integer_id(&assignment, "assignment_id"),
                &proposal_hash,
                outcome,
                "requires a user decision",
            )
            .unwrap();
    }
    let status = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .unwrap();
    (slice_id, copy, integer_id(&status, "review_event_id"))
}

#[test]
fn evidence_is_ordered_and_matches_the_focused_command() {
    let repository = TestRepository::new("evidence-order");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (_copy, token) = worker_assignment(&mut coordinator, slice_id);

    let early_pass = coordinator.record_evidence(
        Actor::Worker,
        slice_id,
        &token,
        "passing",
        focused,
        "too early",
        Outcome::Pass,
    );
    assert!(early_pass.is_err());
    let wrong_command = coordinator.record_evidence(
        Actor::Worker,
        slice_id,
        &token,
        "failing",
        "cargo test different --offline",
        "wrong command",
        Outcome::Fail,
    );
    assert!(wrong_command.is_err());

    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            &token,
            "failing",
            focused,
            "expected red",
            Outcome::Fail,
        )
        .unwrap();
    let early_package = coordinator.record_evidence(
        Actor::Worker,
        slice_id,
        &token,
        "package",
        "cargo test --all-targets --offline",
        "too early",
        Outcome::Pass,
    );
    assert!(early_package.is_err());
}

#[test]
fn obvious_local_slice_can_start_without_a_second_approval() {
    let repository = TestRepository::new("direct-slice-approval");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let result = coordinator
        .add_slice(
            Actor::Coordinator,
            run_id,
            "Make one local behavior change",
            "One public function",
            "cargo test --lib --offline",
            "cargo check --all-targets --offline",
            false,
            false,
            &[],
        )
        .unwrap();
    assert_eq!(result.outcome, "pass");
    assert_eq!(result.state, "approved");
    assert_eq!(result.allowed_next_actions[0], "worker-copy");
}

#[test]
fn work_plan_approval_only_accepts_slice_approve() {
    let repository = TestRepository::new("dedicated-plan-approval");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let planned = coordinator
        .add_slice(
            Actor::Coordinator,
            run_id,
            "Make one approved behavior change",
            "One public function",
            "cargo test --lib --offline",
            "cargo check --all-targets --offline",
            false,
            true,
            &[],
        )
        .unwrap();
    let slice_id = integer_id(&planned, "slice_id");
    let review_event_id = integer_id(&planned, "review_event_id");

    for decision in ["continue", "revise", "stop"] {
        let error = coordinator
            .resolve_review(
                Actor::Coordinator,
                review_event_id,
                decision,
                "attempt generic resolution",
                "approval-test",
            )
            .unwrap_err();
        assert!(error.to_string().contains("slice-approve"));
    }

    let approved = coordinator
        .approve_slice(Actor::Coordinator, slice_id)
        .unwrap();
    assert_eq!(approved.outcome, "pass");
    assert_eq!(approved.state, "approved");
}

#[test]
fn concurrent_worker_copy_creates_one_assignment() {
    let repository = TestRepository::new("worker-race");
    let mut setup = repository.coordinator();
    let run_id = create_run(&mut setup);
    let slice_id = add_approved_slice(&mut setup, run_id, "cargo test --lib --offline");
    drop(setup);

    let barrier = Arc::new(Barrier::new(3));
    let handles = (0..2)
        .map(|index| {
            let root = repository.path.clone();
            let barrier = Arc::clone(&barrier);
            thread::spawn(move || {
                let mut coordinator = Coordinator::open(root).unwrap();
                barrier.wait();
                coordinator.create_worker_copy(
                    Actor::Coordinator,
                    slice_id,
                    &format!("racer-{index}"),
                )
            })
        })
        .collect::<Vec<_>>();
    barrier.wait();
    let results = handles
        .into_iter()
        .map(|handle| handle.join().unwrap())
        .collect::<Vec<_>>();
    assert_eq!(results.iter().filter(|result| result.is_ok()).count(), 1);
    assert_eq!(results.iter().filter(|result| result.is_err()).count(), 1);

    let status = repository
        .coordinator()
        .show_run(Actor::Coordinator, run_id)
        .unwrap();
    assert_eq!(status.data["slices"][0]["state"], "working");
}

#[test]
fn overlapping_proposals_are_serialized_and_conflict() {
    let repository = TestRepository::new("apply-race");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let first_slice = add_approved_slice(&mut coordinator, run_id, focused);
    let second_slice = add_approved_slice(&mut coordinator, run_id, focused);

    let (first_copy, first_token) = worker_assignment(&mut coordinator, first_slice);
    let (second_copy, second_token) = worker_assignment(&mut coordinator, second_slice);
    fs::write(
        first_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .unwrap();
    fs::write(
        second_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    3\n}\n",
    )
    .unwrap();
    record_valid_evidence(&mut coordinator, first_slice, &first_token, focused);
    record_valid_evidence(&mut coordinator, second_slice, &second_token, focused);
    let first_proposal = submit_and_pass_checks(&mut coordinator, first_slice, &first_token);
    let second_proposal = submit_and_pass_checks(&mut coordinator, second_slice, &second_token);
    drop(coordinator);

    let barrier = Arc::new(Barrier::new(3));
    let handles = [first_proposal, second_proposal]
        .into_iter()
        .enumerate()
        .map(|(index, proposal_id)| {
            let root = repository.path.clone();
            let barrier = Arc::clone(&barrier);
            thread::spawn(move || {
                let mut coordinator = Coordinator::open(root).unwrap();
                barrier.wait();
                coordinator.apply_proposal(
                    Actor::Coordinator,
                    proposal_id,
                    &format!("apply-racer-{index}"),
                )
            })
        })
        .collect::<Vec<_>>();
    barrier.wait();
    let results = handles
        .into_iter()
        .map(|handle| handle.join().unwrap().unwrap())
        .collect::<Vec<_>>();
    assert_eq!(
        results
            .iter()
            .filter(|result| result.outcome == "pass")
            .count(),
        1
    );
    assert_eq!(
        results
            .iter()
            .filter(|result| result.outcome == "review")
            .count(),
        1
    );
    let contents = fs::read_to_string(repository.path.join("src/lib.rs")).unwrap();
    assert!(contents.contains('2') || contents.contains('3'));
}

#[cfg(unix)]
#[test]
fn failed_apply_restores_directory_tree_and_mode() {
    use std::os::unix::fs::PermissionsExt;

    let repository = TestRepository::new("directory-rollback");
    let data = repository.path.join("data");
    fs::create_dir(&data).unwrap();
    fs::write(data.join("value.bin"), b"original").unwrap();
    fs::set_permissions(&data, fs::Permissions::from_mode(0o500)).unwrap();

    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --test deliberately_missing --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::set_permissions(copy.join("data"), fs::Permissions::from_mode(0o700)).unwrap();
    fs::remove_dir_all(copy.join("data")).unwrap();
    fs::write(copy.join("data"), b"replacement").unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal = submit_and_pass_checks(&mut coordinator, slice_id, &token);

    let result = coordinator
        .apply_proposal(Actor::Coordinator, proposal, "rollback-test")
        .unwrap();
    assert_eq!(result.outcome, "fail", "{result:?}");
    assert_eq!(result.state, "failed");
    assert!(repository.path.join("data").is_dir());
    assert_eq!(
        fs::read(repository.path.join("data/value.bin")).unwrap(),
        b"original"
    );
    assert_eq!(
        fs::metadata(repository.path.join("data"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777,
        0o500
    );
}

#[test]
fn verification_commands_cannot_write_into_main_directory() {
    let repository = TestRepository::new("verification-copy");
    fs::write(
        repository.path.join("build.rs"),
        "fn main() { std::fs::write(\"verification-marker\", \"copy only\").unwrap(); }\n",
    )
    .unwrap();
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    9\n}\n",
    )
    .unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal = submit_and_pass_checks(&mut coordinator, slice_id, &token);
    let result = coordinator
        .apply_proposal(Actor::Coordinator, proposal, "isolation-test")
        .unwrap();
    assert_eq!(result.outcome, "pass");
    assert_eq!(result.evidence_refs.len(), 4);
    assert!(result
        .evidence_refs
        .iter()
        .all(|reference| reference.table == "apply_evidence" && reference.column == "output"));
    assert!(!repository.path.join("verification-marker").exists());
}

#[test]
fn warning_producing_proposal_never_reaches_main() {
    let repository = TestRepository::new("warning-strict-apply");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    let unused = 7;\n    51\n}\n",
    )
    .unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal_id = submit_and_pass_checks(&mut coordinator, slice_id, &token);
    let result = coordinator
        .apply_proposal(Actor::Coordinator, proposal_id, "warning-test")
        .unwrap();
    assert_eq!(result.outcome, "fail");
    assert!(!result.evidence_refs.is_empty());
    assert!(result
        .evidence_refs
        .iter()
        .all(|reference| reference.table == "apply_evidence" && reference.column == "output"));
    assert_eq!(
        fs::read_to_string(repository.path.join("src/lib.rs")).unwrap(),
        "pub fn measured_value() -> i32 {\n    1\n}\n"
    );
}

#[test]
fn review_stop_cascades_only_through_its_run() {
    let repository = TestRepository::new("stop-cascade");
    let mut coordinator = repository.coordinator();
    let stopped_run = create_run(&mut coordinator);
    let other_run = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let _other_slice = add_approved_slice(&mut coordinator, other_run, focused);
    let (_slice_id, copy, event_id) = prepare_check_review(&mut coordinator, stopped_run, focused);
    assert!(copy.exists());
    let stopped_result = coordinator
        .resolve_review(
            Actor::Coordinator,
            event_id,
            "stop",
            "stop this Run",
            "stop-test",
        )
        .unwrap();
    assert_eq!(
        stopped_result.allowed_next_actions,
        ["run-show", "run-create"]
    );
    assert!(!copy.exists());

    let stopped = coordinator
        .show_run(Actor::Coordinator, stopped_run)
        .unwrap();
    let other = coordinator.show_run(Actor::Coordinator, other_run).unwrap();
    assert_eq!(stopped.state, "stopped");
    assert_eq!(stopped.data["slices"][0]["state"], "stopped");
    assert_eq!(stopped.data["recovery"]["pending_operations"], 0);
    assert_eq!(other.state, "active");
}

#[test]
fn review_stop_claim_recovers_and_removes_worker_copy() {
    let repository = TestRepository::new("review-stop-claim-crash");
    let mut setup = repository.coordinator();
    let run_id = create_run(&mut setup);
    let focused = "cargo test --lib --offline";
    let (_slice_id, copy, event_id) = prepare_check_review(&mut setup, run_id, focused);
    assert!(copy.exists());
    drop(setup);

    let status = run_crashing_child(
        &repository,
        &[
            "review-resolve".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--review-event".to_owned(),
            event_id.to_string(),
            "--decision".to_owned(),
            "stop".to_owned(),
            "--reason".to_owned(),
            "stop this Run".to_owned(),
            "--owner".to_owned(),
            "crash-test".to_owned(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_STOP_CLAIM",
    );
    assert!(!status.success());

    let mut recovery = repository.coordinator();
    let before = recovery.show_run(Actor::Coordinator, run_id).unwrap();
    assert_eq!(before.state, "stopping");
    assert_eq!(before.data["slices"][0]["state"], "stopped");
    assert_eq!(before.data["recovery"]["pending_operations"], 1);
    assert!(copy.exists());

    let recovered = recovery
        .recover(Actor::Coordinator, "review-stop-recovery")
        .unwrap();
    assert_eq!(recovered.outcome, "pass");
    assert_eq!(recovered.data["completed_stop_run_ids"][0], run_id);
    assert!(!copy.exists());

    let stopped = recovery.show_run(Actor::Coordinator, run_id).unwrap();
    assert_eq!(stopped.state, "stopped");
    assert_eq!(stopped.data["slices"][0]["state"], "stopped");
    assert_eq!(stopped.data["recovery"]["pending_operations"], 0);
}

#[test]
fn scientific_fallback_remains_available_during_task_review() {
    let repository = TestRepository::new("scientific-fallback");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    41\n}\n",
    )
    .unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal = coordinator
        .submit_proposal(Actor::Worker, slice_id, &token, "Change measured value")
        .unwrap();
    let proposal_id = integer_id(&proposal, "proposal_id");
    let proposal_hash = proposal.ids["proposal_hash"].as_str().unwrap().to_owned();
    for (kind, outcome) in [
        (CheckKind::Task, Outcome::Review),
        (CheckKind::Rust, Outcome::Pass),
    ] {
        let assignment = coordinator
            .assign_check(Actor::Coordinator, proposal_id, kind)
            .unwrap();
        coordinator
            .record_check(
                Actor::Checker,
                integer_id(&assignment, "assignment_id"),
                &proposal_hash,
                outcome,
                "independent result",
            )
            .unwrap();
    }
    let first_status = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .unwrap();
    assert_eq!(first_status.outcome, "review");
    let first_event = integer_id(&first_status, "review_event_id");

    let scientific_assignment = coordinator
        .assign_check(Actor::Coordinator, proposal_id, CheckKind::Scientific)
        .unwrap();
    assert!(coordinator
        .resolve_review(
            Actor::Coordinator,
            first_event,
            "continue",
            "too early",
            "scientific-review-test",
        )
        .is_err());
    coordinator
        .record_check(
            Actor::Checker,
            integer_id(&scientific_assignment, "assignment_id"),
            &proposal_hash,
            Outcome::Review,
            "scientific convention needs a decision",
        )
        .unwrap();
    let expanded_status = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .unwrap();
    let expanded_event = integer_id(&expanded_status, "review_event_id");
    assert_ne!(first_event, expanded_event);
    assert!(coordinator
        .resolve_review(
            Actor::Coordinator,
            first_event,
            "continue",
            "stale event",
            "scientific-review-test",
        )
        .is_err());
    coordinator
        .resolve_review(
            Actor::Coordinator,
            expanded_event,
            "continue",
            "accept the stated convention",
            "scientific-review-test",
        )
        .unwrap();
    let ready = coordinator
        .proposal_status(Actor::Coordinator, proposal_id)
        .unwrap();
    assert_eq!(ready.outcome, "pass");
    assert_eq!(ready.state, "ready");
}

#[cfg(unix)]
#[test]
fn crash_after_first_main_write_restores_the_exact_targets() {
    use std::os::unix::fs::PermissionsExt;

    let repository = TestRepository::new("main-write-crash");
    fs::write(repository.path.join("notes.txt"), b"original notes").unwrap();
    fs::set_permissions(
        repository.path.join("notes.txt"),
        fs::Permissions::from_mode(0o640),
    )
    .unwrap();
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    22\n}\n",
    )
    .unwrap();
    fs::write(copy.join("notes.txt"), b"changed notes").unwrap();
    fs::set_permissions(copy.join("notes.txt"), fs::Permissions::from_mode(0o600)).unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal_id = submit_and_pass_checks(&mut coordinator, slice_id, &token);
    drop(coordinator);

    let status = run_crashing_child(
        &repository,
        &[
            "apply".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--proposal".to_owned(),
            proposal_id.to_string(),
            "--owner".to_owned(),
            "crashing-apply".to_owned(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_MAIN_WRITE",
    );
    assert!(!status.success());
    assert!(
        fs::read(repository.path.join("notes.txt")).unwrap() != b"original notes"
            || fs::read_to_string(repository.path.join("src/lib.rs"))
                .unwrap()
                .contains("22"),
        "the failpoint must observe a partial Main update"
    );

    let mut recovery = repository.coordinator();
    let result = recovery
        .recover(Actor::Coordinator, "main-write-recovery")
        .unwrap();
    assert_eq!(result.outcome, "review");
    assert_eq!(
        fs::read(repository.path.join("notes.txt")).unwrap(),
        b"original notes"
    );
    assert_eq!(
        fs::metadata(repository.path.join("notes.txt"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777,
        0o640
    );
    assert_eq!(
        fs::read_to_string(repository.path.join("src/lib.rs")).unwrap(),
        "pub fn measured_value() -> i32 {\n    1\n}\n"
    );
    assert!(fs::read_dir(&repository.path).unwrap().all(|entry| !entry
        .unwrap()
        .file_name()
        .to_string_lossy()
        .starts_with(".implementation-skills-update-")));
    let second = recovery
        .recover(Actor::Coordinator, "idempotent-recovery")
        .unwrap();
    assert_eq!(second.outcome, "pass");
}

#[test]
fn crash_after_apply_claim_returns_the_proposal_to_review() {
    let repository = TestRepository::new("apply-claim-crash");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused = "cargo test --lib --offline";
    let slice_id = add_approved_slice(&mut coordinator, run_id, focused);
    let (copy, token) = worker_assignment(&mut coordinator, slice_id);
    fs::write(
        copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    31\n}\n",
    )
    .unwrap();
    record_valid_evidence(&mut coordinator, slice_id, &token, focused);
    let proposal_id = submit_and_pass_checks(&mut coordinator, slice_id, &token);
    drop(coordinator);

    let status = run_crashing_child(
        &repository,
        &[
            "apply".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--proposal".to_owned(),
            proposal_id.to_string(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_APPLY_CLAIM",
    );
    assert!(!status.success());
    let mut recovery = repository.coordinator();
    let result = recovery
        .recover(Actor::Coordinator, "apply-claim-recovery")
        .unwrap();
    assert_eq!(result.outcome, "review");
    assert_eq!(
        result.data["recovered_proposal_ids"][0],
        Value::from(proposal_id)
    );
    let run = recovery.show_run(Actor::Coordinator, run_id).unwrap();
    assert_eq!(run.data["slices"][0]["state"], "review");
    assert_eq!(
        fs::read_to_string(repository.path.join("src/lib.rs")).unwrap(),
        "pub fn measured_value() -> i32 {\n    1\n}\n"
    );
}

#[test]
fn snapshot_baseline_final_and_stop_claims_recover() {
    let snapshot_repository = TestRepository::new("snapshot-claim-crash");
    let mut snapshot_setup = snapshot_repository.coordinator();
    let snapshot_run = create_run(&mut snapshot_setup);
    let snapshot_slice = add_approved_slice(
        &mut snapshot_setup,
        snapshot_run,
        "cargo test --lib --offline",
    );
    drop(snapshot_setup);
    let status = run_crashing_child(
        &snapshot_repository,
        &[
            "worker-copy".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--slice".to_owned(),
            snapshot_slice.to_string(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_WORKER_COPY_CLAIM",
    );
    assert!(!status.success());
    let mut snapshot_recovery = snapshot_repository.coordinator();
    let recovered = snapshot_recovery
        .recover(Actor::Coordinator, "snapshot-recovery")
        .unwrap();
    assert_eq!(recovered.outcome, "review");
    assert_eq!(
        snapshot_recovery
            .show_run(Actor::Coordinator, snapshot_run)
            .unwrap()
            .data["slices"][0]["state"],
        "approved"
    );

    let baseline_repository = TestRepository::new("baseline-claim-crash");
    let mut baseline_setup = baseline_repository.coordinator();
    let baseline_run = integer_id(
        &baseline_setup
            .create_run(
                Actor::Coordinator,
                "Baseline crash",
                "Baseline can recover",
                "Verify then implement",
            )
            .unwrap(),
        "run_id",
    );
    drop(baseline_setup);
    let status = run_crashing_child(
        &baseline_repository,
        &[
            "run-baseline".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--run".to_owned(),
            baseline_run.to_string(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_BASELINE_CLAIM",
    );
    assert!(!status.success());
    let mut baseline_recovery = baseline_repository.coordinator();
    let recovered = baseline_recovery
        .recover(Actor::Coordinator, "baseline-recovery")
        .unwrap();
    assert_eq!(recovered.outcome, "review");
    assert_eq!(
        baseline_recovery
            .show_run(Actor::Coordinator, baseline_run)
            .unwrap()
            .state,
        "baseline-review"
    );

    let final_repository = TestRepository::new("final-claim-crash");
    let mut final_setup = final_repository.coordinator();
    let final_run = create_run(&mut final_setup);
    drop(final_setup);
    let status = run_crashing_child(
        &final_repository,
        &[
            "run-finish".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--run".to_owned(),
            final_run.to_string(),
            "--status".to_owned(),
            "finished".to_owned(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_FINAL_CLAIM",
    );
    assert!(!status.success());
    let mut final_recovery = final_repository.coordinator();
    let recovered = final_recovery
        .recover(Actor::Coordinator, "final-recovery")
        .unwrap();
    assert_eq!(recovered.outcome, "review");
    assert_eq!(
        final_recovery
            .show_run(Actor::Coordinator, final_run)
            .unwrap()
            .state,
        "review"
    );

    let stop_repository = TestRepository::new("stop-claim-crash");
    let mut stop_setup = stop_repository.coordinator();
    let stop_run = create_run(&mut stop_setup);
    drop(stop_setup);
    let status = run_crashing_child(
        &stop_repository,
        &[
            "run-finish".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
            "--run".to_owned(),
            stop_run.to_string(),
            "--status".to_owned(),
            "stopped".to_owned(),
        ],
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_STOP_CLAIM",
    );
    assert!(!status.success());
    let mut stop_recovery = stop_repository.coordinator();
    let recovered = stop_recovery
        .recover(Actor::Coordinator, "stop-recovery")
        .unwrap();
    assert_eq!(recovered.outcome, "pass");
    assert_eq!(
        stop_recovery
            .show_run(Actor::Coordinator, stop_run)
            .unwrap()
            .state,
        "stopped"
    );
}
