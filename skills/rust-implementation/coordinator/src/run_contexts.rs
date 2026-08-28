use super::*;
use crate::repository::{
    create_private_directory_atomic, make_tree_removable, secure_random_hex, set_mode, sync_parent,
    test_crash_if_requested, validate_hex_identifier, write_new_file, OWNERSHIP_MARKER,
};
use rusqlite::OptionalExtension;

const RUN_CONTEXTS_CHILD: &str = "run-contexts";
const RUN_CONTEXT_ARTIFACTS: [&str; 6] = [
    "task.txt",
    "acceptance.txt",
    "work-plan.md",
    "plan-revisions.json",
    "evidence-index.json",
    "environment.json",
];

#[derive(Debug, Clone)]
struct RunContextArtifact {
    name: &'static str,
    content: Vec<u8>,
    hash: String,
}

#[derive(Debug, Clone)]
struct RunContextSpec {
    run_id: i64,
    context_hash: String,
    artifacts: Vec<RunContextArtifact>,
}

impl RunContextSpec {
    fn artifact(&self, name: &str) -> Option<&RunContextArtifact> {
        self.artifacts.iter().find(|artifact| artifact.name == name)
    }
}

impl Coordinator {
    /// Refresh the exact Coordinator-facing context for an unfinished Run.
    ///
    /// The Writer Lock serializes promotion and cleanup. The directory itself
    /// is content-addressed, while a random nonce in its name and ownership
    /// marker makes later cleanup independently provable without another
    /// database table.
    pub(super) fn refresh_run_context(&mut self, run_id: i64) -> Result<Value> {
        let mut writer = self.writer_lock("run-context")?;
        let result = self.refresh_run_context_locked(run_id);
        let release = writer.release();
        match (result, release) {
            (Ok(value), Ok(())) => Ok(value),
            (Err(error), _) => Err(error),
            (Ok(_), Err(error)) => Err(error),
        }
    }

