use crate::repository::{
    apply_entries, copy_repository, create_private_directory_atomic, file_mode,
    make_tree_removable, map_worker_entry_to_source, parse_claim_container, path_bytes,
    resolve_link_target, rewrite_absolute_link, scan_repository, secure_random_hex, sync_parent,
    validate_relative_path, write_new_file, OWNERSHIP_MARKER, REPOSITORY_CHILD,
};
use crate::{
    hash_bytes, update_hash_field, Coordinator, CopyProblem, Entry, EntryKind, Error,
    ProposalEntry, Result, WORKER_SNAPSHOT_HASH_VERSION,
};
use rusqlite::{params, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

pub(super) const SNAPSHOT_HASH_ALGORITHM: &str = "sha256:worker-snapshot-v1";
const SNAPSHOT_PARENT: &str = "proposal-snapshots";
const SNAPSHOT_STAGING_PREFIX: &str = ".staging-";

#[derive(Debug, Clone)]
pub(super) struct ProposalSnapshotReservation {
    pub(super) operation_id: i64,
    pub(super) nonce: String,
    pub(super) relative_container: String,
    pub(super) staging_container: PathBuf,
    pub(super) final_container: PathBuf,
    pub(super) staging_repository: PathBuf,
    pub(super) final_repository: PathBuf,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum SnapshotCleanup {
    Missing,
    Removed,
    Ambiguous,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct SnapshotEntry {
    pub(super) path: String,
    pub(super) kind: EntryKind,
    pub(super) mode: u32,
    pub(super) content_hash: String,
    pub(super) logical_link_target: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct RepositorySnapshot {
    pub(super) hash: String,
    pub(super) entries: Vec<SnapshotEntry>,
}

pub(super) fn scan_snapshot(root: &Path) -> std::result::Result<RepositorySnapshot, CopyProblem> {
    let entries = scan_repository(root)?;
    snapshot_from_entries(root, &entries).map_err(CopyProblem::Tool)
}

pub(super) fn snapshot_from_entries(root: &Path, entries: &[Entry]) -> Result<RepositorySnapshot> {
    let canonical_root = root.canonicalize()?;
    let mut snapshot_entries = entries
        .iter()
        .map(|entry| snapshot_entry(&canonical_root, entry))
        .collect::<Result<Vec<_>>>()?;
    snapshot_entries.sort_by(|left, right| left.path.cmp(&right.path));
    let mut paths = BTreeSet::new();
    for entry in &snapshot_entries {
        if !paths.insert(entry.path.as_str()) {
            return Err(Error::Invalid(format!(
                "snapshot contains duplicate path {:?}",
                entry.path
            )));
        }
    }
    let hash = hash_snapshot_entries(&snapshot_entries);
    Ok(RepositorySnapshot {
        hash,
        entries: snapshot_entries,
    })
}

fn snapshot_entry(root: &Path, entry: &Entry) -> Result<SnapshotEntry> {
    let (content_hash, logical_link_target) = match entry.kind {
        EntryKind::Symlink => {
            let target = entry.content.as_deref().ok_or_else(|| {
                Error::Invalid(format!(
                    "scanned symbolic link {:?} has no target",
                    entry.path
                ))
            })?;
            let identity = logical_link_identity(root, &entry.path, target)?;
            (hash_bytes(identity.as_bytes()), Some(identity))
        }
        EntryKind::File | EntryKind::Directory => (entry.hash.clone(), None),
    };
    Ok(SnapshotEntry {
        path: entry.path.clone(),
        kind: entry.kind.clone(),
        mode: entry.mode,
        content_hash,
        logical_link_target,
    })
}

fn logical_link_identity(root: &Path, link_path: &str, raw_target: &[u8]) -> Result<String> {
    let target_path = target_path(raw_target)?;
    if !target_path.is_absolute() {
        return Ok(format!("relative-hex:{}", crate::hex_bytes(raw_target)));
    }
    let link = root.join(link_path);
    let resolved = resolve_link_target(root, &link, &target_path)?;
    let relative = resolved.strip_prefix(root).map_err(|_| {
        Error::Invalid(format!(
            "absolute symbolic link {:?} resolves outside its repository",
            link_path
        ))
    })?;
    validate_relative_path(relative)?;
    let relative = String::from_utf8(path_bytes(relative)).map_err(|_| {
        Error::Invalid(format!(
            "absolute symbolic link {:?} resolves to a non-UTF-8 repository path",
            link_path
        ))
    })?;
    Ok(format!("repository-path:{relative}"))
}

#[cfg(unix)]
fn target_path(raw_target: &[u8]) -> Result<PathBuf> {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;

    Ok(PathBuf::from(OsStr::from_bytes(raw_target)))
}

#[cfg(not(unix))]
fn target_path(raw_target: &[u8]) -> Result<PathBuf> {
    let target = std::str::from_utf8(raw_target)
        .map_err(|_| Error::Invalid("symbolic link target is not valid UTF-8".to_owned()))?;
    Ok(PathBuf::from(target))
}

fn hash_snapshot_entries(entries: &[SnapshotEntry]) -> String {
    let mut digest = Sha256::new();
    digest.update(b"implementation-skills-worker-snapshot-v");
    digest.update(WORKER_SNAPSHOT_HASH_VERSION.as_bytes());
    digest.update(b"\0");
    for entry in entries {
        update_hash_field(&mut digest, entry.path.as_bytes());
        update_hash_field(&mut digest, entry.kind.name().as_bytes());
        update_hash_field(&mut digest, &entry.mode.to_le_bytes());
        update_hash_field(&mut digest, entry.content_hash.as_bytes());
        update_hash_field(
            &mut digest,
            entry
                .logical_link_target
                .as_deref()
                .unwrap_or("")
                .as_bytes(),
        );
    }
    format!("{:x}", digest.finalize())
}

pub(super) fn insert_proposal_snapshot_claim(
    transaction: &Transaction<'_>,
    runtime: &Path,
    run_id: i64,
    slice_id: i64,
    proposal_id: Option<i64>,
) -> Result<ProposalSnapshotReservation> {
    let nonce = secure_random_hex(32)?;
    transaction.execute(
        "INSERT INTO operation_claims(
            kind, run_id, slice_id, proposal_id, ownership_nonce, created_at
         ) VALUES ('proposal-snapshot', ?1, ?2, ?3, ?4, ?5)",
        params![run_id, slice_id, proposal_id, nonce, crate::storage::now()?],
    )?;
    let operation_id = transaction.last_insert_rowid();
    let relative_container = snapshot_relative_container(operation_id, &nonce);
    transaction.execute(
        "UPDATE operation_claims SET temporary_path = ?1 WHERE id = ?2",
        params![relative_container, operation_id],
    )?;
    proposal_snapshot_reservation(runtime, operation_id, &relative_container, &nonce)
}

pub(super) fn proposal_snapshot_reservation(
    runtime: &Path,
    operation_id: i64,
    relative_container: &str,
    nonce: &str,
) -> Result<ProposalSnapshotReservation> {
    crate::repository::validate_hex_identifier("snapshot ownership nonce", nonce, 64)?;
    let expected = snapshot_relative_container(operation_id, nonce);
    if relative_container != expected {
        return Err(Error::Invalid(format!(
            "proposal snapshot operation {operation_id} has inconsistent runtime path {relative_container:?}"
        )));
    }
    let relative = Path::new(relative_container);
    let components = relative.components().collect::<Vec<_>>();
    if components.len() != 2
        || components[0].as_os_str() != SNAPSHOT_PARENT
        || components[1]
            .as_os_str()
            .to_str()
            .and_then(|name| parse_claim_container(name).ok())
            != Some((operation_id, nonce))
    {
        return Err(Error::Invalid(format!(
            "proposal snapshot path {relative_container:?} is not a valid owned runtime child"
        )));
    }
    let final_container = runtime.join(relative);
    if final_container.parent() != Some(runtime.join(SNAPSHOT_PARENT).as_path()) {
        return Err(Error::Invalid(
            "proposal snapshot path escaped its runtime parent".to_owned(),
        ));
    }
    let container_name = final_container
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| Error::Invalid("proposal snapshot name is not UTF-8".to_owned()))?;
    let staging_container =
        final_container.with_file_name(format!("{SNAPSHOT_STAGING_PREFIX}{container_name}"));
    Ok(ProposalSnapshotReservation {
        operation_id,
        nonce: nonce.to_owned(),
        relative_container: relative_container.to_owned(),
        staging_repository: staging_container.join(REPOSITORY_CHILD),
        final_repository: final_container.join(REPOSITORY_CHILD),
        staging_container,
        final_container,
    })
}

pub(super) fn stored_proposal_snapshot_reservation(
    runtime: &Path,
    stored_repository: &str,
) -> Result<ProposalSnapshotReservation> {
    let relative = Path::new(stored_repository);
    let components = relative.components().collect::<Vec<_>>();
    if components.len() != 3
        || components[0].as_os_str() != SNAPSHOT_PARENT
        || components[2].as_os_str() != REPOSITORY_CHILD
    {
        return Err(Error::Invalid(format!(
            "stored Proposal Snapshot path {stored_repository:?} is not an exact runtime-relative repository child"
        )));
    }
    let container = relative.parent().ok_or_else(|| {
        Error::Invalid("stored Proposal Snapshot has no reservation container".to_owned())
    })?;
    let container_text = container
        .to_str()
        .ok_or_else(|| Error::Invalid("stored Proposal Snapshot path is not UTF-8".to_owned()))?;
    let name = components[1]
        .as_os_str()
        .to_str()
        .ok_or_else(|| Error::Invalid("Proposal Snapshot path is not UTF-8".to_owned()))?;
    let (operation_id, nonce) = parse_claim_container(name)?;
    proposal_snapshot_reservation(runtime, operation_id, container_text, nonce)
}

fn snapshot_relative_container(operation_id: i64, nonce: &str) -> String {
    format!("{SNAPSHOT_PARENT}/claim-{operation_id}-{nonce}")
}

impl Coordinator {
    pub(super) fn prepare_proposal_snapshot_reservation(
        &mut self,
        reservation: &mut ProposalSnapshotReservation,
    ) -> Result<()> {
        let parent = self.runtime.join(SNAPSHOT_PARENT);
        ensure_private_runtime_parent(&self.runtime, &parent)?;
        for _ in 0..100 {
            if reservation.final_container.exists() || reservation.staging_container.exists() {
                let nonce = secure_random_hex(32)?;
                let relative_container =
                    snapshot_relative_container(reservation.operation_id, &nonce);
                let transaction = self.connection.transaction()?;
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
                        "proposal snapshot operation {} changed while rotating a collided path",
                        reservation.operation_id
                    )));
                }
                transaction.commit()?;
                *reservation = proposal_snapshot_reservation(
                    &self.runtime,
                    reservation.operation_id,
                    &relative_container,
                    &nonce,
                )?;
                continue;
            }
            match create_private_directory_atomic(&reservation.staging_container) {
                Ok(()) => {
                    write_new_file(
                        &reservation.staging_container.join(OWNERSHIP_MARKER),
                        reservation.nonce.as_bytes(),
                        0o600,
                    )?;
                    create_private_directory_atomic(&reservation.staging_repository)?;
                    sync_parent(&reservation.staging_repository)?;
                    return Ok(());
                }
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error.into()),
            }
        }
        Err(Error::Invalid(format!(
            "could not allocate proposal snapshot operation {} after 100 collisions",
            reservation.operation_id
        )))
    }

    pub(super) fn promote_proposal_snapshot(
        &self,
        reservation: &ProposalSnapshotReservation,
    ) -> Result<()> {
        if reservation.final_container.exists() {
            return Err(Error::Invalid(format!(
                "proposal snapshot final path {} already exists",
                reservation.final_container.display()
            )));
        }
        fs::rename(&reservation.staging_container, &reservation.final_container)?;
        sync_parent(&reservation.final_container)
    }

    pub(super) fn cleanup_proposal_snapshot_reservation(
        &self,
        reservation: &ProposalSnapshotReservation,
    ) -> Result<SnapshotCleanup> {
        let staging = inspect_runtime_container(
            &self.runtime,
            &reservation.staging_container,
            &reservation.nonce,
        )?;
        let final_path = inspect_runtime_container(
            &self.runtime,
            &reservation.final_container,
            &reservation.nonce,
        )?;
        if staging == SnapshotCleanup::Ambiguous || final_path == SnapshotCleanup::Ambiguous {
            return Ok(SnapshotCleanup::Ambiguous);
        }
        let staging = remove_inspected_runtime_container(
            &self.runtime,
            &reservation.staging_container,
            staging,
        )?;
        let final_path = remove_inspected_runtime_container(
            &self.runtime,
            &reservation.final_container,
            final_path,
        )?;
        cleanup_snapshot_parent(&self.runtime)?;
        if staging == SnapshotCleanup::Removed || final_path == SnapshotCleanup::Removed {
            Ok(SnapshotCleanup::Removed)
        } else {
            Ok(SnapshotCleanup::Missing)
        }
    }

    pub(super) fn cleanup_final_proposal_snapshot(
        &self,
        reservation: &ProposalSnapshotReservation,
    ) -> Result<SnapshotCleanup> {
        let inspected = inspect_runtime_container(
            &self.runtime,
            &reservation.final_container,
            &reservation.nonce,
        )?;
        if inspected == SnapshotCleanup::Ambiguous {
            return Ok(inspected);
        }
        let removed = remove_inspected_runtime_container(
            &self.runtime,
            &reservation.final_container,
            inspected,
        )?;
        cleanup_snapshot_parent(&self.runtime)?;
        Ok(removed)
    }

    pub(super) fn resolve_proposal_snapshot_repository(&self, stored: &str) -> Result<PathBuf> {
        let relative = Path::new(stored);
        let components = relative.components().collect::<Vec<_>>();
        if components.len() != 3
            || components[0].as_os_str() != SNAPSHOT_PARENT
            || components[2].as_os_str() != REPOSITORY_CHILD
        {
            return Err(Error::Invalid(format!(
                "stored Proposal Snapshot path {stored:?} is not a runtime-relative repository child"
            )));
        }
        let name = components[1]
            .as_os_str()
            .to_str()
            .ok_or_else(|| Error::Invalid("Proposal Snapshot path is not UTF-8".to_owned()))?;
        let (_operation_id, nonce) = parse_claim_container(name)?;
        let repository = self.runtime.join(relative);
        validate_runtime_container(&self.runtime, repository.parent().unwrap(), nonce)?;
        let metadata = fs::symlink_metadata(&repository)?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(Error::Invalid(
                "Proposal Snapshot repository is not a real directory".to_owned(),
            ));
        }
        #[cfg(unix)]
        if file_mode(&metadata) & 0o777 != 0o700 {
            return Err(Error::Invalid(
                "Proposal Snapshot repository is not mode 0700".to_owned(),
            ));
        }
        Ok(repository)
    }

    pub(super) fn ensure_proposal_snapshot_locked(
        &mut self,
        proposal_id: i64,
    ) -> Result<Option<i64>> {
        if let Some((stored_hash, relative_path)) = self
            .connection
            .query_row(
                "SELECT snapshot_hash, relative_path FROM proposal_snapshots
                 WHERE proposal_id = ?1 AND algorithm = ?2",
                params![proposal_id, SNAPSHOT_HASH_ALGORITHM],
                |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)),
            )
            .optional()?
        {
            let repository = self.resolve_proposal_snapshot_repository(&relative_path)?;
            let actual = scan_snapshot(&repository).map_err(snapshot_problem)?;
            let stored_entries = self.load_proposal_snapshot_entries(proposal_id)?;
            if actual.hash != stored_hash || actual.entries != stored_entries {
                return Err(Error::Invalid(format!(
                    "Proposal Snapshot {proposal_id} no longer matches its stored manifest"
                )));
            }
            return Ok(None);
        }

        let (slice_id, run_id, worker_copy): (i64, i64, Option<String>) =
            self.connection.query_row(
                "SELECT p.slice_id, s.run_id, s.worker_copy
                 FROM proposals p JOIN slices s ON s.id = p.slice_id
                 WHERE p.id = ?1",
                [proposal_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )?;
        let expected = self.legacy_expected_proposal_entries(proposal_id, slice_id)?;
        let changes = self.load_proposal_files(proposal_id)?;
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let existing: bool = transaction.query_row(
            "SELECT EXISTS(SELECT 1 FROM proposal_snapshots WHERE proposal_id = ?1)",
            [proposal_id],
            |row| row.get(0),
        )?;
        if existing {
            transaction.commit()?;
            return self.ensure_proposal_snapshot_locked(proposal_id);
        }
        let mut reservation = insert_proposal_snapshot_claim(
            &transaction,
            &self.runtime,
            run_id,
            slice_id,
            Some(proposal_id),
        )?;
        transaction.commit()?;
        self.prepare_proposal_snapshot_reservation(&mut reservation)?;

        let reconstruction = self.reconstruct_legacy_snapshot_candidate(
            worker_copy.as_deref(),
            &expected,
            &changes,
            &reservation,
        );
        let (origin, captured) = match reconstruction {
            Ok(Some(value)) => value,
            Ok(None) => {
                return self.reject_legacy_snapshot_reconstruction(
                    proposal_id,
                    slice_id,
                    run_id,
                    &reservation,
                    "neither the preserved Worker Copy nor Main plus the proposal overlay proved the expected complete manifest",
                )
            }
            Err(error) => {
                return self.reject_legacy_snapshot_reconstruction(
                    proposal_id,
                    slice_id,
                    run_id,
                    &reservation,
                    &format!("legacy Proposal Snapshot reconstruction failed safely: {error}"),
                )
            }
        };
        self.promote_proposal_snapshot(&reservation)?;
        let relative_repository = format!("{}/repository", reservation.relative_container);
        let promoted_root = self.resolve_proposal_snapshot_repository(&relative_repository)?;
        let promoted = scan_snapshot(&promoted_root).map_err(snapshot_problem)?;
        if promoted != captured {
            return self.reject_legacy_snapshot_reconstruction(
                proposal_id,
                slice_id,
                run_id,
                &reservation,
                "promoted legacy Proposal Snapshot changed after verification",
            );
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let inserted = transaction.execute(
            "INSERT INTO proposal_snapshots(
                proposal_id, algorithm, snapshot_hash, relative_path, origin, created_at
             )
             SELECT ?1, ?2, ?3, ?4, ?5, ?6
             WHERE NOT EXISTS(
                SELECT 1 FROM proposal_snapshots WHERE proposal_id = ?1
             )",
            params![
                proposal_id,
                SNAPSHOT_HASH_ALGORITHM,
                promoted.hash,
                relative_repository,
                origin,
                crate::storage::now()?
            ],
        )?;
        if inserted != 1 {
            return Err(Error::Invalid(
                "Proposal Snapshot appeared during legacy reconstruction".to_owned(),
            ));
        }
        insert_snapshot_entries(&transaction, proposal_id, &promoted.entries)?;
        transaction.execute(
            "DELETE FROM operation_claims WHERE id = ?1 AND kind = 'proposal-snapshot'",
            [reservation.operation_id],
        )?;
        transaction.commit()?;
        Ok(None)
    }

    fn load_proposal_snapshot_entries(&self, proposal_id: i64) -> Result<Vec<SnapshotEntry>> {
        let mut statement = self.connection.prepare(
            "SELECT path, kind, mode, content_hash, logical_link_target
             FROM proposal_snapshot_entries WHERE proposal_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, i64>(2)?,
                row.get::<_, String>(3)?,
                row.get::<_, Option<String>>(4)?,
            ))
        })?;
        let mut entries = Vec::new();
        for row in rows {
            let (path, kind, mode, content_hash, logical_link_target) = row?;
            entries.push(SnapshotEntry {
                path,
                kind: EntryKind::parse(&kind)?,
                mode: u32::try_from(mode)
                    .map_err(|_| Error::Invalid("invalid snapshot entry mode".to_owned()))?,
                content_hash,
                logical_link_target,
            });
        }
        Ok(entries)
    }

    fn legacy_expected_proposal_entries(
        &self,
        proposal_id: i64,
        slice_id: i64,
    ) -> Result<BTreeMap<String, ExpectedLegacyEntry>> {
        let mut expected = BTreeMap::new();
        {
            let mut statement = self.connection.prepare(
                "SELECT path, kind, mode, content_hash
                 FROM worker_manifest WHERE slice_id = ?1 ORDER BY path",
            )?;
            let rows = statement.query_map([slice_id], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, i64>(2)?,
                    row.get::<_, String>(3)?,
                ))
            })?;
            for row in rows {
                let (path, kind, mode, hash) = row?;
                expected.insert(
                    path,
                    ExpectedLegacyEntry {
                        kind: EntryKind::parse(&kind)?,
                        mode: u32::try_from(mode).map_err(|_| {
                            Error::Invalid("invalid legacy manifest mode".to_owned())
                        })?,
                        hash,
                    },
                );
            }
        }
        for change in self.load_proposal_files(proposal_id)? {
            match change.new_kind {
                Some(kind) => {
                    expected.insert(
                        change.path,
                        ExpectedLegacyEntry {
                            kind,
                            mode: change.new_mode.ok_or_else(|| {
                                Error::Invalid(
                                    "legacy proposal entry with content has no mode".to_owned(),
                                )
                            })?,
                            hash: change.new_hash.ok_or_else(|| {
                                Error::Invalid(
                                    "legacy proposal entry with content has no hash".to_owned(),
                                )
                            })?,
                        },
                    );
                }
                None => {
                    expected.remove(&change.path);
                }
            }
        }
        Ok(expected)
    }

    fn candidate_matches_legacy_expected(
        &self,
        candidate_root: &Path,
        expected: &BTreeMap<String, ExpectedLegacyEntry>,
    ) -> Result<bool> {
        let scanned = match scan_repository(candidate_root) {
            Ok(scanned) => scanned,
            Err(CopyProblem::ExternalSymlink { .. }) => return Ok(false),
            Err(CopyProblem::Tool(error)) => return Err(error),
        };
        if scanned.len() != expected.len() {
            return Ok(false);
        }
        for entry in scanned {
            let Some(expected_entry) = expected.get(&entry.path) else {
                return Ok(false);
            };
            let source_identity = map_worker_entry_to_source(&entry, candidate_root, &self.root)?;
            if source_identity.kind != expected_entry.kind
                || source_identity.mode != expected_entry.mode
                || source_identity.hash != expected_entry.hash
            {
                return Ok(false);
            }
        }
        Ok(true)
    }

    fn reconstruct_legacy_snapshot_candidate(
        &self,
        worker_copy: Option<&str>,
        expected: &BTreeMap<String, ExpectedLegacyEntry>,
        changes: &[ProposalEntry],
        reservation: &ProposalSnapshotReservation,
    ) -> Result<Option<(&'static str, RepositorySnapshot)>> {
        if let Some(worker_copy) = worker_copy {
            let worker_root = self.resolve_worker_copy(worker_copy)?;
            if self.candidate_matches_legacy_expected(&worker_root, expected)? {
                copy_repository(&worker_root, &reservation.staging_repository)
                    .map_err(snapshot_problem)?;
                if !self
                    .candidate_matches_legacy_expected(&reservation.staging_repository, expected)?
                {
                    return Err(Error::Invalid(
                        "copied legacy Worker candidate changed identity".to_owned(),
                    ));
                }
                let snapshot =
                    scan_snapshot(&reservation.staging_repository).map_err(snapshot_problem)?;
                return Ok(Some(("legacy-worker-reconstructed", snapshot)));
            }
        }

        copy_repository(&self.root, &reservation.staging_repository).map_err(snapshot_problem)?;
        let mut rewritten_changes = changes.to_vec();
        for change in &mut rewritten_changes {
            if change.new_kind == Some(EntryKind::Symlink) {
                let target = change.new_content.as_deref().ok_or_else(|| {
                    Error::Invalid("legacy proposal symbolic link has no target".to_owned())
                })?;
                let rewritten =
                    rewrite_absolute_link(&self.root, &reservation.staging_repository, target)?;
                change.new_hash = Some(hash_bytes(&rewritten));
                change.new_content = Some(rewritten);
            }
        }
        apply_entries(&reservation.staging_repository, &rewritten_changes)?;
        if !self.candidate_matches_legacy_expected(&reservation.staging_repository, expected)? {
            return Ok(None);
        }
        let snapshot = scan_snapshot(&reservation.staging_repository).map_err(snapshot_problem)?;
        Ok(Some(("legacy-main-overlay", snapshot)))
    }

    fn reject_legacy_snapshot_reconstruction(
        &mut self,
        proposal_id: i64,
        slice_id: i64,
        run_id: i64,
        reservation: &ProposalSnapshotReservation,
        message: &str,
    ) -> Result<Option<i64>> {
        if self.cleanup_proposal_snapshot_reservation(reservation)? == SnapshotCleanup::Ambiguous {
            return Err(Error::Invalid(
                "legacy Proposal Snapshot cleanup could not prove runtime ownership".to_owned(),
            ));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        transaction.execute(
            "DELETE FROM operation_claims WHERE id = ?1 AND kind = 'proposal-snapshot'",
            [reservation.operation_id],
        )?;
        let existing: Option<i64> = transaction
            .query_row(
                "SELECT id FROM review_events
                 WHERE proposal_id = ?1 AND kind = 'legacy-proposal-snapshot'
                       AND state = 'open' ORDER BY id LIMIT 1",
                [proposal_id],
                |row| row.get(0),
            )
            .optional()?;
        let event_id = match existing {
            Some(event_id) => event_id,
            None => crate::storage::create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "legacy-proposal-snapshot",
                message,
                json!({"proposal_id": proposal_id}),
            )?,
        };
        transaction.commit()?;
        Ok(Some(event_id))
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct ExpectedLegacyEntry {
    kind: EntryKind,
    mode: u32,
    hash: String,
}

fn insert_snapshot_entries(
    transaction: &Transaction<'_>,
    proposal_id: i64,
    entries: &[SnapshotEntry],
) -> Result<()> {
    let mut insert = transaction.prepare(
        "INSERT INTO proposal_snapshot_entries(
            proposal_id, path, kind, mode, content_hash, logical_link_target
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
    )?;
    for entry in entries {
        insert.execute(params![
            proposal_id,
            entry.path,
            entry.kind.name(),
            i64::from(entry.mode),
            entry.content_hash,
            entry.logical_link_target
        ])?;
    }
    Ok(())
}

fn snapshot_problem(problem: CopyProblem) -> Error {
    match problem {
        CopyProblem::ExternalSymlink { path, target } => Error::Invalid(format!(
            "symbolic link {path:?} cannot be represented in a Proposal Snapshot: {target}"
        )),
        CopyProblem::Tool(error) => error,
    }
}

fn ensure_private_runtime_parent(runtime: &Path, parent: &Path) -> Result<()> {
    if parent.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Proposal Snapshot parent is not a direct runtime child".to_owned(),
        ));
    }
    match create_private_directory_atomic(parent) {
        Ok(()) => sync_parent(parent)?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            let metadata = fs::symlink_metadata(parent)?;
            if metadata.file_type().is_symlink() || !metadata.is_dir() {
                return Err(Error::Invalid(
                    "Proposal Snapshot parent is not a real directory".to_owned(),
                ));
            }
            #[cfg(unix)]
            if file_mode(&metadata) & 0o777 != 0o700 {
                return Err(Error::Invalid(
                    "Proposal Snapshot parent is not mode 0700".to_owned(),
                ));
            }
        }
        Err(error) => return Err(error.into()),
    }
    if parent.canonicalize()?.parent() != Some(runtime) {
        return Err(Error::Invalid(
            "Proposal Snapshot parent escaped the runtime directory".to_owned(),
        ));
    }
    Ok(())
}

