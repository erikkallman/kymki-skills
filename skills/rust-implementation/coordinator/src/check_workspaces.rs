use crate::repository::{
    copy_repository, create_private_directory_atomic, file_mode, make_tree_removable,
    secure_random_hex, sync_parent, test_crash_if_requested, validate_hex_identifier,
    write_new_file, CopyProblem, OWNERSHIP_MARKER, REPOSITORY_CHILD,
};
use crate::snapshots::{scan_snapshot, SNAPSHOT_HASH_ALGORITHM};
use crate::{hash_bytes, Coordinator, Error, Result};
use rusqlite::{params, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const WORKSPACE_PARENT: &str = "checks";
const CONTEXT_CHILD: &str = "context";
const EVIDENCE_CHILD: &str = "evidence";
const STAGING_PREFIX: &str = ".staging-";

type CheckContextRow = (
    String,
    String,
    String,
    i64,
    i64,
    String,
    String,
    String,
    String,
    bool,
    i64,
    String,
    String,
);

#[derive(Debug, Clone)]
pub(super) struct CheckWorkspaceReservation {
    pub(super) operation_id: i64,
    pub(super) attempt_id: i64,
    pub(super) nonce: String,
    pub(super) relative_container: String,
    pub(super) staging_container: PathBuf,
    pub(super) final_container: PathBuf,
    pub(super) staging_repository: PathBuf,
    pub(super) final_repository: PathBuf,
    pub(super) staging_context: PathBuf,
    pub(super) final_context: PathBuf,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum CheckWorkspaceCleanup {
    Missing,
    Removed,
    Ambiguous,
}

pub(super) fn insert_check_workspace_claim(
    transaction: &Transaction<'_>,
    runtime: &Path,
    run_id: i64,
    slice_id: i64,
    proposal_id: i64,
    attempt_id: i64,
) -> Result<CheckWorkspaceReservation> {
    let nonce = secure_random_hex(32)?;
    transaction.execute(
        "INSERT INTO operation_claims(
            kind, run_id, slice_id, proposal_id, attempt_id,
            ownership_nonce, created_at
         ) VALUES ('check-workspace', ?1, ?2, ?3, ?4, ?5, ?6)",
        params![
            run_id,
            slice_id,
            proposal_id,
            attempt_id,
            nonce,
            crate::storage::now()?
        ],
    )?;
    let operation_id = transaction.last_insert_rowid();
    let relative_container = workspace_relative_container(operation_id, attempt_id, &nonce);
    transaction.execute(
        "UPDATE operation_claims SET temporary_path = ?1 WHERE id = ?2",
        params![relative_container, operation_id],
    )?;
    check_workspace_reservation(
        runtime,
        operation_id,
        attempt_id,
        &relative_container,
        &nonce,
    )
}

pub(super) fn check_workspace_reservation(
    runtime: &Path,
    operation_id: i64,
    attempt_id: i64,
    relative_container: &str,
    nonce: &str,
) -> Result<CheckWorkspaceReservation> {
    if operation_id <= 0 || attempt_id <= 0 {
        return Err(Error::Invalid(
            "check workspace IDs must be positive".to_owned(),
        ));
    }
    validate_hex_identifier("check workspace ownership nonce", nonce, 64)?;
    let expected = workspace_relative_container(operation_id, attempt_id, nonce);
    if relative_container != expected {
        return Err(Error::Invalid(format!(
            "check workspace operation {operation_id} has inconsistent runtime path {relative_container:?}"
        )));
    }
    let relative = Path::new(relative_container);
    let components = relative.components().collect::<Vec<_>>();
    if components.len() != 2 || components[0].as_os_str() != WORKSPACE_PARENT {
        return Err(Error::Invalid(format!(
            "check workspace path {relative_container:?} is not a direct child of its runtime parent"
        )));
    }
    let final_container = runtime.join(relative);
    if final_container.parent() != Some(runtime.join(WORKSPACE_PARENT).as_path()) {
        return Err(Error::Invalid(
            "check workspace path escaped its runtime parent".to_owned(),
        ));
    }
    let name = final_container
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| Error::Invalid("check workspace name is not UTF-8".to_owned()))?;
    let staging_container = final_container.with_file_name(format!("{STAGING_PREFIX}{name}"));
    Ok(CheckWorkspaceReservation {
        operation_id,
        attempt_id,
        nonce: nonce.to_owned(),
        relative_container: relative_container.to_owned(),
        staging_repository: staging_container.join(REPOSITORY_CHILD),
        final_repository: final_container.join(REPOSITORY_CHILD),
        staging_context: staging_container.join(CONTEXT_CHILD),
        final_context: final_container.join(CONTEXT_CHILD),
        staging_container,
        final_container,
    })
}

