use crate::storage::{create_review_event, now};
use crate::{
    hash_bytes, hex_bytes, Coordinator, Entry, EntryKind, Error, ProposalEntry, RecoveryReport,
    Result, RUNTIME_DIRECTORY,
};
use rusqlite::{params, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Component, Path, PathBuf};

pub(super) const OWNERSHIP_MARKER: &str = ".owner";
pub(super) const REPOSITORY_CHILD: &str = "repository";
const TEMP_PARENT_PREFIX: &str = "implementation-skills-runtime-";

#[derive(Debug, Clone)]
pub(super) struct OwnedReservation {
    pub(super) operation_id: i64,
    pub(super) relative_container: String,
    pub(super) nonce: String,
    pub(super) container: PathBuf,
    pub(super) repository: PathBuf,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum OwnedCleanup {
    Missing,
    Removed,
    Ambiguous,
}

pub(super) fn secure_random_hex(bytes: usize) -> Result<String> {
    let mut random = vec![0_u8; bytes];
    getrandom::getrandom(&mut random)
        .map_err(|error| Error::Invalid(format!("operating-system randomness failed: {error}")))?;
    Ok(hex_bytes(&random))
}

pub(super) fn validate_hex_identifier(name: &str, value: &str, length: usize) -> Result<()> {
    if value.len() != length
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return Err(Error::Invalid(format!(
            "{name} must be exactly {length} lowercase hexadecimal characters"
        )));
    }
    Ok(())
}

pub(super) fn initialize_database_temp_parent(instance_uuid: &str) -> Result<PathBuf> {
    validate_hex_identifier("database instance UUID", instance_uuid, 32)?;
    let temporary_root = std::env::temp_dir();
    let temporary_root = temporary_root.canonicalize()?;
    let parent = temporary_root.join(format!("{TEMP_PARENT_PREFIX}{instance_uuid}"));
    match fs::symlink_metadata(&parent) {
        Ok(metadata) => {
            if metadata.file_type().is_symlink() || !metadata.is_dir() {
                return Err(Error::Invalid(format!(
                    "database temporary parent {} is not a real directory",
                    parent.display()
                )));
            }
            #[cfg(unix)]
            if file_mode(&metadata) & 0o777 != 0o700 {
                return Err(Error::Invalid(format!(
                    "database temporary parent {} is not mode 0700",
                    parent.display()
                )));
            }
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(parent),
        Err(error) => return Err(error.into()),
    }
    let canonical = parent.canonicalize()?;
    if canonical.parent() != Some(temporary_root.as_path()) {
        return Err(Error::Invalid(format!(
            "database temporary parent {} escaped the system temporary directory",
            canonical.display()
        )));
    }
    Ok(canonical)
}

fn ensure_database_temp_parent(parent: &Path) -> Result<()> {
    let temporary_root = std::env::temp_dir().canonicalize()?;
    if parent.parent() != Some(temporary_root.as_path()) {
        return Err(Error::Invalid(format!(
            "database temporary parent {} is not a direct child of the system temporary directory",
            parent.display()
        )));
    }
    let uuid = parent
        .file_name()
        .and_then(|name| name.to_str())
        .and_then(|name| name.strip_prefix(TEMP_PARENT_PREFIX))
        .ok_or_else(|| {
            Error::Invalid(format!(
                "database temporary parent {} has an invalid name",
                parent.display()
            ))
        })?;
    validate_hex_identifier("database instance UUID", uuid, 32)?;
    match create_private_directory_atomic(parent) {
        Ok(()) => sync_parent(parent)?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            let metadata = fs::symlink_metadata(parent)?;
            if metadata.file_type().is_symlink() || !metadata.is_dir() {
                return Err(Error::Invalid(format!(
                    "database temporary parent {} is not a real directory",
                    parent.display()
                )));
            }
            #[cfg(unix)]
            if file_mode(&metadata) & 0o777 != 0o700 {
                return Err(Error::Invalid(format!(
                    "database temporary parent {} is not mode 0700",
                    parent.display()
                )));
            }
        }
        Err(error) => return Err(error.into()),
    }
    if parent.canonicalize()? != parent {
        return Err(Error::Invalid(format!(
            "database temporary parent {} changed identity during creation",
            parent.display()
        )));
    }
    Ok(())
}

impl Coordinator {
    pub(super) fn reservation_from_parts(
        &self,
        operation_id: i64,
        relative_container: &str,
        nonce: &str,
    ) -> Result<OwnedReservation> {
        validate_hex_identifier("ownership nonce", nonce, 64)?;
        let expected = format!("claim-{operation_id}-{nonce}");
        if relative_container != expected {
            return Err(Error::Invalid(format!(
                "operation {operation_id} has inconsistent owned path {relative_container:?}"
            )));
        }
        let relative = Path::new(relative_container);
        validate_owned_relative_path(relative)?;
        let container = self.temp_parent.join(relative);
        if container.parent() != Some(self.temp_parent.as_path()) {
            return Err(Error::Invalid(format!(
                "operation {operation_id} path is not a direct child of the database temporary parent"
            )));
        }
        Ok(OwnedReservation {
            operation_id,
            relative_container: relative_container.to_owned(),
            nonce: nonce.to_owned(),
            repository: container.join(REPOSITORY_CHILD),
            container,
        })
    }