    /// Refresh a Run context while the caller already holds the Writer Lock.
    pub(super) fn refresh_run_context_locked(&mut self, run_id: i64) -> Result<Value> {
        let spec = self
            .load_run_context_spec(run_id)?
            .ok_or_else(|| Error::Invalid(format!("Run {run_id} does not exist")))?;
        let state: String =
            self.connection
                .query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                    row.get(0)
                })?;
        if matches!(state.as_str(), "finished" | "stopped") {
            return Err(Error::Invalid(format!(
                "Run {run_id} is {state}; terminal Runs have no active context"
            )));
        }

        self.ensure_run_context_parent()?;
        if let Some(path) = self.find_current_run_context(&spec)? {
            self.cleanup_other_run_contexts(run_id, Some(&path))?;
            return self.run_context_descriptor(&spec, &path);
        }

        for _ in 0..5 {
            let nonce = secure_random_hex(32)?;
            let transaction = self
                .connection
                .transaction_with_behavior(TransactionBehavior::Immediate)?;
            let current_state: String =
                transaction.query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                    row.get(0)
                })?;
            if matches!(current_state.as_str(), "finished" | "stopped") {
                return Err(Error::Invalid(format!(
                    "Run {run_id} became {current_state} before its context could be staged"
                )));
            }
            let pending: i64 = transaction.query_row(
                "SELECT COUNT(*) FROM operation_claims
                 WHERE kind = 'run-context' AND run_id = ?1",
                [run_id],
                |row| row.get(0),
            )?;
            if pending != 0 {
                return Err(Error::Invalid(format!(
                    "Run {run_id} already has a pending context operation; recover it first"
                )));
            }
            transaction.execute(
                "INSERT INTO operation_claims(
                    kind, run_id, ownership_nonce, created_at
                 ) VALUES ('run-context', ?1, ?2, ?3)",
                params![run_id, nonce, now()?],
            )?;
            let operation_id = transaction.last_insert_rowid();
            let staging_relative =
                format!("{RUN_CONTEXTS_CHILD}/.staging-run-{run_id}-{operation_id}-{nonce}");
            transaction.execute(
                "UPDATE operation_claims SET temporary_path = ?1 WHERE id = ?2",
                params![staging_relative, operation_id],
            )?;
            transaction.commit()?;
            test_crash_if_requested(
                "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_RUN_CONTEXT_CLAIM",
            );

            let staging = self.runtime.join(&staging_relative);
            match create_private_directory_atomic(&staging) {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    self.connection.execute(
                        "DELETE FROM operation_claims
                         WHERE id = ?1 AND kind = 'run-context' AND run_id = ?2",
                        params![operation_id, run_id],
                    )?;
                    continue;
                }
                Err(error) => return Err(error.into()),
            }
            sync_parent(&staging)?;
            write_new_file(&staging.join(OWNERSHIP_MARKER), nonce.as_bytes(), 0o600)?;
            for artifact in &spec.artifacts {
                write_new_file(&staging.join(artifact.name), &artifact.content, 0o600)?;
            }
            File::open(&staging)?.sync_all()?;
            test_crash_if_requested(
                "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_RUN_CONTEXT_CREATE",
            );

            let final_name = format!("run-{run_id}-{}-{nonce}", spec.context_hash);
            let final_path = self.run_context_parent().join(final_name);
            match fs::rename(&staging, &final_path) {
                Ok(()) => sync_parent(&final_path)?,
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    self.remove_owned_run_context_path(&staging, &nonce)?;
                    self.connection.execute(
                        "DELETE FROM operation_claims
                         WHERE id = ?1 AND kind = 'run-context' AND run_id = ?2",
                        params![operation_id, run_id],
                    )?;
                    continue;
                }
                Err(error) => return Err(error.into()),
            }
            test_crash_if_requested(
                "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_RUN_CONTEXT_PROMOTE",
            );

            let current_spec = self
                .load_run_context_spec(run_id)?
                .ok_or_else(|| Error::Invalid(format!("Run {run_id} disappeared")))?;
            if current_spec.context_hash != spec.context_hash {
                self.remove_owned_run_context_path(&final_path, &nonce)?;
                self.connection.execute(
                    "DELETE FROM operation_claims
                     WHERE id = ?1 AND kind = 'run-context' AND run_id = ?2",
                    params![operation_id, run_id],
                )?;
                continue;
            }
            self.verify_run_context_path(&spec, &final_path, &nonce)?;
            let deleted = self.connection.execute(
                "DELETE FROM operation_claims
                 WHERE id = ?1 AND kind = 'run-context' AND run_id = ?2
                   AND temporary_path = ?3 AND ownership_nonce = ?4",
                params![operation_id, run_id, staging_relative, nonce],
            )?;
            if deleted != 1 {
                return Err(Error::Invalid(format!(
                    "Run context operation {operation_id} changed before finalization"
                )));
            }
            test_crash_if_requested(
                "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_RUN_CONTEXT_FINALIZE",
            );
            self.cleanup_other_run_contexts(run_id, Some(&final_path))?;
            return self.run_context_descriptor(&spec, &final_path);
        }

        Err(Error::Invalid(format!(
            "could not allocate an owned context for Run {run_id} after 5 collisions"
        )))
    }

    /// Remove every owned context directory associated with a terminal Run.
    /// Ambiguous paths are retained rather than guessed at.
    pub(super) fn cleanup_run_context(&self, run_id: i64) -> Result<usize> {
        self.cleanup_other_run_contexts(run_id, None)
    }

    /// Recover context claims before generic operation recovery sees them, then
    /// reconstruct every missing/stale unfinished context and sweep terminal
    /// contexts. The caller must hold the Writer Lock.
    pub(super) fn recover_run_contexts_locked(&mut self) -> Result<Vec<i64>> {
        let claims = {
            let mut statement = self.connection.prepare(
                "SELECT id, run_id, temporary_path, ownership_nonce
                 FROM operation_claims
                 WHERE kind = 'run-context' ORDER BY id",
            )?;
            let rows = statement.query_map([], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, Option<i64>>(1)?,
                    row.get::<_, Option<String>>(2)?,
                    row.get::<_, Option<String>>(3)?,
                ))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        for (operation_id, run_id, temporary_path, nonce) in claims {
            let run_id = run_id.ok_or_else(|| {
                Error::Invalid("run-context operation is missing its Run".to_owned())
            })?;
            let temporary_path = temporary_path.ok_or_else(|| {
                Error::Invalid("run-context operation is missing its staging path".to_owned())
            })?;
            let nonce = nonce.ok_or_else(|| {
                Error::Invalid("run-context operation is missing its ownership nonce".to_owned())
            })?;
            validate_hex_identifier("run-context ownership nonce", &nonce, 64)?;
            let expected_staging_prefix =
                format!("{RUN_CONTEXTS_CHILD}/.staging-run-{run_id}-{operation_id}-");
            if !temporary_path.starts_with(&expected_staging_prefix)
                || !temporary_path.ends_with(&nonce)
            {
                return Err(Error::Invalid(format!(
                    "run-context operation {operation_id} has an inconsistent staging path"
                )));
            }
            let staging = self.runtime.join(&temporary_path);
            if staging.exists() {
                self.remove_owned_run_context_path(&staging, &nonce)?;
            }
            // Promotion can occur just before a crash while the durable claim
            // still names staging. A final directory containing this nonce is
            // equally owned and can be retained if it exactly matches SQLite.
            let state: Option<String> = self
                .connection
                .query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                    row.get(0)
                })
                .optional()?;
            let spec = if matches!(state.as_deref(), Some("finished" | "stopped") | None) {
                None
            } else {
                self.load_run_context_spec(run_id)?
            };
            let promoted = self.find_run_context_by_nonce(run_id, &nonce)?;
            if let Some(path) = promoted {
                let keep = spec
                    .as_ref()
                    .is_some_and(|spec| self.verify_run_context_path(spec, &path, &nonce).is_ok());
                if !keep {
                    self.remove_owned_run_context_path(&path, &nonce)?;
                }
            }
            self.connection.execute(
                "DELETE FROM operation_claims
                 WHERE id = ?1 AND kind = 'run-context' AND run_id = ?2",
                params![operation_id, run_id],
            )?;
        }

        let runs = {
            let mut statement = self
                .connection
                .prepare("SELECT id, state FROM runs ORDER BY id")?;
            let rows = statement.query_map([], |row| {
                Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let mut rebuilt = Vec::new();
        for (run_id, state) in runs {
            if matches!(state.as_str(), "finished" | "stopped") {
                self.cleanup_run_context(run_id)?;
            } else {
                let spec = self
                    .load_run_context_spec(run_id)?
                    .ok_or_else(|| Error::Invalid(format!("Run {run_id} disappeared")))?;
                if self.find_current_run_context(&spec)?.is_none() {
                    self.refresh_run_context_locked(run_id)?;
                    rebuilt.push(run_id);
                } else {
                    self.cleanup_other_run_contexts(
                        run_id,
                        self.find_current_run_context(&spec)?.as_deref(),
                    )?;
                }
            }
        }
        Ok(rebuilt)
    }

    fn load_run_context_spec(&self, run_id: i64) -> Result<Option<RunContextSpec>> {
        let run = self
            .connection
            .query_row(
                "SELECT task, acceptance, plan FROM runs WHERE id = ?1",
                [run_id],
                |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                    ))
                },
            )
            .optional()?;
        let Some((task, acceptance, plan)) = run else {
            return Ok(None);
        };

        let revisions = {
            let mut statement = self.connection.prepare(
                "SELECT revision, plan, created_at
                 FROM run_plan_revisions WHERE run_id = ?1 ORDER BY revision",
            )?;
            let rows = statement.query_map([run_id], |row| {
                Ok(json!({
                    "revision": row.get::<_, i64>(0)?,
                    "plan": row.get::<_, String>(1)?,
                    "created_at": row.get::<_, i64>(2)?,
                }))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let plan_revisions = json_bytes(&json!({
            "run_id": run_id,
            "revisions": revisions,
        }))?;
        let evidence_index = json_bytes(&self.run_context_evidence_index(run_id)?)?;
        let environment = json_bytes(&self.run_cargo_environment(run_id)?)?;
        let mut artifacts = vec![
            RunContextArtifact::new("task.txt", task.into_bytes()),
            RunContextArtifact::new("acceptance.txt", acceptance.into_bytes()),
            RunContextArtifact::new("work-plan.md", plan.into_bytes()),
            RunContextArtifact::new("plan-revisions.json", plan_revisions),
            RunContextArtifact::new("evidence-index.json", evidence_index),
            RunContextArtifact::new("environment.json", environment),
        ];
        artifacts.sort_by_key(|artifact| artifact.name);
        let mut digest = Sha256::new();
        digest.update(b"implementation-skills-run-context-v1\0");
        for artifact in &artifacts {
            update_hash_field(&mut digest, artifact.name.as_bytes());
            update_hash_field(&mut digest, &artifact.content);
        }
        let context_hash = format!("{:x}", digest.finalize());
        Ok(Some(RunContextSpec {
            run_id,
            context_hash,
            artifacts,
        }))
    }

    fn run_context_evidence_index(&self, run_id: i64) -> Result<Value> {
        let tests = {
            let mut statement = self.connection.prepare(
                "SELECT e.id, e.slice_id, e.kind, e.command, e.output,
                        e.outcome, e.created_at
                 FROM evidence e JOIN slices s ON s.id = e.slice_id
                 WHERE s.run_id = ?1 ORDER BY e.id",
            )?;
            let rows = statement.query_map([run_id], |row| {
                let output: String = row.get(4)?;
                Ok(json!({
                    "evidence_id": row.get::<_, i64>(0)?,
                    "slice_id": row.get::<_, i64>(1)?,
                    "kind": row.get::<_, String>(2)?,
                    "command": row.get::<_, String>(3)?,
                    "outcome": row.get::<_, String>(5)?,
                    "created_at": row.get::<_, i64>(6)?,
                    "output": body_reference(&output),
                }))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let checks = {
            let mut statement = self.connection.prepare(
                "SELECT r.id, r.assignment_id, r.attempt_id, a.proposal_id,
                        a.kind, r.outcome, r.evidence, r.proposal_hash, r.created_at
                 FROM check_results r
                 JOIN check_assignments a ON a.id = r.assignment_id
                 JOIN proposals p ON p.id = a.proposal_id
                 JOIN slices s ON s.id = p.slice_id
                 WHERE s.run_id = ?1 ORDER BY r.id",
            )?;
            let rows = statement.query_map([run_id], |row| {
                let evidence: String = row.get(6)?;
                Ok(json!({
                    "check_result_id": row.get::<_, i64>(0)?,
                    "assignment_id": row.get::<_, i64>(1)?,
                    "attempt_id": row.get::<_, i64>(2)?,
                    "proposal_id": row.get::<_, i64>(3)?,
                    "kind": row.get::<_, String>(4)?,
                    "outcome": row.get::<_, String>(5)?,
                    "proposal_hash": row.get::<_, String>(7)?,
                    "created_at": row.get::<_, i64>(8)?,
                    "evidence": body_reference(&evidence),
                }))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let apply = self.context_command_evidence(
            run_id,
            "SELECT a.id, a.proposal_id, a.kind, a.command, a.output,
                    a.outcome, a.created_at
             FROM apply_evidence a
             JOIN proposals p ON p.id = a.proposal_id
             JOIN slices s ON s.id = p.slice_id
             WHERE s.run_id = ?1 ORDER BY a.id",
            "apply_evidence_id",
            "proposal_id",
        )?;
        let baseline = self.context_run_evidence(
            run_id,
            "SELECT id, kind, command, output, outcome, created_at
             FROM baseline_evidence WHERE run_id = ?1 ORDER BY id",
            "baseline_evidence_id",
        )?;
        let final_checks = self.context_run_evidence(
            run_id,
            "SELECT id, kind, command, output, outcome, created_at
             FROM final_evidence WHERE run_id = ?1 ORDER BY id",
            "final_evidence_id",
        )?;
        Ok(json!({
            "run_id": run_id,
            "database": "coordination.sqlite3",
            "tests": tests,
            "checks": checks,
            "apply": apply,
            "baseline": baseline,
            "final": final_checks,
        }))
    }

    fn context_command_evidence(
        &self,
        run_id: i64,
        sql: &str,
        id_name: &str,
        parent_name: &str,
    ) -> Result<Vec<Value>> {
        let mut statement = self.connection.prepare(sql)?;
        let rows = statement.query_map([run_id], |row| {
            let output: String = row.get(4)?;
            Ok(json!({
                "row": {
                    "table": if id_name == "apply_evidence_id" { "apply_evidence" } else { "unknown" },
                    "id": row.get::<_, i64>(0)?,
                    "id_name": id_name,
                },
                "parent": {
                    "id": row.get::<_, i64>(1)?,
                    "id_name": parent_name,
                },
                "kind": row.get::<_, String>(2)?,
                "command": row.get::<_, String>(3)?,
                "outcome": row.get::<_, String>(5)?,
                "created_at": row.get::<_, i64>(6)?,
                "output": body_reference(&output),
            }))
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    fn context_run_evidence(&self, run_id: i64, sql: &str, id_name: &str) -> Result<Vec<Value>> {
        let mut statement = self.connection.prepare(sql)?;
        let rows = statement.query_map([run_id], |row| {
            let output: String = row.get(3)?;
            Ok(json!({
                "row": {
                    "table": id_name.strip_suffix("_id").unwrap_or(id_name),
                    "id": row.get::<_, i64>(0)?,
                    "id_name": id_name,
                },
                "kind": row.get::<_, String>(1)?,
                "command": row.get::<_, String>(2)?,
                "outcome": row.get::<_, String>(4)?,
                "created_at": row.get::<_, i64>(5)?,
                "output": body_reference(&output),
            }))
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    fn run_context_descriptor(&self, spec: &RunContextSpec, path: &Path) -> Result<Value> {
        let relative_root = path
            .strip_prefix(&self.runtime)
            .map_err(|_| Error::Invalid("Run context escaped the Runtime Directory".to_owned()))?;
        let artifacts = RUN_CONTEXT_ARTIFACTS
            .iter()
            .map(|name| {
                let artifact = spec.artifact(name).ok_or_else(|| {
                    Error::Invalid(format!("Run context artifact {name:?} is missing"))
                })?;
                let absolute = path.join(name);
                let relative = relative_root.join(name);
                Ok(json!({
                    "name": name,
                    "runtime_relative_path": path_text(&relative)?,
                    "absolute_path": path_text(&absolute)?,
                    "size_bytes": artifact.content.len(),
                    "sha256": artifact.hash,
                }))
            })
            .collect::<Result<Vec<_>>>()?;
        Ok(json!({
            "available": true,
            "run_id": spec.run_id,
            "context_hash": spec.context_hash,
            "runtime_relative_root": path_text(relative_root)?,
            "absolute_root": path_text(path)?,
            "artifacts": artifacts,
        }))
    }

    fn find_current_run_context(&self, spec: &RunContextSpec) -> Result<Option<PathBuf>> {
        let parent = self.run_context_parent();
        let metadata = match fs::symlink_metadata(&parent) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(error.into()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "Run context parent {} is not a real directory",
                parent.display()
            )));
        }
        let prefix = format!("run-{}-{}-", spec.run_id, spec.context_hash);
        let mut candidates = fs::read_dir(&parent)?
            .filter_map(std::result::Result::ok)
            .filter_map(|entry| {
                let name = entry.file_name().into_string().ok()?;
                name.strip_prefix(&prefix)?;
                Some((name, entry.path()))
            })
            .collect::<Vec<_>>();
        candidates.sort_by(|left, right| left.0.cmp(&right.0));
        for (name, path) in candidates {
            let nonce = name.strip_prefix(&prefix).unwrap_or_default();
            if validate_hex_identifier("run-context ownership nonce", nonce, 64).is_ok()
                && self.verify_run_context_path(spec, &path, nonce).is_ok()
            {
                return Ok(Some(path));
            }
        }
        Ok(None)
    }

    fn find_run_context_by_nonce(&self, run_id: i64, nonce: &str) -> Result<Option<PathBuf>> {
        let parent = self.run_context_parent();
        if !parent.exists() {
            return Ok(None);
        }
        let prefix = format!("run-{run_id}-");
        let suffix = format!("-{nonce}");
        for entry in fs::read_dir(parent)? {
            let entry = entry?;
            let Some(name) = entry.file_name().to_str().map(str::to_owned) else {
                continue;
            };
            if name.starts_with(&prefix) && name.ends_with(&suffix) {
                return Ok(Some(entry.path()));
            }
        }
        Ok(None)
    }

    fn verify_run_context_path(
        &self,
        spec: &RunContextSpec,
        path: &Path,
        nonce: &str,
    ) -> Result<()> {
        let metadata = fs::symlink_metadata(path)?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "Run context {} is not a real directory",
                path.display()
            )));
        }
        verify_mode(&metadata, 0o700, "Run context", path)?;
        let canonical_parent = path
            .parent()
            .ok_or_else(|| Error::Invalid("Run context has no parent".to_owned()))?
            .canonicalize()?;
        if canonical_parent != self.run_context_parent().canonicalize()? {
            return Err(Error::Invalid(format!(
                "Run context {} escaped its owned parent",
                path.display()
            )));
        }
        let marker = path.join(OWNERSHIP_MARKER);
        verify_regular_file(&marker, nonce.as_bytes())?;
        for artifact in &spec.artifacts {
            verify_regular_file(&path.join(artifact.name), &artifact.content)?;
        }
        Ok(())
    }

    fn cleanup_other_run_contexts(&self, run_id: i64, keep: Option<&Path>) -> Result<usize> {
        let parent = self.run_context_parent();
        let metadata = match fs::symlink_metadata(&parent) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(0),
            Err(error) => return Err(error.into()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "Run context parent {} is not a real directory",
                parent.display()
            )));
        }
        verify_mode(&metadata, 0o700, "Run context parent", &parent)?;
        let final_prefix = format!("run-{run_id}-");
        let staging_prefix = format!(".staging-run-{run_id}-");
        let mut removed = 0;
        for entry in fs::read_dir(&parent)? {
            let entry = entry?;
            let path = entry.path();
            if keep.is_some_and(|keep| keep == path) {
                continue;
            }
            let Some(name) = entry.file_name().to_str().map(str::to_owned) else {
                continue;
            };
            if !name.starts_with(&final_prefix) && !name.starts_with(&staging_prefix) {
                continue;
            }
            let nonce = name
                .rsplit_once('-')
                .map(|(_, nonce)| nonce)
                .unwrap_or_default();
            if validate_hex_identifier("run-context ownership nonce", nonce, 64).is_err()
                || !run_context_path_has_marker(&path, nonce)?
            {
                // A name is not ownership. Retain any colliding path whose
                // private marker does not prove it belongs to this tool.
                continue;
            }
            self.remove_owned_run_context_path(&path, nonce)?;
            removed += 1;
        }
        Ok(removed)
    }

    fn remove_owned_run_context_path(&self, path: &Path, nonce: &str) -> Result<()> {
        let metadata = match fs::symlink_metadata(path) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(()),
            Err(error) => return Err(error.into()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "refusing to remove Run context {}; it is not a real directory",
                path.display()
            )));
        }
        let canonical_parent = path
            .parent()
            .ok_or_else(|| Error::Invalid("Run context has no parent".to_owned()))?
            .canonicalize()?;
        if canonical_parent != self.run_context_parent().canonicalize()? {
            return Err(Error::Invalid(format!(
                "refusing to remove Run context {}; it escaped its owned parent",
                path.display()
            )));
        }
        let marker = path.join(OWNERSHIP_MARKER);
        let marker_metadata = fs::symlink_metadata(&marker).map_err(|error| {
            Error::Invalid(format!(
                "refusing to remove Run context {}; ownership marker is unavailable: {error}",
                path.display()
            ))
        })?;
        if marker_metadata.file_type().is_symlink()
            || !marker_metadata.is_file()
            || fs::read(&marker)? != nonce.as_bytes()
        {
            return Err(Error::Invalid(format!(
                "refusing to remove Run context {}; ownership could not be proved",
                path.display()
            )));
        }
        make_tree_removable(path)?;
        fs::remove_dir_all(path)?;
        sync_parent(path)
    }

    fn ensure_run_context_parent(&self) -> Result<()> {
        let parent = self.run_context_parent();
        match create_private_directory_atomic(&parent) {
            Ok(()) => sync_parent(&parent),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                let metadata = fs::symlink_metadata(&parent)?;
                if metadata.file_type().is_symlink() || !metadata.is_dir() {
                    return Err(Error::Invalid(format!(
                        "Run context parent {} is not a real directory",
                        parent.display()
                    )));
                }
                set_mode(&parent, 0o700)?;
                let verified = fs::symlink_metadata(&parent)?;
                verify_mode(&verified, 0o700, "Run context parent", &parent)
            }
            Err(error) => Err(error.into()),
        }
    }

    fn run_context_parent(&self) -> PathBuf {
        self.runtime.join(RUN_CONTEXTS_CHILD)
    }
}

