use super::*;
use crate::repository::{
    create_private_directory_atomic, file_mode, make_tree_removable, secure_random_hex,
    sync_parent, test_crash_if_requested, validate_hex_identifier, write_new_file,
    OWNERSHIP_MARKER,
};
use rusqlite::OptionalExtension;
use serde_json::{json, Value};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const CARGO_TARGET_PARENT: &str = "cargo-target";
const CACHE_MARKER_VERSION: &str = "implementation-coordinator-cargo-cache-v1";

#[derive(Debug, Clone)]
pub(super) struct RunCargoCache {
    pub(super) absolute_path: PathBuf,
    pub(super) path_sha256: String,
}

impl Coordinator {
    /// Return the stable, private Cargo target directory for an unfinished Run,
    /// creating it atomically when needed. The cache lives outside every
    /// disposable repository copy.
    pub(super) fn ensure_run_cargo_cache(&self, run_id: i64) -> Result<RunCargoCache> {
        let state: String = self
            .connection
            .query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                row.get(0)
            })
            .optional()?
            .ok_or_else(|| Error::Invalid(format!("Run {run_id} does not exist")))?;
        if matches!(state.as_str(), "finished" | "stopped") {
            return Err(Error::Invalid(format!(
                "Run {run_id} is {state}; terminal Runs have no Cargo target cache"
            )));
        }

        let parent = self.cargo_target_parent();
        ensure_private_cache_parent(&self.runtime, &parent)?;
        let final_path = parent.join(run_id.to_string());
        let marker = self.cargo_cache_marker(run_id)?;
        match fs::symlink_metadata(&final_path) {
            Ok(_) => return self.verify_run_cargo_cache(run_id, &final_path, &marker),
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            Err(error) => return Err(error.into()),
        }

        for _ in 0..100 {
            let nonce = secure_random_hex(32)?;
            let staging = parent.join(format!(".staging-{run_id}-{nonce}"));
            match create_private_directory_atomic(&staging) {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error.into()),
            }
            sync_parent(&staging)?;
            if let Err(error) = write_new_file(&staging.join(OWNERSHIP_MARKER), &marker, 0o600) {
                let _ = fs::remove_dir(&staging);
                return Err(error.into());
            }
            fs::File::open(&staging)?.sync_all()?;
            test_crash_if_requested(
                "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CARGO_CACHE_CREATE",
            );
            match fs::rename(&staging, &final_path) {
                Ok(()) => {
                    sync_parent(&final_path)?;
                    test_crash_if_requested(
                        "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CARGO_CACHE_PROMOTE",
                    );
                    return self.verify_run_cargo_cache(run_id, &final_path, &marker);
                }
                Err(error)
                    if matches!(
                        error.kind(),
                        io::ErrorKind::AlreadyExists | io::ErrorKind::DirectoryNotEmpty
                    ) =>
                {
                    remove_owned_cache_path(&parent, &staging, &marker)?;
                    return self.verify_run_cargo_cache(run_id, &final_path, &marker);
                }
                Err(error) => {
                    let _ = remove_owned_cache_path(&parent, &staging, &marker);
                    return Err(error.into());
                }
            }
        }
        Err(Error::Invalid(format!(
            "could not allocate the Cargo target cache for Run {run_id} after 100 collisions"
        )))
    }

    pub(super) fn run_cargo_environment(&self, run_id: i64) -> Result<Value> {
        let cache = self.ensure_run_cargo_cache(run_id)?;
        Ok(json!({
            "schema_version": "1",
            "run_id": run_id,
            "variables": {
                "CARGO_TARGET_DIR": cache.absolute_path,
            },
            "cargo_target_cache": {
                "scope": "run",
                "absolute_path": cache.absolute_path,
                "path_sha256": cache.path_sha256,
                "lifecycle": "retained until this Run finishes or stops",
            }
        }))
    }

    /// Remove a terminal Run cache only after proving its database-instance
    /// marker and exact direct-child path. Missing caches are idempotent.
    pub(super) fn cleanup_run_cargo_cache(&self, run_id: i64) -> Result<bool> {
        let parent = self.cargo_target_parent();
        let path = parent.join(run_id.to_string());
        let marker = self.cargo_cache_marker(run_id)?;
        let metadata = match fs::symlink_metadata(&path) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
            Err(error) => return Err(error.into()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "refusing to remove Cargo target cache {}; it is not a real directory",
                path.display()
            )));
        }
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_BEFORE_CARGO_CACHE_CLEANUP");
        remove_owned_cache_path(&parent, &path, &marker)?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CARGO_CACHE_CLEANUP");
        cleanup_cache_parent(&self.runtime, &parent)?;
        Ok(true)
    }

    /// Sweep interrupted staging paths and caches belonging to terminal or
    /// removed Runs. The caller holds the Writer Lock during normal recovery.
    pub(super) fn recover_cargo_caches_locked(&self) -> Result<Vec<i64>> {
        let parent = self.cargo_target_parent();
        let metadata = match fs::symlink_metadata(&parent) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(error) => return Err(error.into()),
        };
        verify_private_directory(&metadata, "Cargo target cache parent", &parent)?;
        if parent.canonicalize()?.parent() != Some(self.runtime.as_path()) {
            return Err(Error::Invalid(
                "Cargo target cache parent escaped the Runtime Directory".to_owned(),
            ));
        }

        let mut cleaned = Vec::new();
        let mut entries = fs::read_dir(&parent)?.collect::<std::result::Result<Vec<_>, _>>()?;
        entries.sort_by_key(|entry| entry.file_name());
        for entry in entries {
            let Some(name) = entry.file_name().to_str().map(str::to_owned) else {
                continue;
            };
            if let Some((run_text, nonce)) = name
                .strip_prefix(".staging-")
                .and_then(|rest| rest.rsplit_once('-'))
            {
                let Ok(run_id) = run_text.parse::<i64>() else {
                    continue;
                };
                if run_id <= 0
                    || validate_hex_identifier("Cargo cache staging nonce", nonce, 64).is_err()
                {
                    continue;
                }
                let marker = self.cargo_cache_marker(run_id)?;
                remove_owned_cache_path(&parent, &entry.path(), &marker)?;
                cleaned.push(run_id);
                continue;
            }
            let Ok(run_id) = name.parse::<i64>() else {
                continue;
            };
            if run_id <= 0 {
                continue;
            }
            let state: Option<String> = self
                .connection
                .query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                    row.get(0)
                })
                .optional()?;
            if state
                .as_deref()
                .is_none_or(|state| matches!(state, "finished" | "stopped"))
            {
                let marker = self.cargo_cache_marker(run_id)?;
                remove_owned_cache_path(&parent, &entry.path(), &marker)?;
                cleaned.push(run_id);
            }
        }
        cleanup_cache_parent(&self.runtime, &parent)?;
        cleaned.sort_unstable();
        cleaned.dedup();
        Ok(cleaned)
    }

    fn verify_run_cargo_cache(
        &self,
        run_id: i64,
        path: &Path,
        expected_marker: &[u8],
    ) -> Result<RunCargoCache> {
        let metadata = fs::symlink_metadata(path)?;
        verify_private_directory(&metadata, "Cargo target cache", path)?;
        let parent = self.cargo_target_parent().canonicalize()?;
        let absolute = path.canonicalize()?;
        if absolute.parent() != Some(parent.as_path())
            || absolute.file_name().and_then(|name| name.to_str()) != Some(&run_id.to_string())
        {
            return Err(Error::Invalid(format!(
                "Cargo target cache {} escaped its Run path",
                path.display()
            )));
        }
        verify_marker(path, expected_marker)?;
        let path_text = absolute.to_str().ok_or_else(|| {
            Error::Invalid(format!(
                "Cargo target cache {} is not UTF-8",
                absolute.display()
            ))
        })?;
        let path_sha256 = hash_bytes(path_text.as_bytes());
        Ok(RunCargoCache {
            absolute_path: absolute,
            path_sha256,
        })
    }

    fn cargo_target_parent(&self) -> PathBuf {
        self.runtime.join(CARGO_TARGET_PARENT)
    }

    fn cargo_cache_marker(&self, run_id: i64) -> Result<Vec<u8>> {
        let instance_uuid: String = self.connection.query_row(
            "SELECT value FROM metadata WHERE key = 'database_instance_uuid'",
            [],
            |row| row.get(0),
        )?;
        validate_hex_identifier("database instance UUID", &instance_uuid, 32)?;
        Ok(format!("{CACHE_MARKER_VERSION}\n{instance_uuid}\n{run_id}\n").into_bytes())
    }
}