pub(super) fn stored_check_workspace_reservation(
    runtime: &Path,
    stored_container: &str,
) -> Result<CheckWorkspaceReservation> {
    let relative = Path::new(stored_container);
    let components = relative.components().collect::<Vec<_>>();
    if components.len() != 2 || components[0].as_os_str() != WORKSPACE_PARENT {
        return Err(Error::Invalid(format!(
            "stored Checker Workspace path {stored_container:?} is not an exact runtime-relative container"
        )));
    }
    let name = components[1]
        .as_os_str()
        .to_str()
        .ok_or_else(|| Error::Invalid("stored Checker Workspace path is not UTF-8".to_owned()))?;
    let (attempt_id, operation_id, nonce) = parse_workspace_name(name)?;
    check_workspace_reservation(runtime, operation_id, attempt_id, stored_container, nonce)
}

fn workspace_relative_container(operation_id: i64, attempt_id: i64, nonce: &str) -> String {
    format!("{WORKSPACE_PARENT}/attempt-{attempt_id}-claim-{operation_id}-{nonce}")
}

fn parse_workspace_name(name: &str) -> Result<(i64, i64, &str)> {
    let rest = name.strip_prefix("attempt-").ok_or_else(|| {
        Error::Invalid(format!("invalid Checker Workspace container name {name:?}"))
    })?;
    let (attempt, rest) = rest.split_once("-claim-").ok_or_else(|| {
        Error::Invalid(format!("invalid Checker Workspace container name {name:?}"))
    })?;
    let (operation, nonce) = rest.split_once('-').ok_or_else(|| {
        Error::Invalid(format!("invalid Checker Workspace container name {name:?}"))
    })?;
    let attempt_id = attempt
        .parse::<i64>()
        .map_err(|_| Error::Invalid(format!("invalid Checker Workspace attempt ID in {name:?}")))?;
    let operation_id = operation.parse::<i64>().map_err(|_| {
        Error::Invalid(format!(
            "invalid Checker Workspace operation ID in {name:?}"
        ))
    })?;
    validate_hex_identifier("check workspace ownership nonce", nonce, 64)?;
    Ok((attempt_id, operation_id, nonce))
}