    pub(super) fn prepare_owned_reservation(
        &mut self,
        reservation: &mut OwnedReservation,
    ) -> Result<()> {
        ensure_database_temp_parent(&self.temp_parent)?;
        for _ in 0..100 {
            match create_private_directory_atomic(&reservation.container) {
                Ok(()) => break,
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    let nonce = secure_random_hex(32)?;
                    let relative_container = format!("claim-{}-{nonce}", reservation.operation_id);
                    let transaction = self
                        .connection
                        .transaction_with_behavior(TransactionBehavior::Immediate)?;
                    let changed = transaction.execute(
                        "UPDATE operation_claims
                         SET temporary_path = ?1, ownership_nonce = ?2
                         WHERE id = ?3 AND temporary_path = ?4 AND ownership_nonce = ?5",
                        params![
                            relative_container,
                            nonce,
                            reservation.operation_id,
                            reservation.relative_container,
                            reservation.nonce
                        ],
                    )?;
                    if changed != 1 {
                        return Err(Error::Invalid(format!(
                            "operation {} changed while retrying a collided reservation",
                            reservation.operation_id
                        )));
                    }
                    transaction.commit()?;
                    *reservation = self.reservation_from_parts(
                        reservation.operation_id,
                        &relative_container,
                        &nonce,
                    )?;
                }
                Err(error) => return Err(error.into()),
            }
            if reservation.container.exists() {
                continue;
            }
        }
        if !reservation.container.exists() {
            return Err(Error::Invalid(format!(
                "could not allocate owned reservation for operation {} after 100 collisions",
                reservation.operation_id
            )));
        }
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_RESERVATION_CREATE");
        if let Err(error) = write_new_file(
            &reservation.container.join(OWNERSHIP_MARKER),
            reservation.nonce.as_bytes(),
            0o600,
        ) {
            let _ = fs::remove_dir(&reservation.container);
            return Err(error.into());
        }
        sync_parent(&reservation.container.join(OWNERSHIP_MARKER))?;
        create_private_directory_atomic(&reservation.repository)?;
        sync_parent(&reservation.repository)?;
        Ok(())
    }

    pub(super) fn cleanup_owned_reservation(
        &self,
        reservation: &OwnedReservation,
    ) -> Result<OwnedCleanup> {
        let metadata = match fs::symlink_metadata(&reservation.container) {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                self.cleanup_empty_temp_parent()?;
                return Ok(OwnedCleanup::Missing);
            }
            Err(error) => return Err(error.into()),
        };
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Ok(OwnedCleanup::Ambiguous);
        }
        let canonical_parent = reservation
            .container
            .parent()
            .ok_or_else(|| Error::Invalid("owned reservation has no parent".to_owned()))?
            .canonicalize()?;
        if canonical_parent != self.temp_parent {
            return Ok(OwnedCleanup::Ambiguous);
        }
        let marker = reservation.container.join(OWNERSHIP_MARKER);
        match fs::symlink_metadata(&marker) {
            Ok(marker_metadata)
                if marker_metadata.is_file() && !marker_metadata.file_type().is_symlink() =>
            {
                if fs::read(&marker)? != reservation.nonce.as_bytes() {
                    return Ok(OwnedCleanup::Ambiguous);
                }
                make_tree_removable(&reservation.container)?;
                fs::remove_dir_all(&reservation.container)?;
                sync_parent(&reservation.container)?;
                self.cleanup_empty_temp_parent()?;
                Ok(OwnedCleanup::Removed)
            }
            Ok(_) => Ok(OwnedCleanup::Ambiguous),
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                if fs::read_dir(&reservation.container)?.next().is_none() {
                    fs::remove_dir(&reservation.container)?;
                    sync_parent(&reservation.container)?;
                    self.cleanup_empty_temp_parent()?;
                    Ok(OwnedCleanup::Removed)
                } else {
                    Ok(OwnedCleanup::Ambiguous)
                }
            }
            Err(error) => Err(error.into()),
        }
    }

    pub(super) fn resolve_worker_copy(&self, stored: &str) -> Result<PathBuf> {
        let relative = Path::new(stored);
        validate_owned_relative_path(relative)?;
        let components = relative.components().collect::<Vec<_>>();
        if components.len() != 2 || components[1].as_os_str() != REPOSITORY_CHILD {
            return Err(Error::Invalid(format!(
                "stored Worker Copy path {stored:?} is not an owned repository child"
            )));
        }
        let container_name = components[0]
            .as_os_str()
            .to_str()
            .ok_or_else(|| Error::Invalid("stored Worker Copy path is not UTF-8".to_owned()))?;
        let (_operation_id, nonce) = parse_claim_container(container_name)?;
        let resolved = self.temp_parent.join(relative);
        let parent = resolved
            .parent()
            .ok_or_else(|| Error::Invalid("stored Worker Copy has no container".to_owned()))?;
        let canonical_parent = parent.canonicalize()?;
        if canonical_parent.parent() != Some(self.temp_parent.as_path()) {
            return Err(Error::Invalid(format!(
                "stored Worker Copy path {stored:?} escaped its database temporary parent"
            )));
        }
        let container_metadata = fs::symlink_metadata(parent)?;
        if container_metadata.file_type().is_symlink() || !container_metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "stored Worker Copy container {container_name:?} is not a real directory"
            )));
        }
        #[cfg(unix)]
        if file_mode(&container_metadata) & 0o777 != 0o700 {
            return Err(Error::Invalid(format!(
                "stored Worker Copy container {container_name:?} is not mode 0700"
            )));
        }
        let marker = parent.join(OWNERSHIP_MARKER);
        let marker_metadata = fs::symlink_metadata(&marker).map_err(|error| {
            Error::Invalid(format!(
                "stored Worker Copy ownership marker is unavailable: {error}"
            ))
        })?;
        if marker_metadata.file_type().is_symlink() || !marker_metadata.is_file() {
            return Err(Error::Invalid(
                "stored Worker Copy ownership marker is not a regular file".to_owned(),
            ));
        }
        if fs::read(&marker)? != nonce.as_bytes() {
            return Err(Error::Invalid(
                "stored Worker Copy ownership marker does not match its claimed nonce".to_owned(),
            ));
        }
        let metadata = fs::symlink_metadata(&resolved)?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(format!(
                "stored Worker Copy path {stored:?} is not a real repository directory"
            )));
        }
        #[cfg(unix)]
        if file_mode(&metadata) & 0o777 != 0o700 {
            return Err(Error::Invalid(format!(
                "stored Worker Copy path {stored:?} is not mode 0700"
            )));
        }
        Ok(resolved)
    }

    pub(super) fn worker_copy_storage_path(&self, reservation: &OwnedReservation) -> String {
        format!("{}/{}", reservation.relative_container, REPOSITORY_CHILD)
    }

    pub(super) fn cleanup_verification_reservation(
        &self,
        reservation: &OwnedReservation,
    ) -> Result<()> {
        match self.cleanup_owned_reservation(reservation)? {
            OwnedCleanup::Missing | OwnedCleanup::Removed => Ok(()),
            OwnedCleanup::Ambiguous => Err(Error::Invalid(format!(
                "refusing to remove Verification Copy for operation {}; ownership could not be proved",
                reservation.operation_id
            ))),
        }
    }

    fn cleanup_empty_temp_parent(&self) -> Result<()> {
        match fs::remove_dir(&self.temp_parent) {
            Ok(()) => sync_parent(&self.temp_parent),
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
}

pub(super) fn insert_owned_claim(
    transaction: &Transaction<'_>,
    temp_parent: &Path,
    kind: &str,
    run_id: Option<i64>,
    slice_id: Option<i64>,
    proposal_id: Option<i64>,
) -> Result<OwnedReservation> {
    let nonce = secure_random_hex(32)?;
    transaction.execute(
        "INSERT INTO operation_claims(
            kind, run_id, slice_id, proposal_id, ownership_nonce, created_at
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
        params![kind, run_id, slice_id, proposal_id, nonce, now()?],
    )?;
    let operation_id = transaction.last_insert_rowid();
    let relative_container = format!("claim-{operation_id}-{nonce}");
    transaction.execute(
        "UPDATE operation_claims SET temporary_path = ?1 WHERE id = ?2",
        params![relative_container, operation_id],
    )?;
    validate_hex_identifier("ownership nonce", &nonce, 64)?;
    let container = temp_parent.join(&relative_container);
    Ok(OwnedReservation {
        operation_id,
        relative_container,
        nonce,
        repository: container.join(REPOSITORY_CHILD),
        container,
    })
}

#[derive(Debug, Clone)]
struct LegacyWorkerSource {
    slice_id: i64,
    run_id: i64,
    absolute_path: String,
    state: String,
}

impl Coordinator {
    pub(super) fn resume_legacy_worker_imports(
        &mut self,
        retry_reviews: bool,
    ) -> Result<RecoveryReport> {
        let sources = {
            let mut statement = self.connection.prepare(
                "SELECT l.slice_id, s.run_id, l.absolute_path, l.state
                 FROM legacy_worker_copy_sources l
                 JOIN slices s ON s.id = l.slice_id
                 WHERE l.state <> 'imported'
                 ORDER BY l.slice_id",
            )?;
            let mapped = statement.query_map([], |row| {
                Ok(LegacyWorkerSource {
                    slice_id: row.get(0)?,
                    run_id: row.get(1)?,
                    absolute_path: row.get(2)?,
                    state: row.get(3)?,
                })
            })?;
            mapped.collect::<std::result::Result<Vec<_>, _>>()?
        };
        let mut report = RecoveryReport::default();
        for source in sources {
            let mut state = source.state.as_str();
            if state == "review" && !retry_reviews {
                let event_id = self.ensure_legacy_import_review(
                    &source,
                    None,
                    "legacy Worker Copy import still requires recovery",
                    json!({"source": source.absolute_path}),
                    false,
                )?;
                report.review_event_ids.push(event_id);
                continue;
            }
            if matches!(state, "importing" | "review") {
                if let Some(reservation) = self.legacy_import_claim(source.slice_id)? {
                    match self.cleanup_owned_reservation(&reservation)? {
                        OwnedCleanup::Ambiguous => {
                            let event_id = self.ensure_legacy_import_review(
                                &source,
                                Some(reservation.operation_id),
                                "legacy Worker Copy import retained a path whose ownership could not be proved",
                                json!({
                                    "source": source.absolute_path,
                                    "operation_id": reservation.operation_id,
                                    "relative_path": reservation.relative_container,
                                }),
                                false,
                            )?;
                            report.review_event_ids.push(event_id);
                            continue;
                        }
                        OwnedCleanup::Missing | OwnedCleanup::Removed => {
                            self.reset_legacy_import_to_pending(
                                source.slice_id,
                                Some(reservation.operation_id),
                            )?;
                        }
                    }
                } else {
                    self.reset_legacy_import_to_pending(source.slice_id, None)?;
                }
                state = "pending";
            }
            if state == "pending" {
                match self.import_legacy_worker_copy(&source)? {
                    Some(slice_id) => report.imported_legacy_worker_slice_ids.push(slice_id),
                    None => {
                        if let Some(event_id) = self.open_legacy_import_review(source.slice_id)? {
                            report.review_event_ids.push(event_id);
                        }
                    }
                }
            }
        }
        report.review_event_ids.sort_unstable();
        report.review_event_ids.dedup();
        Ok(report)
    }

    fn legacy_import_claim(&self, slice_id: i64) -> Result<Option<OwnedReservation>> {
        let rows = {
            let mut statement = self.connection.prepare(
                "SELECT id, temporary_path, ownership_nonce
                 FROM operation_claims
                 WHERE kind = 'legacy-worker-import' AND slice_id = ?1
                 ORDER BY id",
            )?;
            let mapped = statement.query_map([slice_id], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, Option<String>>(1)?,
                    row.get::<_, Option<String>>(2)?,
                ))
            })?;
            mapped.collect::<std::result::Result<Vec<_>, _>>()?
        };
        if rows.len() > 1 {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy for slice {slice_id} has multiple import claims"
            )));
        }
        rows.into_iter()
            .next()
            .map(|(operation_id, relative, nonce)| {
                let relative = relative.ok_or_else(|| {
                    Error::Invalid(format!(
                        "legacy Worker Copy import {operation_id} is missing its owned path"
                    ))
                })?;
                let nonce = nonce.ok_or_else(|| {
                    Error::Invalid(format!(
                        "legacy Worker Copy import {operation_id} is missing its ownership nonce"
                    ))
                })?;
                self.reservation_from_parts(operation_id, &relative, &nonce)
            })
            .transpose()
    }

    fn reset_legacy_import_to_pending(
        &mut self,
        slice_id: i64,
        operation_id: Option<i64>,
    ) -> Result<()> {
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        if let Some(operation_id) = operation_id {
            transaction.execute(
                "DELETE FROM operation_claims
                 WHERE id = ?1 AND kind = 'legacy-worker-import' AND slice_id = ?2",
                params![operation_id, slice_id],
            )?;
        }
        let changed = transaction.execute(
            "UPDATE legacy_worker_copy_sources
             SET state = 'pending', imported_path = NULL
             WHERE slice_id = ?1 AND state IN ('importing', 'review')",
            [slice_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy for slice {slice_id} changed while its import was reset"
            )));
        }
        transaction.commit()?;
        Ok(())
    }

    fn import_legacy_worker_copy(&mut self, source: &LegacyWorkerSource) -> Result<Option<i64>> {
        let claim = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current: (String, Option<String>) = claim.query_row(
            "SELECT l.state, s.worker_copy
             FROM legacy_worker_copy_sources l
             JOIN slices s ON s.id = l.slice_id
             WHERE l.slice_id = ?1 AND s.run_id = ?2",
            params![source.slice_id, source.run_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        if current.0 != "pending" || current.1.is_some() {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy for slice {} is not ready for an owned import",
                source.slice_id
            )));
        }
        let mut reservation = insert_owned_claim(
            &claim,
            &self.temp_parent,
            "legacy-worker-import",
            Some(source.run_id),
            Some(source.slice_id),
            None,
        )?;
        let changed = claim.execute(
            "UPDATE legacy_worker_copy_sources SET state = 'importing'
             WHERE slice_id = ?1 AND state = 'pending'",
            [source.slice_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy for slice {} changed before its import claim committed",
                source.slice_id
            )));
        }
        claim.commit()?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_CLAIM");

        if let Err(error) = self.prepare_owned_reservation(&mut reservation) {
            self.review_failed_legacy_import(source, &reservation, error.to_string())?;
            return Ok(None);
        }
        let copied = self.copy_stable_legacy_worker(source, &reservation);
        if let Err(message) = copied {
            self.review_failed_legacy_import(source, &reservation, message)?;
            return Ok(None);
        }
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_COPY");

        let stored_path = self.worker_copy_storage_path(&reservation);
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let claim_matches: bool = transaction.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM operation_claims
                WHERE id = ?1 AND kind = 'legacy-worker-import'
                  AND slice_id = ?2 AND temporary_path = ?3 AND ownership_nonce = ?4
             )",
            params![
                reservation.operation_id,
                source.slice_id,
                reservation.relative_container,
                reservation.nonce
            ],
            |row| row.get(0),
        )?;
        if !claim_matches {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy import {} changed before finalization",
                reservation.operation_id
            )));
        }
        let slice_changed = transaction.execute(
            "UPDATE slices SET worker_copy = ?1
             WHERE id = ?2 AND run_id = ?3 AND worker_copy IS NULL",
            params![stored_path, source.slice_id, source.run_id],
        )?;
        let source_changed = transaction.execute(
            "UPDATE legacy_worker_copy_sources
             SET state = 'imported', imported_path = ?1
             WHERE slice_id = ?2 AND state = 'importing'
               AND absolute_path = ?3",
            params![stored_path, source.slice_id, source.absolute_path],
        )?;
        if slice_changed != 1 || source_changed != 1 {
            return Err(Error::Invalid(format!(
                "legacy Worker Copy for slice {} changed before import finalization",
                source.slice_id
            )));
        }
        transaction.execute(
            "DELETE FROM operation_claims WHERE id = ?1",
            [reservation.operation_id],
        )?;
        transaction.execute(
            "UPDATE review_events
             SET state = 'resolved', resolved_at = ?1
             WHERE slice_id = ?2 AND kind = 'legacy-worker-import' AND state = 'open'",
            params![now()?, source.slice_id],
        )?;
        transaction.commit()?;
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_LEGACY_IMPORT_FINALIZE",
        );
        Ok(Some(source.slice_id))
    }

    fn copy_stable_legacy_worker(
        &self,
        source: &LegacyWorkerSource,
        reservation: &OwnedReservation,
    ) -> std::result::Result<(), String> {
        let source_path = PathBuf::from(&source.absolute_path);
        if !source_path.is_absolute() {
            return Err("legacy Worker Copy source is not an absolute path".to_owned());
        }
        let metadata = fs::symlink_metadata(&source_path)
            .map_err(|error| format!("legacy Worker Copy source is unavailable: {error}"))?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err("legacy Worker Copy source is not a real directory".to_owned());
        }
        let source_path = source_path
            .canonicalize()
            .map_err(|error| format!("legacy Worker Copy source cannot be resolved: {error}"))?;
        let before = scan_repository(&source_path).map_err(copy_problem_message)?;
        let copied =
            copy_repository(&source_path, &reservation.repository).map_err(copy_problem_message)?;
        let after = scan_repository(&source_path).map_err(copy_problem_message)?;
        let destination = scan_repository(&reservation.repository).map_err(copy_problem_message)?;
        if before != copied.source_entries || before != after {
            return Err(
                "legacy Worker Copy changed while its owned import was being captured".to_owned(),
            );
        }
        if destination != copied.copied_entries {
            return Err(
                "owned legacy Worker Copy does not match the verified copied manifest".to_owned(),
            );
        }
        Ok(())
    }

    fn review_failed_legacy_import(
        &mut self,
        source: &LegacyWorkerSource,
        reservation: &OwnedReservation,
        message: String,
    ) -> Result<()> {
        let cleanup = self.cleanup_owned_reservation(reservation)?;
        let delete_claim = cleanup != OwnedCleanup::Ambiguous;
        self.ensure_legacy_import_review(
            source,
            Some(reservation.operation_id),
            &message,
            json!({
                "source": source.absolute_path,
                "operation_id": reservation.operation_id,
                "relative_path": reservation.relative_container,
                "owned_cleanup": format!("{cleanup:?}"),
            }),
            delete_claim,
        )?;
        Ok(())
    }

    fn ensure_legacy_import_review(
        &mut self,
        source: &LegacyWorkerSource,
        operation_id: Option<i64>,
        message: &str,
        details: serde_json::Value,
        delete_claim: bool,
    ) -> Result<i64> {
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        if delete_claim {
            if let Some(operation_id) = operation_id {
                transaction.execute(
                    "DELETE FROM operation_claims
                     WHERE id = ?1 AND kind = 'legacy-worker-import' AND slice_id = ?2",
                    params![operation_id, source.slice_id],
                )?;
            }
        }
        transaction.execute(
            "UPDATE legacy_worker_copy_sources SET state = 'review'
             WHERE slice_id = ?1 AND state <> 'imported'",
            [source.slice_id],
        )?;
        let existing: Option<i64> = transaction
            .query_row(
                "SELECT id FROM review_events
                 WHERE slice_id = ?1 AND kind = 'legacy-worker-import' AND state = 'open'
                 ORDER BY id LIMIT 1",
                [source.slice_id],
                |row| row.get(0),
            )
            .optional()?;
        let event_id = if let Some(event_id) = existing {
            transaction.execute(
                "UPDATE review_events SET message = ?1, details = ?2 WHERE id = ?3",
                params![message, serde_json::to_string(&details)?, event_id],
            )?;
            event_id
        } else {
            create_review_event(
                &transaction,
                source.run_id,
                Some(source.slice_id),
                None,
                "legacy-worker-import",
                message,
                details,
            )?
        };
        transaction.commit()?;
        Ok(event_id)
    }

    fn open_legacy_import_review(&self, slice_id: i64) -> Result<Option<i64>> {
        self.connection
            .query_row(
                "SELECT id FROM review_events
                 WHERE slice_id = ?1 AND kind = 'legacy-worker-import' AND state = 'open'
                 ORDER BY id LIMIT 1",
                [slice_id],
                |row| row.get(0),
            )
            .optional()
            .map_err(Into::into)
    }
}