fn ensure_private_cache_parent(runtime: &Path, parent: &Path) -> Result<()> {
    if parent.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Cargo target cache parent is not a direct runtime child".to_owned(),
        ));
    }
    match create_private_directory_atomic(parent) {
        Ok(()) => sync_parent(parent)?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            let metadata = fs::symlink_metadata(parent)?;
            verify_private_directory(&metadata, "Cargo target cache parent", parent)?;
        }
        Err(error) => return Err(error.into()),
    }
    if parent.canonicalize()?.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Cargo target cache parent escaped the Runtime Directory".to_owned(),
        ));
    }
    Ok(())
}

fn verify_private_directory(metadata: &fs::Metadata, kind: &str, path: &Path) -> Result<()> {
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(Error::Invalid(format!(
            "{kind} {} is not a real directory",
            path.display()
        )));
    }
    #[cfg(unix)]
    if file_mode(metadata) & 0o777 != 0o700 {
        return Err(Error::Invalid(format!(
            "{kind} {} is not mode 0700",
            path.display()
        )));
    }
    Ok(())
}

fn verify_marker(path: &Path, expected: &[u8]) -> Result<()> {
    let marker = path.join(OWNERSHIP_MARKER);
    let metadata = fs::symlink_metadata(&marker).map_err(|error| {
        Error::Invalid(format!(
            "Cargo target cache {} has no usable ownership marker: {error}",
            path.display()
        ))
    })?;
    if metadata.file_type().is_symlink() || !metadata.is_file() || fs::read(&marker)? != expected {
        return Err(Error::Invalid(format!(
            "Cargo target cache {} ownership could not be proved",
            path.display()
        )));
    }
    #[cfg(unix)]
    if file_mode(&metadata) & 0o777 != 0o600 {
        return Err(Error::Invalid(format!(
            "Cargo target cache marker {} is not mode 0600",
            marker.display()
        )));
    }
    Ok(())
}