fn validate_runtime_container(runtime: &Path, container: &Path, nonce: &str) -> Result<()> {
    let parent = runtime.join(SNAPSHOT_PARENT);
    let canonical_parent = parent.canonicalize()?;
    if canonical_parent != parent || container.parent() != Some(parent.as_path()) {
        return Err(Error::Invalid(
            "Proposal Snapshot container escaped its runtime parent".to_owned(),
        ));
    }
    let metadata = fs::symlink_metadata(container)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(Error::Invalid(
            "Proposal Snapshot container is not a real directory".to_owned(),
        ));
    }
    #[cfg(unix)]
    if file_mode(&metadata) & 0o777 != 0o700 {
        return Err(Error::Invalid(
            "Proposal Snapshot container is not mode 0700".to_owned(),
        ));
    }
    let marker = container.join(OWNERSHIP_MARKER);
    let marker_metadata = fs::symlink_metadata(&marker)?;
    if marker_metadata.file_type().is_symlink() || !marker_metadata.is_file() {
        return Err(Error::Invalid(
            "Proposal Snapshot ownership marker is not a regular file".to_owned(),
        ));
    }
    if fs::read(marker)? != nonce.as_bytes() {
        return Err(Error::Invalid(
            "Proposal Snapshot ownership marker does not match its path".to_owned(),
        ));
    }
    Ok(())
}