fn copy_problem_message(problem: CopyProblem) -> String {
    match problem {
        CopyProblem::ExternalSymlink { path, target } => {
            format!("legacy Worker Copy contains unsafe symbolic link {path:?}: {target}")
        }
        CopyProblem::Tool(error) => error.to_string(),
    }
}

fn validate_owned_relative_path(path: &Path) -> Result<()> {
    if path.as_os_str().is_empty() || path.is_absolute() {
        return Err(Error::Invalid(format!(
            "owned runtime path {} must be relative",
            path.display()
        )));
    }
    if !path
        .components()
        .all(|component| matches!(component, Component::Normal(_)))
    {
        return Err(Error::Invalid(format!(
            "owned runtime path {} contains an unsafe component",
            path.display()
        )));
    }
    Ok(())
}

pub(super) fn parse_claim_container(relative: &str) -> Result<(i64, &str)> {
    let suffix = relative.strip_prefix("claim-").ok_or_else(|| {
        Error::Invalid(format!(
            "owned reservation {relative:?} has no claim prefix"
        ))
    })?;
    let (operation, nonce) = suffix.split_once('-').ok_or_else(|| {
        Error::Invalid(format!(
            "owned reservation {relative:?} has no ownership nonce"
        ))
    })?;
    let operation_id = operation.parse::<i64>().map_err(|_| {
        Error::Invalid(format!(
            "owned reservation {relative:?} has an invalid operation ID"
        ))
    })?;
    validate_hex_identifier("ownership nonce", nonce, 64)?;
    Ok((operation_id, nonce))
}