impl Coordinator {
    pub(super) fn prepare_check_workspace(
        &mut self,
        reservation: &mut CheckWorkspaceReservation,
        proposal_id: i64,
    ) -> Result<Value> {
        let parent = self.runtime.join(WORKSPACE_PARENT);
        ensure_private_workspace_parent(&self.runtime, &parent)?;
        for _ in 0..100 {
            if reservation.final_container.exists() || reservation.staging_container.exists() {
                self.rotate_check_workspace_collision(reservation)?;
                continue;
            }
            match create_private_directory_atomic(&reservation.staging_container) {
                Ok(()) => break,
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    self.rotate_check_workspace_collision(reservation)?;
                }
                Err(error) => return Err(error.into()),
            }
        }
        if !reservation.staging_container.exists() {
            return Err(Error::Invalid(format!(
                "could not allocate Checker Workspace for attempt {} after 100 collisions",
                reservation.attempt_id
            )));
        }
        if let Err(error) = write_new_file(
            &reservation.staging_container.join(OWNERSHIP_MARKER),
            reservation.nonce.as_bytes(),
            0o600,
        ) {
            let _ = fs::remove_dir(&reservation.staging_container);
            return Err(error.into());
        }
        create_private_directory_atomic(&reservation.staging_repository)?;
        create_private_directory_atomic(&reservation.staging_context)?;
        sync_parent(&reservation.staging_context)?;
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_WORKSPACE_CREATE",
        );

        let (stored_hash, stored_path): (String, String) = self.connection.query_row(
            "SELECT snapshot_hash, relative_path FROM proposal_snapshots
             WHERE proposal_id = ?1 AND algorithm = ?2",
            params![proposal_id, SNAPSHOT_HASH_ALGORITHM],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        let source = self.resolve_proposal_snapshot_repository(&stored_path)?;
        let before = scan_snapshot(&source).map_err(check_workspace_copy_problem)?;
        if before.hash != stored_hash {
            return Err(Error::Invalid(format!(
                "Proposal Snapshot {proposal_id} changed before Checker Workspace creation"
            )));
        }
        copy_repository(&source, &reservation.staging_repository)
            .map_err(check_workspace_copy_problem)?;
        let copied =
            scan_snapshot(&reservation.staging_repository).map_err(check_workspace_copy_problem)?;
        let after = scan_snapshot(&source).map_err(check_workspace_copy_problem)?;
        if copied != before || after != before {
            return Err(Error::Invalid(format!(
                "Checker Workspace copy for attempt {} did not preserve the immutable Proposal Snapshot",
                reservation.attempt_id
            )));
        }
        self.write_check_context(
            proposal_id,
            reservation.attempt_id,
            &reservation.staging_context,
            &before.hash,
        )?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_WORKSPACE_COPY");
        self.promote_check_workspace(reservation)?;
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_WORKSPACE_PROMOTE",
        );
        self.check_workspace_descriptor_from_reservation(reservation, proposal_id, &stored_hash)
    }

    fn rotate_check_workspace_collision(
        &mut self,
        reservation: &mut CheckWorkspaceReservation,
    ) -> Result<()> {
        let nonce = secure_random_hex(32)?;
        let relative_container =
            workspace_relative_container(reservation.operation_id, reservation.attempt_id, &nonce);
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let changed = transaction.execute(
            "UPDATE operation_claims
             SET temporary_path = ?1, ownership_nonce = ?2
             WHERE id = ?3 AND kind = 'check-workspace'
                   AND attempt_id = ?4 AND temporary_path = ?5
                   AND ownership_nonce = ?6",
            params![
                relative_container,
                nonce,
                reservation.operation_id,
                reservation.attempt_id,
                reservation.relative_container,
                reservation.nonce
            ],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(format!(
                "check workspace operation {} changed while rotating a collided path",
                reservation.operation_id
            )));
        }
        transaction.commit()?;
        *reservation = check_workspace_reservation(
            &self.runtime,
            reservation.operation_id,
            reservation.attempt_id,
            &relative_container,
            &nonce,
        )?;
        Ok(())
    }

    fn write_check_context(
        &self,
        proposal_id: i64,
        attempt_id: i64,
        context: &Path,
        snapshot_hash: &str,
    ) -> Result<()> {
        let (
            task,
            acceptance,
            plan,
            slice_id,
            run_id,
            behavior,
            test_boundary,
            focused_test,
            compiler_check,
            scientific,
            generation,
            proposal_hash,
            commit_suggestion,
        ): CheckContextRow = self.connection.query_row(
            "SELECT r.task, r.acceptance, r.plan, s.id, r.id, s.behavior,
                    s.test_boundary, s.focused_test, s.compiler_check,
                    s.scientific, p.generation, p.content_hash,
                    p.commit_suggestion
             FROM proposals p
             JOIN slices s ON s.id = p.slice_id
             JOIN runs r ON r.id = s.run_id
             WHERE p.id = ?1",
            [proposal_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                    row.get(5)?,
                    row.get(6)?,
                    row.get(7)?,
                    row.get(8)?,
                    row.get(9)?,
                    row.get(10)?,
                    row.get(11)?,
                    row.get(12)?,
                ))
            },
        )?;
        write_new_file(&context.join("task.txt"), task.as_bytes(), 0o600)?;
        write_new_file(
            &context.join("acceptance.txt"),
            acceptance.as_bytes(),
            0o600,
        )?;
        write_new_file(&context.join("work-plan.md"), plan.as_bytes(), 0o600)?;
        let slice = json!({
            "run_id": run_id,
            "slice_id": slice_id,
            "behavior": behavior,
            "test_boundary": test_boundary,
            "focused_test": focused_test,
            "compiler_check": compiler_check,
            "scientific": scientific,
        });
        write_json_file(&context.join("slice.json"), &slice)?;
        write_json_file(
            &context.join("environment.json"),
            &self.run_cargo_environment(run_id)?,
        )?;

        let snapshot_entries = self.proposal_snapshot_manifest_entries(proposal_id)?;
        let changed_paths = self.proposal_changed_path_manifest(proposal_id)?;
        let evidence = self.write_proposal_evidence_context(proposal_id, context)?;
        let manifest = json!({
            "run_id": run_id,
            "slice_id": slice_id,
            "proposal_id": proposal_id,
            "assignment_attempt_id": attempt_id,
            "generation": generation,
            "proposal_hash": proposal_hash,
            "snapshot_algorithm": SNAPSHOT_HASH_ALGORITHM,
            "snapshot_hash": snapshot_hash,
            "commit_suggestion": commit_suggestion,
            "snapshot_entries": snapshot_entries,
            "changed_paths": changed_paths,
            "evidence": evidence,
        });
        write_json_file(&context.join("proposal-manifest.json"), &manifest)?;
        sync_parent(context)?;
        Ok(())
    }

    fn proposal_snapshot_manifest_entries(&self, proposal_id: i64) -> Result<Vec<Value>> {
        let mut statement = self.connection.prepare(
            "SELECT path, kind, mode, content_hash, logical_link_target
             FROM proposal_snapshot_entries WHERE proposal_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok(json!({
                "path": row.get::<_, String>(0)?,
                "kind": row.get::<_, String>(1)?,
                "mode": row.get::<_, i64>(2)?,
                "content_hash": row.get::<_, String>(3)?,
                "logical_link_target": row.get::<_, Option<String>>(4)?,
            }))
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    fn proposal_changed_path_manifest(&self, proposal_id: i64) -> Result<Vec<Value>> {
        let mut statement = self.connection.prepare(
            "SELECT path, base_kind, base_mode, base_hash,
                    new_kind, new_mode, new_hash
             FROM proposal_files WHERE proposal_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok(json!({
                "path": row.get::<_, String>(0)?,
                "base_kind": row.get::<_, Option<String>>(1)?,
                "base_mode": row.get::<_, Option<i64>>(2)?,
                "base_hash": row.get::<_, Option<String>>(3)?,
                "new_kind": row.get::<_, Option<String>>(4)?,
                "new_mode": row.get::<_, Option<i64>>(5)?,
                "new_hash": row.get::<_, Option<String>>(6)?,
            }))
        })?;
        Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
    }

    fn write_proposal_evidence_context(
        &self,
        proposal_id: i64,
        context: &Path,
    ) -> Result<Vec<Value>> {
        let evidence_directory = context.join(EVIDENCE_CHILD);
        create_private_directory_atomic(&evidence_directory)?;
        let mut statement = self.connection.prepare(
            "SELECT e.id, e.kind, e.command, e.output, e.outcome, e.created_at
             FROM evidence e
             JOIN proposal_evidence pe ON pe.evidence_id = e.id
             WHERE pe.proposal_id = ?1 ORDER BY e.id",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok((
                row.get::<_, i64>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
                row.get::<_, String>(3)?,
                row.get::<_, String>(4)?,
                row.get::<_, i64>(5)?,
            ))
        })?;
        let mut result = Vec::new();
        for row in rows {
            let (id, kind, command, output, outcome, created_at) = row?;
            let filename = format!("{id}.txt");
            write_new_file(
                &evidence_directory.join(&filename),
                output.as_bytes(),
                0o600,
            )?;
            result.push(json!({
                "evidence_id": id,
                "kind": kind,
                "command": command,
                "outcome": outcome,
                "created_at": created_at,
                "output_path": format!("{EVIDENCE_CHILD}/{filename}"),
                "output_bytes": output.len(),
                "output_sha256": hash_bytes(output.as_bytes()),
            }));
        }
        sync_parent(&evidence_directory)?;
        Ok(result)
    }

    fn promote_check_workspace(&self, reservation: &CheckWorkspaceReservation) -> Result<()> {
        if reservation.final_container.exists() {
            return Err(Error::Invalid(format!(
                "Checker Workspace final path {} already exists",
                reservation.final_container.display()
            )));
        }
        fs::rename(&reservation.staging_container, &reservation.final_container)?;
        sync_parent(&reservation.final_container)?;
        Ok(())
    }

    pub(super) fn check_workspace_descriptor(
        &self,
        attempt_id: i64,
        proposal_id: i64,
    ) -> Result<Value> {
        let (stored, snapshot_hash): (String, String) = self.connection.query_row(
            "SELECT t.workspace_path, ps.snapshot_hash
                 FROM check_attempts t
                 JOIN check_assignments a ON a.id = t.assignment_id
                 JOIN proposal_snapshots ps ON ps.proposal_id = a.proposal_id
                 WHERE t.id = ?1 AND a.proposal_id = ?2 AND t.state = 'assigned'",
            params![attempt_id, proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        let reservation = stored_check_workspace_reservation(&self.runtime, &stored)?;
        if reservation.attempt_id != attempt_id {
            return Err(Error::Invalid(
                "Checker Workspace path belongs to a different attempt".to_owned(),
            ));
        }
        self.check_workspace_descriptor_from_reservation(&reservation, proposal_id, &snapshot_hash)
    }

    fn check_workspace_descriptor_from_reservation(
        &self,
        reservation: &CheckWorkspaceReservation,
        proposal_id: i64,
        expected_snapshot_hash: &str,
    ) -> Result<Value> {
        validate_workspace_container(
            &self.runtime,
            &reservation.final_container,
            &reservation.nonce,
        )?;
        let repository = fs::canonicalize(&reservation.final_repository)?;
        if repository != reservation.final_repository {
            return Err(Error::Invalid(
                "Checker Workspace repository changed identity".to_owned(),
            ));
        }
        let metadata = fs::symlink_metadata(&repository)?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(
                "Checker Workspace repository is not a real directory".to_owned(),
            ));
        }
        #[cfg(unix)]
        if file_mode(&metadata) & 0o777 != 0o700 {
            return Err(Error::Invalid(
                "Checker Workspace repository is not mode 0700".to_owned(),
            ));
        }
        let snapshot = scan_snapshot(&repository).map_err(check_workspace_copy_problem)?;
        if snapshot.hash != expected_snapshot_hash {
            return Err(Error::Invalid(format!(
                "Checker Workspace for attempt {} no longer matches Proposal Snapshot {proposal_id}",
                reservation.attempt_id
            )));
        }
        let artifacts = describe_context(&reservation.final_context)?;
        Ok(json!({
            "root": reservation.final_container,
            "repository": repository,
            "context": reservation.final_context,
            "snapshot_algorithm": SNAPSHOT_HASH_ALGORITHM,
            "snapshot_hash": expected_snapshot_hash,
            "artifacts": artifacts,
        }))
    }

    pub(super) fn abandon_check_workspace_preparation(
        &mut self,
        reservation: &CheckWorkspaceReservation,
        reason: &str,
    ) -> Result<CheckWorkspaceCleanup> {
        let cleanup = self.cleanup_check_workspace_reservation(reservation)?;
        if cleanup == CheckWorkspaceCleanup::Ambiguous {
            return Ok(cleanup);
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        transaction.execute(
            "UPDATE check_attempts
             SET state = 'aborted', completed_at = ?1, reason = ?2,
                 workspace_path = NULL
             WHERE id = ?3 AND state = 'staging'",
            params![crate::storage::now()?, reason, reservation.attempt_id],
        )?;
        transaction.execute(
            "DELETE FROM operation_claims
             WHERE id = ?1 AND kind = 'check-workspace' AND attempt_id = ?2",
            params![reservation.operation_id, reservation.attempt_id],
        )?;
        transaction.commit()?;
        Ok(cleanup)
    }

    pub(super) fn cleanup_check_workspace_reservation(
        &self,
        reservation: &CheckWorkspaceReservation,
    ) -> Result<CheckWorkspaceCleanup> {
        let staging = inspect_workspace_container(
            &self.runtime,
            &reservation.staging_container,
            &reservation.nonce,
        )?;
        let final_path = inspect_workspace_container(
            &self.runtime,
            &reservation.final_container,
            &reservation.nonce,
        )?;
        if staging == CheckWorkspaceCleanup::Ambiguous
            || final_path == CheckWorkspaceCleanup::Ambiguous
        {
            return Ok(CheckWorkspaceCleanup::Ambiguous);
        }
        let staging = remove_inspected_workspace(&reservation.staging_container, staging)?;
        let final_path = remove_inspected_workspace(&reservation.final_container, final_path)?;
        cleanup_workspace_parent(&self.runtime)?;
        if staging == CheckWorkspaceCleanup::Removed || final_path == CheckWorkspaceCleanup::Removed
        {
            Ok(CheckWorkspaceCleanup::Removed)
        } else {
            Ok(CheckWorkspaceCleanup::Missing)
        }
    }

    pub(super) fn cleanup_check_workspace(
        &mut self,
        attempt_id: i64,
    ) -> Result<CheckWorkspaceCleanup> {
        let stored: Option<String> = self
            .connection
            .query_row(
                "SELECT workspace_path FROM check_attempts WHERE id = ?1",
                [attempt_id],
                |row| row.get(0),
            )
            .optional()?
            .flatten();
        let Some(stored) = stored else {
            return Ok(CheckWorkspaceCleanup::Missing);
        };
        let reservation = stored_check_workspace_reservation(&self.runtime, &stored)?;
        if reservation.attempt_id != attempt_id {
            return Ok(CheckWorkspaceCleanup::Ambiguous);
        }
        let result = self.cleanup_check_workspace_reservation(&reservation)?;
        if result != CheckWorkspaceCleanup::Ambiguous {
            self.connection.execute(
                "UPDATE check_attempts SET workspace_path = NULL
                 WHERE id = ?1 AND workspace_path = ?2",
                params![attempt_id, stored],
            )?;
        }
        Ok(result)
    }

    pub(super) fn cleanup_proposal_check_workspaces(
        &mut self,
        proposal_id: i64,
    ) -> Result<Vec<i64>> {
        let attempt_ids = {
            let mut statement = self.connection.prepare(
                "SELECT t.id FROM check_attempts t
                 JOIN check_assignments a ON a.id = t.assignment_id
                 WHERE a.proposal_id = ?1 AND t.workspace_path IS NOT NULL
                       AND t.state IN ('revoked', 'submitted', 'aborted')
                 ORDER BY t.id",
            )?;
            let rows = statement.query_map([proposal_id], |row| row.get::<_, i64>(0))?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let mut ambiguous = Vec::new();
        for attempt_id in attempt_ids {
            if self.cleanup_check_workspace(attempt_id)? == CheckWorkspaceCleanup::Ambiguous {
                ambiguous.push(attempt_id);
            }
        }
        Ok(ambiguous)
    }

    pub(super) fn cleanup_run_check_workspaces(&mut self, run_id: i64) -> Result<Vec<i64>> {
        let proposal_ids = {
            let mut statement = self.connection.prepare(
                "SELECT p.id FROM proposals p
                 JOIN slices s ON s.id = p.slice_id
                 WHERE s.run_id = ?1 ORDER BY p.id",
            )?;
            let rows = statement.query_map([run_id], |row| row.get::<_, i64>(0))?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let mut ambiguous = Vec::new();
        for proposal_id in proposal_ids {
            ambiguous.extend(self.cleanup_proposal_check_workspaces(proposal_id)?);
        }
        ambiguous.sort_unstable();
        ambiguous.dedup();
        Ok(ambiguous)
    }
}

fn write_json_file(path: &Path, value: &Value) -> Result<()> {
    let mut bytes = serde_json::to_vec_pretty(value)?;
    bytes.push(b'\n');
    write_new_file(path, &bytes, 0o600)?;
    Ok(())
}

fn describe_context(context: &Path) -> Result<Value> {
    let metadata = fs::symlink_metadata(context)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(Error::Invalid(
            "Checker Workspace context is not a real directory".to_owned(),
        ));
    }
    #[cfg(unix)]
    if file_mode(&metadata) & 0o777 != 0o700 {
        return Err(Error::Invalid(
            "Checker Workspace context is not mode 0700".to_owned(),
        ));
    }
    let fixed = [
        ("task", "task.txt"),
        ("acceptance", "acceptance.txt"),
        ("work_plan", "work-plan.md"),
        ("slice", "slice.json"),
        ("environment", "environment.json"),
        ("proposal_manifest", "proposal-manifest.json"),
    ];
    let mut artifacts = serde_json::Map::new();
    for (key, filename) in fixed {
        let path = context.join(filename);
        let bytes = read_regular_private_file(&path)?;
        artifacts.insert(
            key.to_owned(),
            json!({
                "path": path,
                "bytes": bytes.len(),
                "sha256": hash_bytes(&bytes),
            }),
        );
    }
    let evidence = context.join(EVIDENCE_CHILD);
    let evidence_metadata = fs::symlink_metadata(&evidence)?;
    if evidence_metadata.file_type().is_symlink() || !evidence_metadata.is_dir() {
        return Err(Error::Invalid(
            "Checker Workspace evidence context is not a real directory".to_owned(),
        ));
    }
    #[cfg(unix)]
    if file_mode(&evidence_metadata) & 0o777 != 0o700 {
        return Err(Error::Invalid(
            "Checker Workspace evidence context is not mode 0700".to_owned(),
        ));
    }
    let mut files = fs::read_dir(&evidence)?.collect::<std::result::Result<Vec<_>, _>>()?;
    files.sort_by_key(|entry| entry.file_name());
    let mut digest = Sha256::new();
    let mut total_bytes = 0_u64;
    for entry in &files {
        let name = entry.file_name();
        let name = name.to_str().ok_or_else(|| {
            Error::Invalid("Checker Workspace evidence filename is not UTF-8".to_owned())
        })?;
        let id = name.strip_suffix(".txt").ok_or_else(|| {
            Error::Invalid(format!(
                "unexpected Checker Workspace evidence artifact {name:?}"
            ))
        })?;
        id.parse::<i64>().map_err(|_| {
            Error::Invalid(format!(
                "unexpected Checker Workspace evidence artifact {name:?}"
            ))
        })?;
        let bytes = read_regular_private_file(&entry.path())?;
        total_bytes = total_bytes.saturating_add(bytes.len() as u64);
        update_hash_field(&mut digest, name.as_bytes());
        update_hash_field(&mut digest, &bytes);
    }
    artifacts.insert(
        "evidence".to_owned(),
        json!({
            "path": evidence,
            "count": files.len(),
            "bytes": total_bytes,
            "sha256": format!("{:x}", digest.finalize()),
        }),
    );
    Ok(Value::Object(artifacts))
}

fn read_regular_private_file(path: &Path) -> Result<Vec<u8>> {
    let metadata = fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_file() {
        return Err(Error::Invalid(format!(
            "Checker Workspace artifact {} is not a regular file",
            path.display()
        )));
    }
    #[cfg(unix)]
    if file_mode(&metadata) & 0o777 != 0o600 {
        return Err(Error::Invalid(format!(
            "Checker Workspace artifact {} is not mode 0600",
            path.display()
        )));
    }
    Ok(fs::read(path)?)
}

fn update_hash_field(digest: &mut Sha256, value: &[u8]) {
    digest.update((value.len() as u64).to_le_bytes());
    digest.update(value);
}

fn ensure_private_workspace_parent(runtime: &Path, parent: &Path) -> Result<()> {
    if parent.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Checker Workspace parent is not a direct runtime child".to_owned(),
        ));
    }
    match create_private_directory_atomic(parent) {
        Ok(()) => sync_parent(parent)?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            let metadata = fs::symlink_metadata(parent)?;
            if metadata.file_type().is_symlink() || !metadata.is_dir() {
                return Err(Error::Invalid(
                    "Checker Workspace parent is not a real directory".to_owned(),
                ));
            }
            #[cfg(unix)]
            if file_mode(&metadata) & 0o777 != 0o700 {
                return Err(Error::Invalid(
                    "Checker Workspace parent is not mode 0700".to_owned(),
                ));
            }
        }
        Err(error) => return Err(error.into()),
    }
    if parent.canonicalize()?.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Checker Workspace parent escaped the runtime directory".to_owned(),
        ));
    }
    Ok(())
}