fn remove_owned_cache_path(parent: &Path, path: &Path, marker: &[u8]) -> Result<()> {
    let metadata = match fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error.into()),
    };
    verify_private_directory(&metadata, "Cargo target cache", path)?;
    let canonical_parent = path
        .parent()
        .ok_or_else(|| Error::Invalid("Cargo target cache has no parent".to_owned()))?
        .canonicalize()?;
    if canonical_parent != parent.canonicalize()? {
        return Err(Error::Invalid(format!(
            "refusing to remove Cargo target cache {}; it escaped its owned parent",
            path.display()
        )));
    }
    verify_marker(path, marker)?;
    make_tree_removable(path)?;
    fs::remove_dir_all(path)?;
    sync_parent(path)
}

fn cleanup_cache_parent(runtime: &Path, parent: &Path) -> Result<()> {
    let metadata = match fs::symlink_metadata(parent) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error.into()),
    };
    verify_private_directory(&metadata, "Cargo target cache parent", parent)?;
    if parent.canonicalize()?.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Cargo target cache parent escaped the Runtime Directory".to_owned(),
        ));
    }
    if fs::read_dir(parent)?.next().is_none() {
        fs::remove_dir(parent)?;
        sync_parent(parent)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn unique_test_repository(name: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "implementation-coordinator-cargo-cache-{name}-{}-{nanos}",
            std::process::id()
        ))
    }

    #[test]
    fn run_cache_is_private_stable_and_removed_with_the_run() {
        let root = unique_test_repository("lifecycle");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let first = coordinator.ensure_run_cargo_cache(run_id).unwrap();
        assert!(first.absolute_path.is_absolute());
        assert_eq!(
            first.absolute_path,
            root.join(RUNTIME_DIRECTORY)
                .join(CARGO_TARGET_PARENT)
                .join(run_id.to_string())
                .canonicalize()
                .unwrap()
        );
        #[cfg(unix)]
        assert_eq!(
            file_mode(&fs::symlink_metadata(&first.absolute_path).unwrap()) & 0o777,
            0o700
        );
        fs::write(first.absolute_path.join("persistent-artifact"), b"kept").unwrap();

        let second = coordinator.ensure_run_cargo_cache(run_id).unwrap();
        assert_eq!(second.absolute_path, first.absolute_path);
        assert_eq!(second.path_sha256, first.path_sha256);
        assert_eq!(
            fs::read(second.absolute_path.join("persistent-artifact")).unwrap(),
            b"kept"
        );
        let environment = coordinator.run_cargo_environment(run_id).unwrap();
        assert_eq!(
            environment["variables"]["CARGO_TARGET_DIR"],
            first.absolute_path.to_str().unwrap()
        );
        assert_eq!(
            environment["cargo_target_cache"]["path_sha256"],
            first.path_sha256
        );

        let stopped = coordinator
            .finish_run(Actor::Coordinator, run_id, "stopped", "cache-test", &[])
            .unwrap();
        assert_eq!(stopped.state, "stopped");
        assert!(!first.absolute_path.exists());
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn recovery_sweeps_cache_after_a_terminal_commit() {
        let root = unique_test_repository("terminal-recovery");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let cache = coordinator.ensure_run_cargo_cache(run_id).unwrap();
        fs::write(cache.absolute_path.join("build-artifact"), b"built").unwrap();
        coordinator
            .connection
            .execute(
                "UPDATE runs SET state = 'stopped', finished_at = ?1 WHERE id = ?2",
                params![now().unwrap(), run_id],
            )
            .unwrap();

        let mut writer = coordinator.writer_lock("cache-recovery-test").unwrap();
        let report = coordinator.recover_locked().unwrap();
        writer.release().unwrap();
        assert_eq!(report.cleaned_cargo_cache_run_ids, [run_id]);
        assert!(!cache.absolute_path.exists());
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }
}