pub(super) fn entry_matches(
    actual: Option<&Entry>,
    expected_kind: Option<&EntryKind>,
    expected_mode: Option<u32>,
    expected_hash: Option<&str>,
) -> bool {
    match (actual, expected_kind) {
        (None, None) => true,
        (Some(actual), Some(kind)) => {
            &actual.kind == kind
                && Some(actual.mode) == expected_mode
                && Some(actual.hash.as_str()) == expected_hash
        }
        _ => false,
    }
}

pub(super) fn inspect_entry(root: &Path, relative: &str) -> Result<Option<Entry>> {
    let relative_path = Path::new(relative);
    validate_relative_path(relative_path)?;
    reject_symlink_ancestors(root, relative_path)?;
    let path = root.join(relative_path);
    let metadata = match fs::symlink_metadata(&path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error.into()),
    };
    let (kind, content, hash) = if metadata.file_type().is_symlink() {
        let target = fs::read_link(&path)?;
        let content = path_bytes(&target);
        (
            EntryKind::Symlink,
            Some(content.clone()),
            hash_bytes(&content),
        )
    } else if metadata.is_file() {
        let content = fs::read(&path)?;
        (EntryKind::File, Some(content.clone()), hash_bytes(&content))
    } else if metadata.is_dir() {
        (EntryKind::Directory, None, hash_bytes(b"directory"))
    } else {
        return Err(Error::Invalid(format!(
            "unsupported filesystem entry {}",
            path.display()
        )));
    };
    Ok(Some(Entry {
        path: relative.to_owned(),
        kind,
        mode: file_mode(&metadata),
        hash,
        content,
    }))
}

pub(super) fn apply_entries(root: &Path, entries: &[ProposalEntry]) -> Result<()> {
    apply_entries_with_observer(root, entries, |_| {})
}

pub(super) fn apply_entries_with_observer(
    root: &Path,
    entries: &[ProposalEntry],
    mut after_write: impl FnMut(usize),
) -> Result<()> {
    if let Some(path) = unsafe_ancestor(root, entries)? {
        return Err(Error::Invalid(format!(
            "refusing to apply through unsafe ancestor of {path:?}"
        )));
    }
    for entry in entries {
        validate_relative_path(Path::new(&entry.path))?;
        if let (Some(content), Some(expected_hash)) =
            (entry.new_content.as_deref(), entry.new_hash.as_deref())
        {
            if hash_bytes(content) != expected_hash {
                return Err(Error::Invalid(format!(
                    "stored content for {:?} does not match its proposal hash",
                    entry.path
                )));
            }
        }
    }

    let mut removals = entries
        .iter()
        .filter(|entry| {
            entry.base_kind.is_some()
                && (entry.new_kind.is_none() || entry.new_kind != entry.base_kind)
        })
        .collect::<Vec<_>>();
    removals.sort_by_key(|entry| std::cmp::Reverse(path_depth(&entry.path)));
    let mut write_count = 0;
    for entry in removals {
        remove_existing(&root.join(&entry.path), false)?;
        write_count += 1;
        after_write(write_count);
    }

    let mut directories = entries
        .iter()
        .filter(|entry| entry.new_kind == Some(EntryKind::Directory))
        .collect::<Vec<_>>();
    directories.sort_by_key(|entry| path_depth(&entry.path));
    for entry in &directories {
        let path = root.join(&entry.path);
        match fs::symlink_metadata(&path) {
            Ok(metadata) if metadata.is_dir() && !metadata.file_type().is_symlink() => {}
            Ok(_) => {
                remove_existing(&path, false)?;
                fs::create_dir(&path)?;
                write_count += 1;
                after_write(write_count);
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                if let Some(parent) = path.parent() {
                    fs::create_dir_all(parent)?;
                }
                fs::create_dir(&path)?;
                write_count += 1;
                after_write(write_count);
            }
            Err(error) => return Err(error.into()),
        }
    }

    for entry in entries
        .iter()
        .filter(|entry| matches!(entry.new_kind, Some(EntryKind::File | EntryKind::Symlink)))
    {
        let path = root.join(&entry.path);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        match entry.new_kind {
            Some(EntryKind::File) => {
                let content = entry.new_content.as_deref().ok_or_else(|| {
                    Error::Invalid(format!("proposal file {:?} has no content", entry.path))
                })?;
                replace_regular_file(
                    &path,
                    content,
                    entry.new_mode.ok_or_else(|| {
                        Error::Invalid(format!("proposal file {:?} has no mode", entry.path))
                    })?,
                )?;
                write_count += 1;
                after_write(write_count);
            }
            Some(EntryKind::Symlink) => {
                let target = entry.new_content.as_deref().ok_or_else(|| {
                    Error::Invalid(format!("proposal link {:?} has no target", entry.path))
                })?;
                replace_symlink(&path, target)?;
                write_count += 1;
                after_write(write_count);
            }
            _ => unreachable!("iterator filters file and symbolic link entries"),
        }
    }

    for entry in directories.into_iter().rev() {
        let mode = entry.new_mode.ok_or_else(|| {
            Error::Invalid(format!("proposal directory {:?} has no mode", entry.path))
        })?;
        set_mode(&root.join(&entry.path), mode)?;
        write_count += 1;
        after_write(write_count);
    }
    Ok(())
}

pub(super) fn verify_applied_entries(root: &Path, entries: &[ProposalEntry]) -> Result<()> {
    for entry in entries {
        let actual = inspect_entry(root, &entry.path)?;
        if !entry_matches(
            actual.as_ref(),
            entry.new_kind.as_ref(),
            entry.new_mode,
            entry.new_hash.as_deref(),
        ) {
            return Err(Error::Invalid(format!(
                "post-write verification failed for {:?}; recovery remains pending",
                entry.path
            )));
        }
    }
    Ok(())
}

pub(super) fn test_crash_after_main_write(write_count: usize) {
    if cfg!(debug_assertions)
        && std::env::var("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_MAIN_WRITE")
            .ok()
            .and_then(|value| value.parse::<usize>().ok())
            == Some(write_count)
    {
        std::process::abort();
    }
}

pub(super) fn test_crash_after_apply_claim() {
    if cfg!(debug_assertions)
        && std::env::var_os("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_APPLY_CLAIM").is_some()
    {
        std::process::abort();
    }
}