fn validate_workspace_container(runtime: &Path, container: &Path, nonce: &str) -> Result<()> {
    let parent = runtime.join(WORKSPACE_PARENT);
    let canonical_parent = parent.canonicalize()?;
    if canonical_parent != parent || container.parent() != Some(parent.as_path()) {
        return Err(Error::Invalid(
            "Checker Workspace container escaped its runtime parent".to_owned(),
        ));
    }
    let metadata = fs::symlink_metadata(container)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(Error::Invalid(
            "Checker Workspace container is not a real directory".to_owned(),
        ));
    }
    #[cfg(unix)]
    if file_mode(&metadata) & 0o777 != 0o700 {
        return Err(Error::Invalid(
            "Checker Workspace container is not mode 0700".to_owned(),
        ));
    }
    let marker = container.join(OWNERSHIP_MARKER);
    let marker_metadata = fs::symlink_metadata(&marker)?;
    if marker_metadata.file_type().is_symlink() || !marker_metadata.is_file() {
        return Err(Error::Invalid(
            "Checker Workspace ownership marker is not a regular file".to_owned(),
        ));
    }
    if fs::read(marker)? != nonce.as_bytes() {
        return Err(Error::Invalid(
            "Checker Workspace ownership marker does not match its claimed nonce".to_owned(),
        ));
    }
    Ok(())
}