impl RunContextArtifact {
    fn new(name: &'static str, content: Vec<u8>) -> Self {
        let hash = hash_bytes(&content);
        Self {
            name,
            content,
            hash,
        }
    }
}

fn body_reference(body: &str) -> Value {
    json!({
        "size_bytes": body.len(),
        "sha256": hash_bytes(body.as_bytes()),
    })
}

fn json_bytes(value: &Value) -> Result<Vec<u8>> {
    let mut bytes = serde_json::to_vec(value)?;
    bytes.push(b'\n');
    Ok(bytes)
}

fn path_text(path: &Path) -> Result<String> {
    path.to_str()
        .map(str::to_owned)
        .ok_or_else(|| Error::Invalid(format!("path {} is not UTF-8", path.display())))
}

fn verify_regular_file(path: &Path, expected: &[u8]) -> Result<()> {
    let metadata = fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Err(Error::Invalid(format!(
            "Run context artifact {} is not a regular file",
            path.display()
        )));
    }
    verify_mode(&metadata, 0o600, "Run context artifact", path)?;
    if fs::read(path)? != expected {
        return Err(Error::Invalid(format!(
            "Run context artifact {} does not match SQLite",
            path.display()
        )));
    }
    Ok(())
}

fn run_context_path_has_marker(path: &Path, nonce: &str) -> Result<bool> {
    let metadata = match fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error.into()),
    };
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Ok(false);
    }
    let marker = path.join(OWNERSHIP_MARKER);
    let metadata = match fs::symlink_metadata(&marker) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error.into()),
    };
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Ok(false);
    }
    Ok(fs::read(marker)? == nonce.as_bytes())
}