pub(super) fn test_crash_if_requested(variable: &str) {
    if cfg!(debug_assertions) && std::env::var_os(variable).is_some() {
        std::process::abort();
    }
}

pub(super) fn test_pause_if_requested(variable: &str) -> Result<()> {
    if !cfg!(debug_assertions) {
        return Ok(());
    }
    let Some(directory) = std::env::var_os(variable).map(PathBuf::from) else {
        return Ok(());
    };
    fs::create_dir_all(&directory)?;
    let ready = directory.join("ready");
    let proceed = directory.join("continue");
    write_new_file(&ready, b"ready", 0o600)?;
    for _ in 0..2_000 {
        if proceed.exists() {
            return Ok(());
        }
        std::thread::sleep(std::time::Duration::from_millis(5));
    }
    Err(Error::Invalid(format!(
        "test pause {variable} timed out waiting for {}",
        proceed.display()
    )))
}

pub(super) fn restore_entries(root: &Path, originals: &[ProposalEntry]) -> Result<()> {
    // Remove a changed ancestor that is currently a link or file before
    // inspecting any descendant. This prevents restoration from following an
    // alias introduced between the interrupted write and recovery.
    let mut changed_ancestors = originals
        .iter()
        .filter(|entry| entry.new_kind == Some(EntryKind::Directory))
        .collect::<Vec<_>>();
    changed_ancestors.sort_by_key(|entry| path_depth(&entry.path));
    for entry in changed_ancestors {
        let path = root.join(&entry.path);
        let metadata = match fs::symlink_metadata(&path) {
            Ok(metadata) => Some(metadata),
            Err(error) if error.kind() == io::ErrorKind::NotFound => None,
            Err(error) => return Err(error.into()),
        };
        if metadata
            .as_ref()
            .is_some_and(|metadata| metadata.file_type().is_symlink() || !metadata.is_dir())
        {
            remove_existing(&path, false)?;
        } else if metadata.as_ref().is_some_and(|metadata| metadata.is_dir()) {
            // Recovery must be able to inspect and restore descendants even
            // when the interrupted proposal made their directory
            // non-traversable. The exact original mode is restored last.
            set_mode(&path, 0o700)?;
        }
    }
    let mut targets = originals.iter().collect::<Vec<_>>();
    targets.sort_by_key(|entry| std::cmp::Reverse(path_depth(&entry.path)));
    for entry in targets {
        let path = root.join(&entry.path);
        let current = inspect_entry(root, &entry.path)?;
        match (
            &entry.new_kind,
            current.as_ref().map(|current| &current.kind),
        ) {
            (Some(EntryKind::Directory), Some(EntryKind::Directory)) => {
                // A mode-only directory change is restored in place. Its
                // descendants are separate recovery entries and must never be
                // deleted as an incidental consequence of restoring the mode.
            }
            (Some(EntryKind::Directory), _) => {
                remove_existing(&path, false)?;
            }
            _ => remove_existing(&path, false)?,
        }
    }
    apply_entries(root, originals)
}

pub(super) fn reject_symlink_ancestors(root: &Path, relative: &Path) -> Result<()> {
    let mut ancestor = PathBuf::new();
    let components = relative.components().collect::<Vec<_>>();
    for component in components.iter().take(components.len().saturating_sub(1)) {
        ancestor.push(component.as_os_str());
        match fs::symlink_metadata(root.join(&ancestor)) {
            Ok(metadata) if metadata.file_type().is_symlink() => {
                return Err(Error::Invalid(format!(
                    "path {} has symbolic-link ancestor {}",
                    relative.display(),
                    ancestor.display()
                )));
            }
            Ok(_) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => break,
            Err(error) => return Err(error.into()),
        }
    }
    Ok(())
}

pub(super) fn unsafe_ancestor(root: &Path, entries: &[ProposalEntry]) -> Result<Option<String>> {
    let proposed_kinds = entries
        .iter()
        .map(|entry| (entry.path.as_str(), entry.new_kind.as_ref()))
        .collect::<BTreeMap<_, _>>();
    let proposed_directories = entries
        .iter()
        .filter(|entry| entry.new_kind == Some(EntryKind::Directory))
        .map(|entry| entry.path.as_str())
        .collect::<BTreeSet<_>>();
    for entry in entries {
        let relative = Path::new(&entry.path);
        let components = relative.components().collect::<Vec<_>>();
        let mut ancestor = PathBuf::new();
        for component in components.iter().take(components.len().saturating_sub(1)) {
            ancestor.push(component.as_os_str());
            let ancestor_text = path_to_relative_string(&ancestor)?;
            let proposed_non_directory = proposed_kinds
                .get(ancestor_text.as_str())
                .is_some_and(|kind| *kind != Some(&EntryKind::Directory));
            match fs::symlink_metadata(root.join(&ancestor)) {
                Ok(metadata) if metadata.file_type().is_symlink() => {
                    return Ok(Some(entry.path.clone()));
                }
                Ok(metadata) if !metadata.is_dir() => {
                    if !proposed_directories.contains(ancestor_text.as_str()) {
                        return Ok(Some(entry.path.clone()));
                    }
                }
                Ok(_) => {}
                Err(error) if error.kind() == io::ErrorKind::NotFound => {
                    if !proposed_directories.contains(ancestor_text.as_str()) {
                        return Ok(Some(entry.path.clone()));
                    }
                }
                Err(error) => return Err(error.into()),
            }
            // Replacing or deleting a directory necessarily includes deletion
            // entries for its existing descendants. Those deletions are safe:
            // apply_entries removes the deepest paths first. A proposal must
            // still never create or retain a descendant below an ancestor
            // that will no longer be a directory.
            if proposed_non_directory && entry.new_kind.is_some() {
                return Ok(Some(entry.path.clone()));
            }
        }
    }
    Ok(None)
}

pub(super) fn remove_existing(path: &Path, recursive_directory: bool) -> Result<()> {
    let metadata = match fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error.into()),
    };
    if metadata.is_dir() && !metadata.file_type().is_symlink() {
        if recursive_directory {
            fs::remove_dir_all(path)?;
        } else {
            fs::remove_dir(path)?;
        }
    } else {
        fs::remove_file(path)?;
    }
    Ok(())
}

pub(super) fn replace_regular_file(path: &Path, content: &[u8], mode: u32) -> Result<()> {
    remove_existing(path, false)?;
    write_new_file(path, content, mode)?;
    sync_parent(path)
}

pub(super) fn replace_symlink(path: &Path, target: &[u8]) -> Result<()> {
    remove_existing(path, false)?;
    create_symlink(path, target)?;
    sync_parent(path)
}

pub(super) fn sync_parent(path: &Path) -> Result<()> {
    if let Some(parent) = path.parent() {
        File::open(parent)?.sync_all()?;
    }
    Ok(())
}

pub(super) fn path_depth(path: &str) -> usize {
    Path::new(path).components().count()
}

pub(super) fn make_tree_removable(path: &Path) -> Result<()> {
    let metadata = match fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error.into()),
    };
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Ok(());
    }
    set_mode(path, 0o700)?;
    for entry in fs::read_dir(path)? {
        make_tree_removable(&entry?.path())?;
    }
    Ok(())
}

#[derive(Debug)]
pub(super) enum CopyProblem {
    ExternalSymlink { path: String, target: String },
    Tool(Error),
}

pub(super) struct CopySnapshot {
    pub(super) source_entries: Vec<Entry>,
    pub(super) copied_entries: Vec<Entry>,
}

impl From<io::Error> for CopyProblem {
    fn from(value: io::Error) -> Self {
        Self::Tool(Error::Io(value))
    }
}