fn inspect_workspace_container(
    runtime: &Path,
    container: &Path,
    nonce: &str,
) -> Result<CheckWorkspaceCleanup> {
    match fs::symlink_metadata(container) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(CheckWorkspaceCleanup::Missing),
        Err(error) => Err(error.into()),
        Ok(_) => match validate_workspace_container(runtime, container, nonce) {
            Ok(()) => Ok(CheckWorkspaceCleanup::Removed),
            Err(_) => Ok(CheckWorkspaceCleanup::Ambiguous),
        },
    }
}

fn remove_inspected_workspace(
    container: &Path,
    inspected: CheckWorkspaceCleanup,
) -> Result<CheckWorkspaceCleanup> {
    match inspected {
        CheckWorkspaceCleanup::Missing => Ok(CheckWorkspaceCleanup::Missing),
        CheckWorkspaceCleanup::Ambiguous => Ok(CheckWorkspaceCleanup::Ambiguous),
        CheckWorkspaceCleanup::Removed => {
            make_tree_removable(container)?;
            fs::remove_dir_all(container)?;
            sync_parent(container)?;
            Ok(CheckWorkspaceCleanup::Removed)
        }
    }
}

fn cleanup_workspace_parent(runtime: &Path) -> Result<()> {
    let parent = runtime.join(WORKSPACE_PARENT);
    match fs::remove_dir(&parent) {
        Ok(()) => sync_parent(&parent),
        Err(error)
            if matches!(
                error.kind(),
                io::ErrorKind::NotFound | io::ErrorKind::DirectoryNotEmpty
            ) =>
        {
            Ok(())
        }
        Err(error) => Err(error.into()),
    }
}

fn check_workspace_copy_problem(problem: CopyProblem) -> Error {
    match problem {
        CopyProblem::ExternalSymlink { path, target } => Error::Invalid(format!(
            "symbolic link {path:?} cannot be represented in a Checker Workspace: {target}"
        )),
        CopyProblem::Tool(error) => error,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn workspace_paths_round_trip_and_reject_cross_attempt_reuse() {
        let runtime = Path::new("/tmp/example/.implementation-skills");
        let nonce = "ab".repeat(32);
        let stored = workspace_relative_container(17, 23, &nonce);
        let parsed = stored_check_workspace_reservation(runtime, &stored).unwrap();
        assert_eq!(parsed.operation_id, 17);
        assert_eq!(parsed.attempt_id, 23);
        assert_eq!(parsed.nonce, nonce);
        assert!(check_workspace_reservation(runtime, 17, 24, &stored, &nonce).is_err());
    }
}