fn inspect_runtime_container(
    runtime: &Path,
    container: &Path,
    nonce: &str,
) -> Result<SnapshotCleanup> {
    let metadata = match fs::symlink_metadata(container) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            return Ok(SnapshotCleanup::Missing)
        }
        Err(error) => return Err(error.into()),
    };
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Ok(SnapshotCleanup::Ambiguous);
    }
    if container.parent() != Some(runtime.join(SNAPSHOT_PARENT).as_path()) {
        return Ok(SnapshotCleanup::Ambiguous);
    }
    let marker = container.join(OWNERSHIP_MARKER);
    match fs::symlink_metadata(&marker) {
        Ok(marker_metadata)
            if marker_metadata.is_file() && !marker_metadata.file_type().is_symlink() =>
        {
            if fs::read(&marker)? != nonce.as_bytes() {
                return Ok(SnapshotCleanup::Ambiguous);
            }
            Ok(SnapshotCleanup::Removed)
        }
        Ok(_) => Ok(SnapshotCleanup::Ambiguous),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(SnapshotCleanup::Ambiguous),
        Err(error) => Err(error.into()),
    }
}

fn remove_inspected_runtime_container(
    runtime: &Path,
    container: &Path,
    inspected: SnapshotCleanup,
) -> Result<SnapshotCleanup> {
    match inspected {
        SnapshotCleanup::Missing => Ok(SnapshotCleanup::Missing),
        SnapshotCleanup::Ambiguous => Ok(SnapshotCleanup::Ambiguous),
        SnapshotCleanup::Removed => {
            // Revalidate immediately before deletion. This is still convention-level
            // same-UID isolation, but it prevents an ownership marker swapped after
            // preflight from licensing removal of an unrelated path.
            let name = container
                .file_name()
                .and_then(|name| name.to_str())
                .ok_or_else(|| Error::Invalid("Proposal Snapshot path is not UTF-8".to_owned()))?;
            let (_, nonce) =
                parse_claim_container(name.trim_start_matches(SNAPSHOT_STAGING_PREFIX))?;
            if inspect_runtime_container(runtime, container, nonce)? != SnapshotCleanup::Removed {
                return Ok(SnapshotCleanup::Ambiguous);
            }
            make_tree_removable(container)?;
            fs::remove_dir_all(container)?;
            sync_parent(container)?;
            Ok(SnapshotCleanup::Removed)
        }
    }
}