pub(super) fn copy_repository(
    source: &Path,
    destination: &Path,
) -> std::result::Result<CopySnapshot, CopyProblem> {
    let entries = scan_repository(source)?;
    let mut copied_entries = Vec::with_capacity(entries.len());
    for entry in &entries {
        let target = destination.join(&entry.path);
        let mut copied_entry = entry.clone();
        match entry.kind {
            EntryKind::Directory => {
                fs::create_dir_all(&target)?;
            }
            EntryKind::File => {
                if let Some(parent) = target.parent() {
                    fs::create_dir_all(parent)?;
                }
                let content = entry.content.as_deref().ok_or_else(|| {
                    CopyProblem::Tool(Error::Invalid("scanned file has no content".to_owned()))
                })?;
                write_new_file(&target, content, entry.mode)?;
            }
            EntryKind::Symlink => {
                if let Some(parent) = target.parent() {
                    fs::create_dir_all(parent)?;
                }
                let content = entry.content.as_deref().ok_or_else(|| {
                    CopyProblem::Tool(Error::Invalid("scanned link has no target".to_owned()))
                })?;
                let copied_target = rewrite_absolute_link(source, destination, content)
                    .map_err(CopyProblem::Tool)?;
                create_symlink(&target, &copied_target)?;
                copied_entry.hash = hash_bytes(&copied_target);
                copied_entry.content = Some(copied_target);
            }
        }
        copied_entries.push(copied_entry);
    }
    for entry in entries
        .iter()
        .filter(|entry| entry.kind == EntryKind::Directory)
        .rev()
    {
        set_mode(&destination.join(&entry.path), entry.mode)?;
    }
    Ok(CopySnapshot {
        source_entries: entries,
        copied_entries,
    })
}

pub(super) fn scan_repository(root: &Path) -> std::result::Result<Vec<Entry>, CopyProblem> {
    let root = root.canonicalize()?;
    let mut entries = Vec::new();
    scan_directory(&root, &root, Path::new(""), &mut entries)?;
    entries.sort_by(|left, right| left.path.cmp(&right.path));
    Ok(entries)
}

pub(super) fn scan_directory(
    root: &Path,
    directory: &Path,
    relative: &Path,
    entries: &mut Vec<Entry>,
) -> std::result::Result<(), CopyProblem> {
    let mut children = fs::read_dir(directory)?.collect::<std::result::Result<Vec<_>, _>>()?;
    children.sort_by_key(|entry| entry.file_name());
    for child in children {
        let name = child.file_name();
        let child_relative = relative.join(&name);
        if is_excluded(&child_relative) {
            continue;
        }
        let child_path = child.path();
        let metadata = fs::symlink_metadata(&child_path)?;
        let relative_string =
            path_to_relative_string(&child_relative).map_err(CopyProblem::Tool)?;
        if metadata.file_type().is_symlink() {
            let link_target = fs::read_link(&child_path)?;
            let resolved = match resolve_link_target(root, &child_path, &link_target) {
                Ok(resolved) => resolved,
                Err(Error::Io(error)) if error.kind() == io::ErrorKind::NotFound => {
                    return Err(CopyProblem::ExternalSymlink {
                        path: relative_string,
                        target: format!("{} (broken symbolic link)", link_target.display()),
                    });
                }
                Err(error) => return Err(CopyProblem::Tool(error)),
            };
            if !resolved.starts_with(root) {
                return Err(CopyProblem::ExternalSymlink {
                    path: relative_string,
                    target: resolved.to_string_lossy().into_owned(),
                });
            }
            let resolved_relative = resolved.strip_prefix(root).map_err(|_| {
                CopyProblem::Tool(Error::Invalid(
                    "internal symbolic link prefix changed unexpectedly".to_owned(),
                ))
            })?;
            if resolved_relative.as_os_str().is_empty() || is_excluded(resolved_relative) {
                return Err(CopyProblem::ExternalSymlink {
                    path: relative_string,
                    target: format!(
                        "{} (target is excluded from Worker Copies)",
                        resolved.display()
                    ),
                });
            }
            let bytes = path_bytes(&link_target);
            entries.push(Entry {
                path: relative_string,
                kind: EntryKind::Symlink,
                mode: file_mode(&metadata),
                hash: hash_bytes(&bytes),
                content: Some(bytes),
            });
        } else if metadata.is_dir() {
            entries.push(Entry {
                path: relative_string,
                kind: EntryKind::Directory,
                mode: file_mode(&metadata),
                hash: hash_bytes(b"directory"),
                content: None,
            });
            scan_directory(root, &child_path, &child_relative, entries)?;
        } else if metadata.is_file() {
            let content = fs::read(&child_path)?;
            entries.push(Entry {
                path: relative_string,
                kind: EntryKind::File,
                mode: file_mode(&metadata),
                hash: hash_bytes(&content),
                content: Some(content),
            });
        } else {
            return Err(CopyProblem::Tool(Error::Invalid(format!(
                "unsupported filesystem entry {}",
                child_path.display()
            ))));
        }
    }
    Ok(())
}

pub(super) fn is_excluded(relative: &Path) -> bool {
    relative.components().any(|component| {
        let value = component.as_os_str();
        value == ".git" || value == "target" || value == RUNTIME_DIRECTORY
    })
}

pub(super) fn path_to_relative_string(path: &Path) -> Result<String> {
    validate_relative_path(path)?;
    path.to_str()
        .map(ToOwned::to_owned)
        .ok_or_else(|| Error::Invalid(format!("path {} is not valid UTF-8", path.display())))
}

pub(super) fn validate_relative_path(path: &Path) -> Result<()> {
    if path.as_os_str().is_empty() || path.is_absolute() {
        return Err(Error::Invalid(format!(
            "path {} must be a non-empty repository-relative path",
            path.display()
        )));
    }
    for component in path.components() {
        if !matches!(component, Component::Normal(_)) {
            return Err(Error::Invalid(format!(
                "path {} contains an unsafe component",
                path.display()
            )));
        }
    }
    if is_excluded(path) {
        return Err(Error::Invalid(format!(
            "path {} is excluded from coordination",
            path.display()
        )));
    }
    Ok(())
}

pub(super) fn resolve_link_target(root: &Path, link: &Path, target: &Path) -> Result<PathBuf> {
    let candidate = if target.is_absolute() {
        target.to_path_buf()
    } else {
        link.parent()
            .ok_or_else(|| Error::Invalid("symbolic link has no parent".to_owned()))?
            .join(target)
    };
    let resolved = candidate.canonicalize()?;
    if resolved.is_absolute() {
        Ok(resolved)
    } else {
        Ok(root.join(resolved))
    }
}

#[cfg(unix)]
pub(super) fn rewrite_absolute_link(
    source: &Path,
    destination: &Path,
    target: &[u8],
) -> Result<Vec<u8>> {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    let target_path = Path::new(OsStr::from_bytes(target));
    if !target_path.is_absolute() {
        return Ok(target.to_vec());
    }
    let resolved = target_path.canonicalize()?;
    let canonical_source = source.canonicalize()?;
    let relative = resolved.strip_prefix(&canonical_source).map_err(|_| {
        Error::Invalid(format!(
            "absolute symbolic link target {} is outside the copied repository",
            target_path.display()
        ))
    })?;
    validate_relative_path(relative)?;
    Ok(path_bytes(&destination.join(relative)))
}

#[cfg(not(unix))]
pub(super) fn rewrite_absolute_link(
    _source: &Path,
    _destination: &Path,
    target: &[u8],
) -> Result<Vec<u8>> {
    Ok(target.to_vec())
}

#[cfg(unix)]
pub(super) fn path_bytes(path: &Path) -> Vec<u8> {
    use std::os::unix::ffi::OsStrExt;
    path.as_os_str().as_bytes().to_vec()
}

#[cfg(not(unix))]
pub(super) fn path_bytes(path: &Path) -> Vec<u8> {
    path.to_string_lossy().as_bytes().to_vec()
}

#[cfg(unix)]
pub(super) fn file_mode(metadata: &fs::Metadata) -> u32 {
    use std::os::unix::fs::PermissionsExt;
    metadata.permissions().mode()
}

#[cfg(not(unix))]
pub(super) fn file_mode(metadata: &fs::Metadata) -> u32 {
    if metadata.permissions().readonly() {
        0o444
    } else {
        0o666
    }
}

pub(super) fn create_private_directory_atomic(path: &Path) -> io::Result<()> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;

        let mut builder = fs::DirBuilder::new();
        builder.mode(0o700);
        builder.create(path)?;
        verify_private_directory(path)
    }
    #[cfg(not(unix))]
    {
        fs::create_dir(path)?;
        if let Err(error) = set_mode(path, 0o700) {
            let _ = fs::remove_dir(path);
            return Err(error);
        }
        Ok(())
    }
}

fn verify_private_directory(path: &Path) -> io::Result<()> {
    let metadata = fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("{} is not a real directory", path.display()),
        ));
    }
    #[cfg(unix)]
    {
        if file_mode(&metadata) & 0o777 != 0o700 {
            set_mode(path, 0o700)?;
        }
        let verified = fs::symlink_metadata(path)?;
        if verified.file_type().is_symlink()
            || !verified.is_dir()
            || file_mode(&verified) & 0o777 != 0o700
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("{} could not be verified as mode 0700", path.display()),
            ));
        }
    }
    Ok(())
}