#[cfg(unix)]
fn verify_mode(metadata: &fs::Metadata, expected: u32, kind: &str, path: &Path) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;
    if metadata.permissions().mode() & 0o777 != expected {
        return Err(Error::Invalid(format!(
            "{kind} {} is not mode {expected:04o}",
            path.display()
        )));
    }
    Ok(())
}

#[cfg(not(unix))]
fn verify_mode(_metadata: &fs::Metadata, _expected: u32, _kind: &str, _path: &Path) -> Result<()> {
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
            "implementation-coordinator-run-context-{name}-{}-{nanos}",
            std::process::id()
        ))
    }

    #[test]
    fn context_is_exact_bounded_and_cleanup_tracked() {
        let root = unique_test_repository("lifecycle");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let task = "large-task-sentinel-".repeat(4_000);
        let run = coordinator
            .create_run(
                Actor::Coordinator,
                &task,
                "exact acceptance",
                "exact work plan",
            )
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();

        let descriptor = coordinator.refresh_run_context(run_id).unwrap();
        let encoded = serde_json::to_vec(&descriptor).unwrap();
        assert!(encoded.len() < 8_192);
        assert!(!encoded
            .windows(task.len())
            .any(|window| window == task.as_bytes()));
        let root_path = PathBuf::from(descriptor["absolute_root"].as_str().unwrap());
        assert_eq!(
            fs::read(root_path.join("task.txt")).unwrap(),
            task.as_bytes()
        );
        assert_eq!(
            fs::read(root_path.join("acceptance.txt")).unwrap(),
            b"exact acceptance"
        );
        assert_eq!(
            fs::read(root_path.join("work-plan.md")).unwrap(),
            b"exact work plan"
        );
        assert_eq!(coordinator.cleanup_run_context(run_id).unwrap(), 1);
        assert!(!root_path.exists());
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn recovery_rebuilds_a_missing_context_from_sqlite() {
        let root = unique_test_repository("rebuild");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "durable plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        coordinator.cleanup_run_context(run_id).unwrap();
        let mut writer = coordinator.writer_lock("unit-test").unwrap();
        let rebuilt = coordinator.recover_run_contexts_locked().unwrap();
        writer.release().unwrap();
        assert_eq!(rebuilt, [run_id]);
        assert!(
            coordinator.refresh_run_context(run_id).unwrap()["available"]
                .as_bool()
                .unwrap()
        );
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn run_show_refreshes_the_compact_evidence_index_without_leaking_output() {
        let root = unique_test_repository("evidence-refresh");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let original_root =
            PathBuf::from(run.data["run_context"]["absolute_root"].as_str().unwrap());
        let sentinel = "evidence-output-sentinel-".repeat(4_000);
        coordinator
            .connection
            .execute(
                "INSERT INTO baseline_evidence(
                    run_id, kind, command, output, outcome, created_at
                 ) VALUES (?1, 'compiler', 'cargo check', ?2, 'pass', ?3)",
                params![run_id, sentinel, now().unwrap()],
            )
            .unwrap();

        let shown = coordinator.show_run(Actor::Coordinator, run_id).unwrap();
        let encoded = shown.json_line().unwrap();
        assert!(!encoded
            .windows(sentinel.len())
            .any(|window| window == sentinel.as_bytes()));
        assert_eq!(shown.data["evidence_counts"]["baseline"], 1);
        let refreshed_root =
            PathBuf::from(shown.data["run_context"]["absolute_root"].as_str().unwrap());
        assert_ne!(refreshed_root, original_root);
        assert!(!original_root.exists());
        let index = fs::read_to_string(refreshed_root.join("evidence-index.json")).unwrap();
        assert!(!index.contains(&sentinel));
        assert!(index.contains(&hash_bytes(sentinel.as_bytes())));
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn terminal_transition_removes_context_but_retains_an_unowned_collision() {
        let root = unique_test_repository("terminal-cleanup");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let owned = PathBuf::from(run.data["run_context"]["absolute_root"].as_str().unwrap());
        let collision = coordinator
            .run_context_parent()
            .join(format!("run-{run_id}-not-owned"));
        fs::create_dir(&collision).unwrap();

        let stopped = coordinator
            .finish_run(Actor::Coordinator, run_id, "stopped", "unit-test", &[])
            .unwrap();
        assert_eq!(stopped.state, "stopped");
        assert!(!owned.exists());
        assert!(collision.exists());
        let shown = coordinator.show_run(Actor::Coordinator, run_id).unwrap();
        assert_eq!(shown.data["run_context"]["available"], false);
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }
}
