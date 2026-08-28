use implementation_skills_coordinator::{Actor, CheckKind, Coordinator, Outcome, ToolResult};
use rusqlite::{Connection, OptionalExtension};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const SNAPSHOT_ALGORITHM: &str = "sha256:worker-snapshot-v1";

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
            "implementation-coordinator-wp2-{name}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).expect("test repository should be created");
        fs::create_dir(path.join("src")).expect("test source directory should be created");
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp2_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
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
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if !self.path.exists() {
            return;
        }
        make_tree_writable(&self.path);
        fs::remove_dir_all(&self.path).unwrap_or_else(|error| {
            panic!(
                "could not remove WP2 test repository {}: {error}",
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

fn snapshot_hash(result: &ToolResult) -> String {
    assert_eq!(
        result.data["snapshot_algorithm"], SNAPSHOT_ALGORITHM,
        "evidence should identify its versioned snapshot algorithm: {result:?}"
    );
    text_data(result, "snapshot_hash")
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
        .verify_run_baseline(Actor::Coordinator, run_id, "wp2-acceptance")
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
        .create_worker_copy(Actor::Coordinator, slice_id, "wp2-acceptance")
        .expect("Worker Copy should be created");
    (
        PathBuf::from(text_data(&result, "worker_copy")),
        text_data(&result, "worker_token"),
    )
}

fn setup_worker(
    name: &str,
) -> (
    TestRepository,
    Coordinator,
    i64,
    PathBuf,
    String,
    &'static str,
) {
    let repository = TestRepository::new(name);
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let slice_id = add_slice(&mut coordinator, run_id, focused_test);
    let (worker_copy, worker_token) = worker_assignment(&mut coordinator, slice_id);
    (
        repository,
        coordinator,
        slice_id,
        worker_copy,
        worker_token,
        focused_test,
    )
}

fn record_evidence(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    kind: &str,
    command: &str,
    outcome: Outcome,
) -> ToolResult {
    coordinator
        .record_evidence(
            Actor::Worker,
            slice_id,
            token,
            kind,
            command,
            &format!("{kind} evidence for WP2 acceptance"),
            outcome,
        )
        .unwrap_or_else(|error| panic!("{kind} evidence should be recorded: {error}"))
}

fn record_red(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    focused_test: &str,
) -> ToolResult {
    record_evidence(
        coordinator,
        slice_id,
        token,
        "failing",
        focused_test,
        Outcome::Fail,
    )
}

fn record_passing(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    focused_test: &str,
) -> ToolResult {
    record_evidence(
        coordinator,
        slice_id,
        token,
        "passing",
        focused_test,
        Outcome::Pass,
    )
}

fn record_package(coordinator: &mut Coordinator, slice_id: i64, token: &str) -> ToolResult {
    record_evidence(
        coordinator,
        slice_id,
        token,
        "package",
        "cargo test --all-targets --offline",
        Outcome::Pass,
    )
}

fn submit_proposal(
    coordinator: &mut Coordinator,
    slice_id: i64,
    token: &str,
    message: &str,
) -> (i64, String) {
    let proposal = coordinator
        .submit_proposal(Actor::Worker, slice_id, token, message)
        .expect("proposal should be submitted");
    (
        integer_id(&proposal, "proposal_id"),
        proposal.ids["proposal_hash"]
            .as_str()
            .expect("proposal hash should be text")
            .to_owned(),
    )
}

#[test]
fn every_new_evidence_record_has_exactly_one_matching_snapshot_row() {
    let (repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("evidence-snapshot-row");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker change should be written");

    let evidence = [
        record_red(&mut coordinator, slice_id, &token, focused_test),
        record_passing(&mut coordinator, slice_id, &token, focused_test),
        record_package(&mut coordinator, slice_id, &token),
    ];
    let expected_hash = snapshot_hash(&evidence[0]);
    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    for result in &evidence {
        let evidence_id = integer_id(result, "evidence_id");
        let exposed_hash = snapshot_hash(result);
        let stored: (String, String) = connection
            .query_row(
                "SELECT algorithm, snapshot_hash FROM evidence_snapshots WHERE evidence_id = ?1",
                [evidence_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .expect("evidence snapshot row should exist");
        assert_eq!(stored, (SNAPSHOT_ALGORITHM.to_owned(), exposed_hash));
        assert_eq!(
            stored.1, expected_hash,
            "unchanged content should hash equally"
        );
    }
    let missing_snapshots: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM evidence e
             LEFT JOIN evidence_snapshots es ON es.evidence_id = e.id
             WHERE e.slice_id = ?1 AND es.evidence_id IS NULL",
            [slice_id],
            |row| row.get(0),
        )
        .expect("evidence/snapshot completeness should be queryable");
    assert_eq!(missing_snapshots, 0);
}

#[test]
fn package_rejects_mutation_after_passing_then_a_fresh_pair_succeeds() {
    let (repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("package-mutation");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("first Worker change should be written");
    record_red(&mut coordinator, slice_id, &token, focused_test);
    let stale_passing = record_passing(&mut coordinator, slice_id, &token, focused_test);

    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    3\n}\n",
    )
    .expect("post-passing mutation should be written");
    let rejected = coordinator.record_evidence(
        Actor::Worker,
        slice_id,
        &token,
        "package",
        "cargo test --all-targets --offline",
        "package result for changed bytes",
        Outcome::Pass,
    );
    let error =
        rejected.expect_err("package must not describe bytes unlike latest passing evidence");
    assert!(
        error.to_string().contains("fresh passing"),
        "unexpected rejection: {error}"
    );
    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    let package_count: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM evidence WHERE slice_id = ?1 AND kind = 'package'",
            [slice_id],
            |row| row.get(0),
        )
        .expect("package count should be queryable");
    assert_eq!(
        package_count, 0,
        "rejection must not insert partial evidence"
    );
    drop(connection);

    let fresh_passing = record_passing(&mut coordinator, slice_id, &token, focused_test);
    let package = record_package(&mut coordinator, slice_id, &token);
    assert_ne!(snapshot_hash(&stale_passing), snapshot_hash(&fresh_passing));
    assert_eq!(snapshot_hash(&fresh_passing), snapshot_hash(&package));
    submit_proposal(
        &mut coordinator,
        slice_id,
        &token,
        "Submit the freshly verified bytes",
    );
}

#[test]
fn rejected_post_package_mutation_consumes_neither_evidence_nor_generation() {
    let (repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("submit-mutation");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("first Worker change should be written");
    let red = record_red(&mut coordinator, slice_id, &token, focused_test);
    record_passing(&mut coordinator, slice_id, &token, focused_test);
    record_package(&mut coordinator, slice_id, &token);
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    3\n}\n",
    )
    .expect("post-package mutation should be written");

    let rejected = coordinator.submit_proposal(
        Actor::Worker,
        slice_id,
        &token,
        "Submit bytes not covered by evidence",
    );
    assert!(
        rejected.is_err(),
        "post-package mutation should be rejected"
    );
    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    for table in ["proposals", "proposal_evidence"] {
        let count: i64 = connection
            .query_row(&format!("SELECT COUNT(*) FROM {table}"), [], |row| {
                row.get(0)
            })
            .expect("proposal table should be queryable");
        assert_eq!(count, 0, "rejected submit inserted into {table}");
    }
    drop(connection);

    let fresh_passing = record_passing(&mut coordinator, slice_id, &token, focused_test);
    let fresh_package = record_package(&mut coordinator, slice_id, &token);
    let (proposal_id, _) = submit_proposal(
        &mut coordinator,
        slice_id,
        &token,
        "Submit bytes covered by fresh evidence",
    );
    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    let generation: i64 = connection
        .query_row(
            "SELECT generation FROM proposals WHERE id = ?1",
            [proposal_id],
            |row| row.get(0),
        )
        .expect("proposal generation should be queryable");
    assert_eq!(generation, 1);
    let linked_ids = connection
        .prepare(
            "SELECT evidence_id FROM proposal_evidence WHERE proposal_id = ?1 ORDER BY evidence_id",
        )
        .expect("proposal evidence query should prepare")
        .query_map([proposal_id], |row| row.get::<_, i64>(0))
        .expect("proposal evidence should be queryable")
        .collect::<std::result::Result<Vec<_>, _>>()
        .expect("proposal evidence rows should decode");
    assert_eq!(
        linked_ids,
        [
            integer_id(&red, "evidence_id"),
            integer_id(&fresh_passing, "evidence_id"),
            integer_id(&fresh_package, "evidence_id"),
        ]
    );
}

#[test]
fn fresh_repair_pair_crosses_generation_watermark_and_reuses_only_red() {
    let (repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("fresh-repair");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("generation-one change should be written");
    let red = record_red(&mut coordinator, slice_id, &token, focused_test);
    record_passing(&mut coordinator, slice_id, &token, focused_test);
    record_package(&mut coordinator, slice_id, &token);
    let (first_proposal, first_hash) =
        submit_proposal(&mut coordinator, slice_id, &token, "Submit generation one");
    for (kind, outcome) in [
        (CheckKind::Task, Outcome::Fail),
        (CheckKind::Rust, Outcome::Pass),
    ] {
        let assignment = coordinator
            .assign_check(Actor::Coordinator, first_proposal, kind)
            .expect("generation-one check should be assigned");
        coordinator
            .record_check(
                Actor::Checker,
                authorization_id(&assignment),
                &first_hash,
                outcome,
                "independent generation-one result",
            )
            .expect("generation-one check should be recorded");
    }
    let failed = coordinator
        .proposal_status(Actor::Coordinator, first_proposal)
        .expect("generation-one status should be derived");
    assert_eq!(failed.outcome, "fail", "{failed:?}");

    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    3\n}\n",
    )
    .expect("repair change should be written");
    assert!(
        coordinator
            .submit_proposal(
                Actor::Worker,
                slice_id,
                &token,
                "Try repair without fresh evidence",
            )
            .is_err(),
        "generation one evidence crossed the generation watermark"
    );
    let repair_passing = record_passing(&mut coordinator, slice_id, &token, focused_test);
    let repair_package = record_package(&mut coordinator, slice_id, &token);
    let (second_proposal, _) = submit_proposal(
        &mut coordinator,
        slice_id,
        &token,
        "Submit freshly verified repair",
    );

    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    let first_watermark: i64 = connection
        .query_row(
            "SELECT MAX(evidence_id) FROM proposal_evidence WHERE proposal_id = ?1",
            [first_proposal],
            |row| row.get(0),
        )
        .expect("generation-one watermark should be queryable");
    assert!(integer_id(&repair_passing, "evidence_id") > first_watermark);
    assert!(
        integer_id(&repair_package, "evidence_id") > integer_id(&repair_passing, "evidence_id")
    );
    let second_links = connection
        .prepare(
            "SELECT e.id, e.kind FROM evidence e
             JOIN proposal_evidence pe ON pe.evidence_id = e.id
             WHERE pe.proposal_id = ?1 ORDER BY e.id",
        )
        .expect("generation-two evidence query should prepare")
        .query_map([second_proposal], |row| {
            Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
        })
        .expect("generation-two evidence should be queryable")
        .collect::<std::result::Result<Vec<_>, _>>()
        .expect("generation-two evidence rows should decode");
    assert_eq!(
        second_links,
        [
            (integer_id(&red, "evidence_id"), "failing".to_owned()),
            (
                integer_id(&repair_passing, "evidence_id"),
                "passing".to_owned()
            ),
            (
                integer_id(&repair_package, "evidence_id"),
                "package".to_owned()
            ),
        ]
    );
    let generations: Vec<i64> = connection
        .prepare("SELECT generation FROM proposals WHERE slice_id = ?1 ORDER BY generation")
        .expect("generation query should prepare")
        .query_map([slice_id], |row| row.get(0))
        .expect("generations should be queryable")
        .collect::<std::result::Result<_, _>>()
        .expect("generations should decode");
    assert_eq!(generations, [1, 2]);
    let red_count: i64 = connection
        .query_row(
            "SELECT COUNT(*) FROM evidence WHERE slice_id = ?1 AND kind = 'failing'",
            [slice_id],
            |row| row.get(0),
        )
        .expect("historical red count should be queryable");
    assert_eq!(red_count, 1);
}

#[test]
fn canonical_snapshot_covers_binary_path_kind_empty_directory_and_deletion() {
    let (_repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("manifest-fields");
    let probe = worker_copy.join("probe.bin");
    fs::write(&probe, [0_u8, 1, 0, 255]).expect("binary probe should be written");
    let original = snapshot_hash(&record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));

    fs::write(&probe, [0_u8, 1, 0, 254]).expect("binary probe should change");
    let changed_bytes = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(original, changed_bytes, "binary bytes must affect identity");

    let renamed = worker_copy.join("renamed.bin");
    fs::rename(&probe, &renamed).expect("probe should be renamed");
    let changed_path = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(
        changed_bytes, changed_path,
        "relative path must affect identity"
    );

    fs::remove_file(&renamed).expect("renamed file should be removed");
    fs::create_dir(&renamed).expect("same path should become an empty directory");
    let changed_kind = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(
        changed_path, changed_kind,
        "entry kind must affect identity"
    );

    fs::remove_dir(&renamed).expect("empty directory should be removed");
    let deleted = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(
        changed_kind, deleted,
        "empty directory/deletion must affect identity"
    );
}

#[cfg(unix)]
#[test]
fn canonical_snapshot_covers_modes_and_relative_link_target_bytes() {
    use std::os::unix::fs::{symlink, PermissionsExt};

    let (_repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("modes-and-links");
    let source = worker_copy.join("src/lib.rs");
    fs::set_permissions(&source, fs::Permissions::from_mode(0o644))
        .expect("initial mode should be set");
    fs::write(worker_copy.join("target.txt"), "target").expect("link target should be written");
    symlink("target.txt", worker_copy.join("link.txt")).expect("relative link should be created");
    let original = snapshot_hash(&record_red(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));

    fs::set_permissions(&source, fs::Permissions::from_mode(0o755)).expect("mode should change");
    let changed_mode = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(original, changed_mode, "Unix mode must affect identity");

    fs::remove_file(worker_copy.join("link.txt")).expect("old link should be removed");
    symlink("./target.txt", worker_copy.join("link.txt"))
        .expect("logically equivalent relative link should be recreated with different bytes");
    let changed_link = snapshot_hash(&record_passing(
        &mut coordinator,
        slice_id,
        &token,
        focused_test,
    ));
    assert_ne!(
        changed_mode, changed_link,
        "relative symbolic-link target bytes must affect identity"
    );
}

#[cfg(unix)]
#[test]
fn internal_absolute_link_has_same_identity_after_two_distinct_rebases() {
    use std::os::unix::fs::symlink;

    let repository = TestRepository::new("absolute-link-rebase");
    symlink(
        repository.path.join("src/lib.rs"),
        repository.path.join("measured.rs"),
    )
    .expect("internal absolute link should be created");
    let mut coordinator = repository.coordinator();
    let run_id = create_run(&mut coordinator);
    let focused_test = "cargo test --lib --offline";
    let first_slice = add_slice(&mut coordinator, run_id, focused_test);
    let second_slice = add_slice(&mut coordinator, run_id, focused_test);
    let (first_copy, first_token) = worker_assignment(&mut coordinator, first_slice);
    let (second_copy, second_token) = worker_assignment(&mut coordinator, second_slice);
    let first_target = fs::read_link(first_copy.join("measured.rs"))
        .expect("first rebased link should be readable");
    let second_target = fs::read_link(second_copy.join("measured.rs"))
        .expect("second rebased link should be readable");
    assert!(first_target.is_absolute());
    assert!(second_target.is_absolute());
    assert_ne!(
        first_target, second_target,
        "the physical links should point into their distinct Worker Copies"
    );

    let first_hash = snapshot_hash(&record_red(
        &mut coordinator,
        first_slice,
        &first_token,
        focused_test,
    ));
    let second_hash = snapshot_hash(&record_red(
        &mut coordinator,
        second_slice,
        &second_token,
        focused_test,
    ));
    assert_eq!(
        first_hash, second_hash,
        "safe absolute-link rebasing must preserve logical snapshot identity"
    );
}

#[test]
fn proposal_snapshot_is_complete_relative_and_immutable() {
    let (repository, mut coordinator, slice_id, worker_copy, token, focused_test) =
        setup_worker("proposal-snapshot");
    fs::write(
        worker_copy.join("src/lib.rs"),
        "pub fn measured_value() -> i32 {\n    2\n}\n",
    )
    .expect("Worker change should be written");
    fs::write(worker_copy.join("binary.dat"), [0_u8, 255, 0, 127])
        .expect("binary proposal file should be written");
    fs::create_dir(worker_copy.join("empty-directory"))
        .expect("empty proposal directory should be written");
    record_red(&mut coordinator, slice_id, &token, focused_test);
    let passing = record_passing(&mut coordinator, slice_id, &token, focused_test);
    let package = record_package(&mut coordinator, slice_id, &token);
    let evidence_hash = snapshot_hash(&passing);
    assert_eq!(evidence_hash, snapshot_hash(&package));
    let (proposal_id, _) = submit_proposal(
        &mut coordinator,
        slice_id,
        &token,
        "Capture an immutable complete snapshot",
    );

    let connection = Connection::open(repository.database_path())
        .expect("coordination database should be readable");
    let (algorithm, stored_hash, relative_path): (String, String, String) = connection
        .query_row(
            "SELECT algorithm, snapshot_hash, relative_path
             FROM proposal_snapshots WHERE proposal_id = ?1",
            [proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .expect("proposal snapshot metadata should exist");
    assert_eq!(algorithm, SNAPSHOT_ALGORITHM);
    assert_eq!(stored_hash, evidence_hash);
    assert!(!Path::new(&relative_path).is_absolute());
    assert!(!relative_path.split('/').any(|part| part == ".."));
    let snapshot_root = repository
        .path
        .join(".implementation-skills")
        .join(relative_path);
    assert!(snapshot_root.is_dir(), "snapshot repository should exist");
    let binary_kind: Option<String> = connection
        .query_row(
            "SELECT kind FROM proposal_snapshot_entries
             WHERE proposal_id = ?1 AND path = 'binary.dat'",
            [proposal_id],
            |row| row.get(0),
        )
        .optional()
        .expect("binary snapshot entry should be queryable");
    assert_eq!(binary_kind.as_deref(), Some("file"));
    let empty_kind: Option<String> = connection
        .query_row(
            "SELECT kind FROM proposal_snapshot_entries
             WHERE proposal_id = ?1 AND path = 'empty-directory'",
            [proposal_id],
            |row| row.get(0),
        )
        .optional()
        .expect("empty-directory snapshot entry should be queryable");
    assert_eq!(empty_kind.as_deref(), Some("directory"));
    drop(connection);

    fs::write(worker_copy.join("binary.dat"), b"mutated after proposal")
        .expect("Worker Copy should remain independently mutable");
    assert_eq!(
        fs::read(snapshot_root.join("binary.dat")).expect("snapshot binary should remain readable"),
        [0_u8, 255, 0, 127],
        "Proposal Snapshot must not follow later Worker Copy mutations"
    );
}