#[cfg(unix)]
pub(super) fn set_mode(path: &Path, mode: u32) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(mode))
}

#[cfg(not(unix))]
pub(super) fn set_mode(path: &Path, mode: u32) -> io::Result<()> {
    let mut permissions = fs::metadata(path)?.permissions();
    permissions.set_readonly(mode & 0o222 == 0);
    fs::set_permissions(path, permissions)
}

pub(super) fn write_new_file(path: &Path, content: &[u8], mode: u32) -> io::Result<()> {
    let mut options = OpenOptions::new();
    options.create_new(true).write(true);
    let mut file = options.open(path)?;
    file.write_all(content)?;
    file.sync_all()?;
    set_mode(path, mode)
}

#[cfg(unix)]
pub(super) fn create_symlink(path: &Path, target: &[u8]) -> io::Result<()> {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::fs::symlink;
    symlink(OsStr::from_bytes(target), path)
}

#[cfg(not(unix))]
pub(super) fn create_symlink(_path: &Path, _target: &[u8]) -> io::Result<()> {
    Err(io::Error::new(
        io::ErrorKind::Unsupported,
        "symbolic links are not supported by this build",
    ))
}

pub(super) fn proposal_changes(
    worker_base: &BTreeMap<String, Entry>,
    source_base: &BTreeMap<String, Entry>,
    current: &[Entry],
    worker_root: &Path,
    source_root: &Path,
) -> Result<Vec<ProposalEntry>> {
    let current = current
        .iter()
        .map(|entry| (entry.path.clone(), entry))
        .collect::<BTreeMap<_, _>>();
    let paths = worker_base
        .keys()
        .chain(current.keys())
        .cloned()
        .collect::<BTreeSet<_>>();
    let mut changes = Vec::new();
    for path in paths {
        let before = worker_base.get(&path);
        let after = current.get(&path).copied();
        let unchanged = match (before, after) {
            (Some(before), Some(after)) => {
                before.kind == after.kind && before.mode == after.mode && before.hash == after.hash
            }
            (None, None) => true,
            _ => false,
        };
        if !unchanged {
            let source_before = source_base.get(&path);
            let source_after = after
                .map(|entry| map_worker_entry_to_source(entry, worker_root, source_root))
                .transpose()?;
            changes.push(ProposalEntry {
                path,
                base_kind: source_before.map(|entry| entry.kind.clone()),
                base_mode: source_before.map(|entry| entry.mode),
                base_hash: source_before.map(|entry| entry.hash.clone()),
                new_kind: source_after.as_ref().map(|entry| entry.kind.clone()),
                new_mode: source_after.as_ref().map(|entry| entry.mode),
                new_hash: source_after.as_ref().map(|entry| entry.hash.clone()),
                new_content: source_after.and_then(|entry| entry.content),
            });
        }
    }
    Ok(changes)
}

#[cfg(unix)]
pub(super) fn map_worker_entry_to_source(
    entry: &Entry,
    worker_root: &Path,
    source_root: &Path,
) -> Result<Entry> {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    if entry.kind != EntryKind::Symlink {
        return Ok(entry.clone());
    }
    let content = entry
        .content
        .as_deref()
        .ok_or_else(|| Error::Invalid("Worker symbolic link has no target".to_owned()))?;
    let target = Path::new(OsStr::from_bytes(content));
    if !target.is_absolute() {
        return Ok(entry.clone());
    }
    let resolved = target.canonicalize()?;
    let canonical_worker_root = worker_root.canonicalize()?;
    let relative = resolved.strip_prefix(&canonical_worker_root).map_err(|_| {
        Error::Invalid(format!(
            "Worker symbolic link target {} is outside its Worker Copy",
            target.display()
        ))
    })?;
    validate_relative_path(relative)?;
    let source_target = path_bytes(&source_root.canonicalize()?.join(relative));
    let mut mapped = entry.clone();
    mapped.hash = hash_bytes(&source_target);
    mapped.content = Some(source_target);
    Ok(mapped)
}

