use implementation_skills_coordinator::{Actor, Coordinator};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

const BINARY: &str = env!("CARGO_BIN_EXE_implementation-coordinator");

struct TestRepository {
    path: PathBuf,
}

impl TestRepository {
    fn new(name: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("test clock should be after the Unix epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "implementation-coordinator-wp5-cache-{name}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir(&path).unwrap();
        fs::create_dir(path.join("src")).unwrap();
        fs::write(
            path.join("Cargo.toml"),
            "[package]\nname = \"wp5_cache_fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
        )
        .unwrap();
        fs::write(path.join("src/lib.rs"), "pub fn value() -> i32 { 1 }\n").unwrap();
        Self { path }
    }
}

impl Drop for TestRepository {
    fn drop(&mut self) {
        if self.path.exists() {
            make_tree_writable(&self.path);
            fs::remove_dir_all(&self.path).unwrap();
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
        fs::set_permissions(
            path,
            fs::Permissions::from_mode(if metadata.is_dir() { 0o700 } else { 0o600 }),
        )
        .unwrap();
    }
    if metadata.is_dir() {
        for entry in fs::read_dir(path).unwrap() {
            make_tree_writable(&entry.unwrap().path());
        }
    }
}

#[test]
fn terminal_cache_cleanup_failpoints_are_recovered_idempotently() {
    for failpoint in [
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_BEFORE_CARGO_CACHE_CLEANUP",
        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CARGO_CACHE_CLEANUP",
    ] {
        let repository = TestRepository::new(failpoint);
        let mut coordinator = Coordinator::open(&repository.path).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let cache = repository
            .path
            .join(".implementation-skills/cargo-target")
            .join(run_id.to_string());
        assert!(cache.exists());
        fs::write(cache.join("persistent-artifact"), b"built").unwrap();
        drop(coordinator);

        let status = Command::new(BINARY)
            .arg("--repo")
            .arg(&repository.path)
            .args(["run-finish", "--actor", "coordinator", "--run"])
            .arg(run_id.to_string())
            .args(["--status", "stopped", "--owner", "wp5-cache-crash"])
            .env(failpoint, "1")
            .env_remove("CARGO_MAKEFLAGS")
            .env_remove("MAKEFLAGS")
            .env_remove("MFLAGS")
            .status()
            .expect("crashing coordinator should start");
        assert!(!status.success(), "{failpoint} did not crash");

        let mut recovery = Coordinator::open(&repository.path).unwrap();
        let recovered = recovery
            .recover(Actor::Coordinator, "wp5-cache-recovery")
            .unwrap();
        assert_eq!(recovered.outcome, "pass", "{failpoint}: {recovered:?}");
        assert!(!cache.exists(), "{failpoint}: cache survived recovery");
        let shown = recovery.show_run(Actor::Coordinator, run_id).unwrap();
        assert_eq!(shown.state, "stopped");
        let encoded: Value = serde_json::from_slice(&recovered.json_line().unwrap()).unwrap();
        assert_eq!(encoded["state"], "ready");
    }
}