fn cleanup_snapshot_parent(runtime: &Path) -> Result<()> {
    let parent = runtime.join(SNAPSHOT_PARENT);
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repository::copy_repository;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    struct TestTree(PathBuf);

    impl TestTree {
        fn new(label: &str) -> Self {
            let nanos = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .expect("test clock")
                .as_nanos();
            let path = std::env::temp_dir().join(format!(
                "implementation-snapshot-{label}-{}-{nanos}",
                std::process::id()
            ));
            fs::create_dir(&path).expect("test tree");
            Self(path)
        }
    }

    impl Drop for TestTree {
        fn drop(&mut self) {
            if self.0.exists() {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
    }

    #[test]
    fn snapshot_identity_is_order_independent_and_covers_every_entry_field() {
        let tree = TestTree::new("identity");
        fs::create_dir(tree.0.join("src")).unwrap();
        fs::write(tree.0.join("src/lib.rs"), b"one").unwrap();
        let scanned = scan_repository(&tree.0).unwrap();
        let first = snapshot_from_entries(&tree.0, &scanned).unwrap();
        let mut reversed = scanned.clone();
        reversed.reverse();
        assert_eq!(first, snapshot_from_entries(&tree.0, &reversed).unwrap());

        fs::write(tree.0.join("src/lib.rs"), b"two").unwrap();
        assert_ne!(first.hash, scan_snapshot(&tree.0).unwrap().hash);
        fs::write(tree.0.join("src/lib.rs"), b"one").unwrap();
        fs::rename(tree.0.join("src/lib.rs"), tree.0.join("src/main.rs")).unwrap();
        assert_ne!(first.hash, scan_snapshot(&tree.0).unwrap().hash);

        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;

            fs::rename(tree.0.join("src/main.rs"), tree.0.join("src/lib.rs")).unwrap();
            fs::set_permissions(tree.0.join("src/lib.rs"), fs::Permissions::from_mode(0o755))
                .unwrap();
            assert_ne!(first.hash, scan_snapshot(&tree.0).unwrap().hash);
        }
    }

    #[cfg(unix)]
    #[test]
    fn safe_absolute_links_keep_one_logical_identity_after_copy() {
        use std::os::unix::fs::symlink;

        let source = TestTree::new("absolute-source");
        let destination = TestTree::new("absolute-destination");
        fs::write(source.0.join("target.txt"), b"target").unwrap();
        symlink(source.0.join("target.txt"), source.0.join("link.txt")).unwrap();
        let source_snapshot = scan_snapshot(&source.0).unwrap();
        copy_repository(&source.0, &destination.0).unwrap();
        let copied_snapshot = scan_snapshot(&destination.0).unwrap();
        assert_eq!(source_snapshot, copied_snapshot);
    }

    #[cfg(unix)]
    #[test]
    fn relative_link_target_bytes_are_part_of_snapshot_identity() {
        use std::os::unix::fs::symlink;

        let tree = TestTree::new("relative-link");
        fs::create_dir(tree.0.join("a")).unwrap();
        fs::write(tree.0.join("target.txt"), b"target").unwrap();
        symlink("../target.txt", tree.0.join("a/link.txt")).unwrap();
        let first = scan_snapshot(&tree.0).unwrap();
        fs::remove_file(tree.0.join("a/link.txt")).unwrap();
        symlink("../a/../target.txt", tree.0.join("a/link.txt")).unwrap();
        let second = scan_snapshot(&tree.0).unwrap();
        assert_ne!(first.hash, second.hash);
    }
}