#[cfg(not(unix))]
pub(super) fn map_worker_entry_to_source(
    entry: &Entry,
    _worker_root: &Path,
    _source_root: &Path,
) -> Result<Entry> {
    Ok(entry.clone())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Barrier};
    use std::thread;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn owned_test_repository(name: &str) -> PathBuf {
        let root = std::env::temp_dir().join(format!(
            "implementation-coordinator-owned-{name}-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&root).unwrap();
        root
    }

    fn insert_test_reservation(coordinator: &mut Coordinator, kind: &str) -> OwnedReservation {
        let transaction = coordinator
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .unwrap();
        let reservation = insert_owned_claim(
            &transaction,
            &coordinator.temp_parent,
            kind,
            None,
            None,
            None,
        )
        .unwrap();
        transaction.commit().unwrap();
        reservation
    }

    fn remove_owned_test_repository(root: PathBuf, temp_parent: PathBuf) {
        if temp_parent.exists() {
            assert!(
                fs::read_dir(&temp_parent).unwrap().next().is_none(),
                "owned test left a claim container in {}",
                temp_parent.display()
            );
            fs::remove_dir(&temp_parent).unwrap();
        }
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn forced_owned_collision_rotates_the_durable_claim_without_touching_collision() {
        let root = owned_test_repository("collision");
        let mut coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        let mut reservation = insert_test_reservation(&mut coordinator, "worker-copy");
        let collided = reservation.container.clone();
        ensure_database_temp_parent(&coordinator.temp_parent).unwrap();
        create_private_directory_atomic(&collided).unwrap();
        fs::write(collided.join("unowned-sentinel"), b"do not modify").unwrap();

        coordinator
            .prepare_owned_reservation(&mut reservation)
            .unwrap();

        assert_ne!(reservation.container, collided);
        assert_eq!(
            fs::read(collided.join("unowned-sentinel")).unwrap(),
            b"do not modify"
        );
        let stored: (String, String) = coordinator
            .connection
            .query_row(
                "SELECT temporary_path, ownership_nonce
                 FROM operation_claims WHERE id = ?1",
                [reservation.operation_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .unwrap();
        assert_eq!(
            stored,
            (
                reservation.relative_container.clone(),
                reservation.nonce.clone()
            )
        );
        #[cfg(unix)]
        {
            assert_eq!(
                file_mode(&fs::metadata(&reservation.container).unwrap()) & 0o777,
                0o700
            );
            assert_eq!(
                file_mode(&fs::metadata(&reservation.repository).unwrap()) & 0o777,
                0o700
            );
        }

        assert_eq!(
            coordinator.cleanup_owned_reservation(&reservation).unwrap(),
            OwnedCleanup::Removed
        );
        coordinator
            .connection
            .execute(
                "DELETE FROM operation_claims WHERE id = ?1",
                [reservation.operation_id],
            )
            .unwrap();
        fs::remove_file(collided.join("unowned-sentinel")).unwrap();
        fs::remove_dir(collided).unwrap();
        drop(coordinator);
        remove_owned_test_repository(root, temp_parent);
    }

    #[test]
    fn worker_copy_resolution_requires_the_exact_private_owned_container() {
        let root = owned_test_repository("resolver");
        fs::write(root.join("source.txt"), b"source").unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        let mut reservation = insert_test_reservation(&mut coordinator, "worker-copy");
        coordinator
            .prepare_owned_reservation(&mut reservation)
            .unwrap();
        fs::write(reservation.repository.join("source.txt"), b"source").unwrap();
        let stored = coordinator.worker_copy_storage_path(&reservation);
        assert_eq!(
            coordinator.resolve_worker_copy(&stored).unwrap(),
            reservation.repository
        );
        let entries = scan_repository(&reservation.repository).unwrap();
        assert!(entries.iter().all(|entry| entry.path != OWNERSHIP_MARKER));

        let marker = reservation.container.join(OWNERSHIP_MARKER);
        fs::remove_file(&marker).unwrap();
        assert!(coordinator.resolve_worker_copy(&stored).is_err());
        fs::write(&marker, b"wrong-owner").unwrap();
        assert!(coordinator.resolve_worker_copy(&stored).is_err());
        fs::write(&marker, reservation.nonce.as_bytes()).unwrap();

        assert_eq!(
            coordinator.cleanup_owned_reservation(&reservation).unwrap(),
            OwnedCleanup::Removed
        );
        ensure_database_temp_parent(&coordinator.temp_parent).unwrap();
        create_private_directory_atomic(&reservation.container).unwrap();
        create_private_directory_atomic(&reservation.repository).unwrap();
        assert!(coordinator.resolve_worker_copy(&stored).is_err());
        assert_eq!(
            coordinator.cleanup_owned_reservation(&reservation).unwrap(),
            OwnedCleanup::Ambiguous
        );
        fs::remove_dir(&reservation.repository).unwrap();
        fs::remove_dir(&reservation.container).unwrap();
        coordinator
            .connection
            .execute(
                "DELETE FROM operation_claims WHERE id = ?1",
                [reservation.operation_id],
            )
            .unwrap();
        drop(coordinator);
        remove_owned_test_repository(root, temp_parent);
    }

    #[test]
    fn concurrent_owned_allocations_are_distinct_existing_private_directories() {
        let root = owned_test_repository("concurrent");
        let coordinator = Coordinator::open(&root).unwrap();
        let temp_parent = coordinator.temp_parent.clone();
        drop(coordinator);
        let barrier = Arc::new(Barrier::new(8));
        let root = Arc::new(root);
        let handles = (0..8)
            .map(|index| {
                let root = Arc::clone(&root);
                let barrier = Arc::clone(&barrier);
                thread::spawn(move || {
                    let mut coordinator = Coordinator::open(root.as_path()).unwrap();
                    let kind = if index % 2 == 0 {
                        "worker-copy"
                    } else {
                        "apply-validation"
                    };
                    barrier.wait();
                    let mut reservation = insert_test_reservation(&mut coordinator, kind);
                    coordinator
                        .prepare_owned_reservation(&mut reservation)
                        .unwrap();
                    (
                        reservation.operation_id,
                        reservation.relative_container,
                        reservation.nonce,
                    )
                })
            })
            .collect::<Vec<_>>();
        let reservations = handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect::<Vec<_>>();
        let names = reservations
            .iter()
            .map(|(_, relative, _)| relative)
            .collect::<BTreeSet<_>>();
        assert_eq!(names.len(), reservations.len());

        let coordinator = Coordinator::open(root.as_path()).unwrap();
        for (operation_id, relative, nonce) in reservations {
            let reservation = coordinator
                .reservation_from_parts(operation_id, &relative, &nonce)
                .unwrap();
            assert!(reservation.container.is_dir());
            assert!(reservation.repository.is_dir());
            #[cfg(unix)]
            assert_eq!(
                file_mode(&fs::metadata(&reservation.container).unwrap()) & 0o777,
                0o700
            );
            assert_eq!(
                coordinator.cleanup_owned_reservation(&reservation).unwrap(),
                OwnedCleanup::Removed
            );
            coordinator
                .connection
                .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])
                .unwrap();
        }
        drop(coordinator);
        let root = Arc::try_unwrap(root).unwrap();
        remove_owned_test_repository(root, temp_parent);
    }

    #[test]
    fn excluded_paths_are_detected_at_any_depth() {
        assert!(is_excluded(Path::new(".git/config")));
        assert!(is_excluded(Path::new("crate/target/output")));
        assert!(is_excluded(Path::new("nested/.implementation-skills/db")));
        assert!(!is_excluded(Path::new("implementation-skills/guide.md")));
    }
    #[test]
    fn proposal_cannot_create_a_child_below_its_own_symlink_ancestor() {
        let root = std::env::temp_dir().join(format!(
            "implementation-coordinator-ancestor-test-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir(&root).unwrap();
        let entries = vec![
            ProposalEntry {
                path: "link/child.rs".to_owned(),
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: Some(EntryKind::File),
                new_mode: Some(0o600),
                new_hash: Some(hash_bytes(b"child")),
                new_content: Some(b"child".to_vec()),
            },
            ProposalEntry {
                path: "link".to_owned(),
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: Some(EntryKind::Symlink),
                new_mode: Some(0o777),
                new_hash: Some(hash_bytes(b"target")),
                new_content: Some(b"target".to_vec()),
            },
        ];

        assert_eq!(
            unsafe_ancestor(&root, &entries).unwrap(),
            Some("link/child.rs".to_owned())
        );
        assert!(apply_entries(&root, &entries).is_err());
        assert!(!root.join("link").exists());
        fs::remove_dir(&root).unwrap();
    }

    #[test]
    fn proposal_cannot_create_a_child_below_a_deleted_ancestor() {
        let root = std::env::temp_dir().join(format!(
            "implementation-coordinator-deleted-ancestor-test-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir(&root).unwrap();
        fs::write(root.join("ancestor"), b"old").unwrap();
        let entries = vec![
            ProposalEntry {
                path: "ancestor/child.rs".to_owned(),
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: Some(EntryKind::File),
                new_mode: Some(0o600),
                new_hash: Some(hash_bytes(b"child")),
                new_content: Some(b"child".to_vec()),
            },
            ProposalEntry {
                path: "ancestor".to_owned(),
                base_kind: Some(EntryKind::File),
                base_mode: Some(0o600),
                base_hash: Some(hash_bytes(b"old")),
                new_kind: None,
                new_mode: None,
                new_hash: None,
                new_content: None,
            },
        ];

        assert_eq!(
            unsafe_ancestor(&root, &entries).unwrap(),
            Some("ancestor/child.rs".to_owned())
        );
        assert!(apply_entries(&root, &entries).is_err());
        assert_eq!(fs::read(root.join("ancestor")).unwrap(), b"old");
        fs::remove_dir_all(&root).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn absolute_links_are_rebased_from_their_canonical_target() {
        let base = std::env::temp_dir().join(format!(
            "implementation-coordinator-link-rebase-test-{}",
            std::process::id()
        ));
        let source = base.join("source");
        let destination = base.join("destination");
        let worker = base.join("worker");
        let main = base.join("main");
        let _ = fs::remove_dir_all(&base);
        for root in [&source, &destination, &worker, &main] {
            fs::create_dir_all(root.join("detour")).unwrap();
            fs::write(root.join("target.txt"), b"target").unwrap();
        }

        let raw_source_target = source.join("detour/../target.txt");
        let rewritten =
            rewrite_absolute_link(&source, &destination, &path_bytes(&raw_source_target)).unwrap();
        assert_eq!(rewritten, path_bytes(&destination.join("target.txt")));

        let raw_worker_target = worker.join("detour/../target.txt");
        let mapped = map_worker_entry_to_source(
            &Entry {
                path: "link".to_owned(),
                kind: EntryKind::Symlink,
                mode: 0o777,
                hash: hash_bytes(&path_bytes(&raw_worker_target)),
                content: Some(path_bytes(&raw_worker_target)),
            },
            &worker,
            &main,
        )
        .unwrap();
        assert_eq!(
            mapped.content.as_deref(),
            Some(path_bytes(&main.canonicalize().unwrap().join("target.txt")).as_slice())
        );
        fs::remove_dir_all(base).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn recovery_traverses_a_directory_made_non_traversable() {
        use std::os::unix::fs::PermissionsExt;

        let root = std::env::temp_dir().join(format!(
            "implementation-coordinator-mode-recovery-test-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("data")).unwrap();
        fs::write(root.join("data/value.bin"), b"changed").unwrap();
        fs::set_permissions(root.join("data"), fs::Permissions::from_mode(0o000)).unwrap();
        let originals = vec![
            ProposalEntry {
                path: "data".to_owned(),
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: Some(EntryKind::Directory),
                new_mode: Some(0o500),
                new_hash: Some(hash_bytes(b"directory")),
                new_content: None,
            },
            ProposalEntry {
                path: "data/value.bin".to_owned(),
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: Some(EntryKind::File),
                new_mode: Some(0o400),
                new_hash: Some(hash_bytes(b"original")),
                new_content: Some(b"original".to_vec()),
            },
        ];

        restore_entries(&root, &originals).unwrap();
        assert_eq!(fs::read(root.join("data/value.bin")).unwrap(), b"original");
        assert_eq!(
            fs::metadata(root.join("data"))
                .unwrap()
                .permissions()
                .mode()
                & 0o777,
            0o500
        );
        fs::set_permissions(root.join("data"), fs::Permissions::from_mode(0o700)).unwrap();
        fs::remove_dir_all(root).unwrap();
    }
}
