use crate::repository::{
    copy_repository, proposal_changes, scan_repository, test_crash_if_requested,
    test_pause_if_requested, CopyProblem,
};
use crate::snapshots::{
    insert_proposal_snapshot_claim, scan_snapshot, snapshot_from_entries,
    ProposalSnapshotReservation, RepositorySnapshot, SnapshotCleanup, SNAPSHOT_HASH_ALGORITHM,
};
use crate::storage::{
    create_review_event, ensure_no_open_review, now, record_history, require_state, slice_run_id,
};
use crate::verification::validate_command;
use crate::{
    clear_inactive_proposal_blobs, hash_bytes, hash_proposal, require_actor, require_nonempty,
    validate_commit_suggestion, Actor, Coordinator, Entry, EntryKind, Error, EvidenceRecord,
    Outcome, Result, ToolResult,
};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::json;
use std::collections::BTreeMap;

impl Coordinator {
    #[allow(
        clippy::too_many_arguments,
        reason = "the Worker evidence fields remain explicit so test identity and outcome cannot be confused"
    )]
    pub fn record_evidence(
        &mut self,
        actor: Actor,
        slice_id: i64,
        worker_token: &str,
        kind: &str,
        command: &str,
        output: &str,
        outcome: Outcome,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Worker)?;
        self.require_worker(
            slice_id,
            worker_token,
            &["working", "failed", "revision_requested"],
        )?;
        match kind {
            "failing" if outcome == Outcome::Fail => {}
            "passing" | "package" if outcome == Outcome::Pass => {}
            "failing" => {
                return Err(Error::Invalid(
                    "failing evidence must record outcome fail".to_owned(),
                ))
            }
            "passing" | "package" => {
                return Err(Error::Invalid(format!(
                    "{kind} evidence must record outcome pass"
                )))
            }
            _ => {
                return Err(Error::Invalid(
                    "evidence kind must be failing, passing, or package".to_owned(),
                ))
            }
        }
        validate_command(command)?;
        require_nonempty("evidence output", output)?;
        let worker_copy: String = self.connection.query_row(
            "SELECT worker_copy FROM slices WHERE id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        let worker_root = self.resolve_worker_copy(&worker_copy)?;
        let first_snapshot = scan_snapshot(&worker_root).map_err(snapshot_copy_problem)?;
        test_pause_if_requested("IMPLEMENTATION_COORDINATOR_TEST_PAUSE_BETWEEN_EVIDENCE_SCANS")?;
        let second_snapshot = scan_snapshot(&worker_root).map_err(snapshot_copy_problem)?;
        if first_snapshot != second_snapshot {
            return Err(Error::Invalid(
                "Worker Copy changed while evidence content was being captured; stop editing and retry evidence-record"
                    .to_owned(),
            ));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (state, expected_token, stored_worker_copy, focused_test, run_state): (
            String,
            Option<String>,
            Option<String>,
            String,
            String,
        ) = transaction.query_row(
            "SELECT s.state, s.worker_token_hash, s.worker_copy, s.focused_test, r.state
                 FROM slices s JOIN runs r ON r.id = s.run_id
                 WHERE s.id = ?1",
            [slice_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                ))
            },
        )?;
        if !matches!(state.as_str(), "working" | "failed" | "revision_requested")
            || expected_token.as_deref() != Some(hash_bytes(worker_token.as_bytes()).as_str())
            || stored_worker_copy.as_deref() != Some(worker_copy.as_str())
            || run_state != "active"
        {
            return Err(Error::Invalid(
                "Work Slice state or Worker assignment changed before evidence was recorded"
                    .to_owned(),
            ));
        }
        if matches!(kind, "failing" | "passing") && command != focused_test {
            return Err(Error::Invalid(format!(
                "{kind} evidence must use the Work Slice focused test exactly: {focused_test:?}"
            )));
        }
        let failing_id: Option<i64> = transaction
            .query_row(
                "SELECT id FROM evidence
                 WHERE slice_id = ?1 AND kind = 'failing' AND outcome = 'fail'
                 ORDER BY id LIMIT 1",
                [slice_id],
                |row| row.get(0),
            )
            .optional()?;
        if kind == "failing" && failing_id.is_some() {
            return Err(Error::Invalid(
                "the Work Slice already has its reusable failing test record".to_owned(),
            ));
        }
        if matches!(kind, "passing" | "package") && failing_id.is_none() {
            return Err(Error::Invalid(
                "record failing test evidence before passing or package evidence".to_owned(),
            ));
        }
        if kind == "package" {
            let passing: Option<(i64, String)> = transaction
                .query_row(
                    "SELECT e.id, es.snapshot_hash
                     FROM evidence e
                     JOIN evidence_snapshots es ON es.evidence_id = e.id
                     WHERE e.slice_id = ?1 AND e.kind = 'passing' AND e.outcome = 'pass'
                           AND es.algorithm = ?2
                     ORDER BY e.id DESC LIMIT 1",
                    params![slice_id, SNAPSHOT_HASH_ALGORITHM],
                    |row| Ok((row.get(0)?, row.get(1)?)),
                )
                .optional()?;
            match passing {
                None => {
                    return Err(Error::Invalid(
                        "record passing focused-test evidence before package evidence".to_owned(),
                    ))
                }
                Some((_passing_id, passing_hash))
                    if passing_hash != first_snapshot.hash =>
                {
                    return Err(Error::Invalid(
                        "Worker Copy changed after its latest passing evidence; record a fresh passing result before package evidence"
                            .to_owned(),
                    ))
                }
                Some(_) => {}
            }
        }
        transaction.execute(
            "INSERT INTO evidence(
                slice_id, kind, command, output, outcome, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![slice_id, kind, command, output, outcome.name(), now()?],
        )?;
        let evidence_id = transaction.last_insert_rowid();
        transaction.execute(
            "INSERT INTO evidence_snapshots(evidence_id, algorithm, snapshot_hash)
             VALUES (?1, ?2, ?3)",
            params![evidence_id, SNAPSHOT_HASH_ALGORITHM, first_snapshot.hash],
        )?;
        transaction.commit()?;
        let mut result = ToolResult::new(
            "evidence-record",
            Outcome::Pass,
            "working",
            format!("recorded {kind} test evidence"),
        )
        .id("slice_id", slice_id)
        .id("evidence_id", evidence_id)
        .actions(&["evidence-record", "proposal-submit"]);
        result
            .evidence_refs
            .push(crate::EvidenceReference::sqlite_text(
                "evidence",
                evidence_id,
                "output",
                output,
            ));
        result.data = json!({
            "snapshot_algorithm": SNAPSHOT_HASH_ALGORITHM,
            "snapshot_hash": first_snapshot.hash,
        });
        Ok(result)
    }

    pub fn submit_proposal(
        &mut self,
        actor: Actor,
        slice_id: i64,
        worker_token: &str,
        commit_suggestion: &str,
    ) -> Result<ToolResult> {
        self.submit_proposal_with_owner(
            actor,
            slice_id,
            worker_token,
            commit_suggestion,
            "proposal-submit",
        )
    }

    pub fn submit_proposal_with_owner(
        &mut self,
        actor: Actor,
        slice_id: i64,
        worker_token: &str,
        commit_suggestion: &str,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Worker)?;
        require_nonempty("lock owner", owner)?;
        let mut writer = self.writer_lock(owner)?;
        let result = self.submit_proposal_locked(slice_id, worker_token, commit_suggestion);
        writer.release()?;
        result
    }

    fn submit_proposal_locked(
        &mut self,
        slice_id: i64,
        worker_token: &str,
        commit_suggestion: &str,
    ) -> Result<ToolResult> {
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            return Ok(ToolResult::new(
                "proposal-submit",
                Outcome::Review,
                "review",
                "restored an interrupted operation before proposal capture",
            )
            .id("slice_id", slice_id)
            .actions(&["recover", "run-show"])
            .data(recovered.view()));
        }
        self.require_worker(
            slice_id,
            worker_token,
            &["working", "failed", "revision_requested"],
        )?;
        validate_commit_suggestion(commit_suggestion)?;
        let worker_copy: String = self.connection.query_row(
            "SELECT worker_copy FROM slices WHERE id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        let worker_root = self.resolve_worker_copy(&worker_copy)?;
        let current = match scan_repository(&worker_root) {
            Ok(entries) => entries,
            Err(CopyProblem::ExternalSymlink { path, target }) => {
                return self.proposal_symlink_review(slice_id, worker_token, &path, &target);
            }
            Err(CopyProblem::Tool(error)) => return Err(error),
        };
        let current_snapshot = snapshot_from_entries(&worker_root, &current)?;
        let worker_base = self.load_manifest(slice_id, true)?;
        let source_base = self.load_manifest(slice_id, false)?;
        let changes = proposal_changes(
            &worker_base,
            &source_base,
            &current,
            &worker_root,
            &self.root,
        )?;
        if changes.is_empty() {
            return Err(Error::Invalid(
                "the Worker Copy contains no proposed file changes".to_owned(),
            ));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (old_state, current_token, current_worker_copy, run_id, run_state): (
            String,
            Option<String>,
            Option<String>,
            i64,
            String,
        ) = transaction.query_row(
            "SELECT s.state, s.worker_token_hash, s.worker_copy, r.id, r.state
             FROM slices s JOIN runs r ON r.id = s.run_id
             WHERE s.id = ?1",
            [slice_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                ))
            },
        )?;
        if !matches!(
            old_state.as_str(),
            "working" | "failed" | "revision_requested"
        ) || current_token.as_deref() != Some(hash_bytes(worker_token.as_bytes()).as_str())
            || current_worker_copy.as_deref() != Some(worker_copy.as_str())
            || run_state != "active"
        {
            return Err(Error::Invalid(
                "Work Slice state or Worker assignment changed before proposal submission"
                    .to_owned(),
            ));
        }
        ensure_no_open_review(&transaction, None, Some(slice_id), None)?;
        let (proposal_evidence, evidence_snapshot_hash) =
            Self::proposal_evidence_for_submission(&transaction, slice_id)?;
        if current_snapshot.hash != evidence_snapshot_hash {
            return Err(Error::Invalid(
                "Worker Copy content no longer matches its passing and package evidence; record fresh evidence for the current content"
                    .to_owned(),
            ));
        }
        let content_hash = hash_proposal(&changes, commit_suggestion, &proposal_evidence);
        if old_state == "failed" {
            let repairs: i64 = transaction.query_row(
                "SELECT repair_attempts FROM slices WHERE id = ?1",
                [slice_id],
                |row| row.get(0),
            )?;
            if repairs >= 2 {
                let run_id = slice_run_id(&transaction, slice_id)?;
                transaction.execute(
                    "UPDATE slices SET state = 'review' WHERE id = ?1",
                    [slice_id],
                )?;
                let current_proposal: Option<i64> = transaction.query_row(
                    "SELECT current_proposal_id FROM slices WHERE id = ?1",
                    [slice_id],
                    |row| row.get(0),
                )?;
                let event_id = create_review_event(
                    &transaction,
                    run_id,
                    Some(slice_id),
                    current_proposal,
                    "repair-limit",
                    "two automatic Repair Attempts have already been used",
                    json!({"repair_attempts": repairs}),
                )?;
                transaction.commit()?;
                return Ok(ToolResult::new(
                    "proposal-submit",
                    Outcome::Review,
                    "review",
                    "two automatic Repair Attempts have already been used",
                )
                .id("slice_id", slice_id)
                .id("review_event_id", event_id)
                .actions(&["review-resolve"]));
            }
        }
        let generation: i64 = transaction.query_row(
            "SELECT COALESCE(MAX(generation), 0) + 1
             FROM proposals WHERE slice_id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        let mut reservation =
            insert_proposal_snapshot_claim(&transaction, &self.runtime, run_id, slice_id, None)?;
        transaction.execute(
            "INSERT INTO proposal_preparations(
                slice_id, generation, content_hash, operation_id, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![
                slice_id,
                generation,
                content_hash,
                reservation.operation_id,
                now()?
            ],
        )?;
        let preparation_id = transaction.last_insert_rowid();
        {
            let mut insert = transaction.prepare(
                "INSERT INTO proposal_preparation_files(
                    preparation_id, path, base_kind, base_mode, base_hash,
                    new_kind, new_mode, new_hash, new_content
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
            )?;
            for change in &changes {
                insert.execute(params![
                    preparation_id,
                    change.path,
                    change.base_kind.as_ref().map(EntryKind::name),
                    change.base_mode.map(i64::from),
                    change.base_hash,
                    change.new_kind.as_ref().map(EntryKind::name),
                    change.new_mode.map(i64::from),
                    change.new_hash,
                    change.new_content
                ])?;
            }
        }
        {
            let mut insert = transaction.prepare(
                "INSERT INTO proposal_preparation_evidence(preparation_id, evidence_id)
                 VALUES (?1, ?2)",
            )?;
            for evidence in &proposal_evidence {
                insert.execute(params![preparation_id, evidence.id])?;
            }
        }
        transaction.commit()?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_PREPARE");

        let capture =
            self.capture_proposal_snapshot(&mut reservation, &worker_root, &current_snapshot);
        let captured_snapshot = match capture {
            Ok(snapshot) => snapshot,
            Err(error) => {
                self.abort_proposal_preparation(preparation_id, &reservation)?;
                return Err(error);
            }
        };

        let final_scan = scan_repository(&worker_root).map_err(snapshot_copy_problem)?;
        let final_snapshot = snapshot_from_entries(&worker_root, &final_scan)?;
        let final_changes = proposal_changes(
            &worker_base,
            &source_base,
            &final_scan,
            &worker_root,
            &self.root,
        )?;
        if final_snapshot != current_snapshot || final_changes != changes {
            self.abort_proposal_preparation(preparation_id, &reservation)?;
            return Err(Error::Invalid(
                "Worker Copy changed while its Proposal Snapshot was captured; stop editing and retry proposal-submit"
                    .to_owned(),
            ));
        }

        let finalize = self.finalize_proposal_preparation(
            preparation_id,
            &reservation,
            slice_id,
            worker_token,
            &worker_copy,
            &old_state,
            generation,
            commit_suggestion,
            &content_hash,
            &proposal_evidence,
            &evidence_snapshot_hash,
            &changes,
            &captured_snapshot,
        );
        let proposal_id = match finalize {
            Ok(proposal_id) => proposal_id,
            Err(error) => {
                self.abort_proposal_preparation(preparation_id, &reservation)?;
                return Err(error);
            }
        };
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_FINALIZE");
        // The proposal transition is already durable. Cleanup is recoverable
        // maintenance and must not make a successful submission appear to
        // have failed after the old generation was superseded.
        let _ = self.cleanup_run_check_workspaces(run_id);
        let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
        Ok(ToolResult::new(
            "proposal-submit",
            Outcome::Pass,
            "checking",
            "stored an immutable Proposed Change",
        )
        .id("slice_id", slice_id)
        .id("proposal_id", proposal_id)
        .id("proposal_hash", content_hash)
        .actions(&["check-assign", "proposal-status"])
        .data(json!({
            "changed_paths": changes.len(),
            "snapshot_algorithm": SNAPSHOT_HASH_ALGORITHM,
            "snapshot_hash": captured_snapshot.hash,
        })))
    }

    fn proposal_symlink_review(
        &mut self,
        slice_id: i64,
        worker_token: &str,
        path: &str,
        target: &str,
    ) -> Result<ToolResult> {
        let message = format!(
            "Worker created symbolic link {path:?} that cannot be safely isolated: {target}"
        );
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (state, token_hash, run_id, run_state): (String, Option<String>, i64, String) =
            transaction.query_row(
                "SELECT s.state, s.worker_token_hash, r.id, r.state
                 FROM slices s JOIN runs r ON r.id = s.run_id
                 WHERE s.id = ?1",
                [slice_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            )?;
        if !matches!(state.as_str(), "working" | "failed" | "revision_requested")
            || token_hash.as_deref() != Some(hash_bytes(worker_token.as_bytes()).as_str())
            || run_state != "active"
        {
            return Err(Error::Invalid(
                "Work Slice or Worker assignment changed while the unsafe link was inspected"
                    .to_owned(),
            ));
        }
        let details = serde_json::to_string(&json!({"path": path, "target": target}))?;
        let event_id: Option<i64> = transaction
            .query_row(
                "SELECT id FROM review_events
                 WHERE slice_id = ?1 AND proposal_id IS NULL
                       AND kind = 'proposal-symlink' AND state = 'open'
                       AND details = ?2
                 ORDER BY id DESC LIMIT 1",
                params![slice_id, details],
                |row| row.get(0),
            )
            .optional()?;
        let event_id = match event_id {
            Some(event_id) => event_id,
            None => create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                None,
                "proposal-symlink",
                &message,
                serde_json::from_str(&details)?,
            )?,
        };
        transaction.commit()?;
        Ok(
            ToolResult::new("proposal-submit", Outcome::Review, "working", message)
                .id("slice_id", slice_id)
                .id("review_event_id", event_id)
                .actions(&["review-resolve", "run-show"]),
        )
    }

    fn capture_proposal_snapshot(
        &mut self,
        reservation: &mut ProposalSnapshotReservation,
        worker_root: &std::path::Path,
        prepared_snapshot: &RepositorySnapshot,
    ) -> Result<RepositorySnapshot> {
        self.prepare_proposal_snapshot_reservation(reservation)?;
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_CREATE",
        );
        let copied = copy_repository(worker_root, &reservation.staging_repository)
            .map_err(snapshot_copy_problem)?;
        let source_snapshot = snapshot_from_entries(worker_root, &copied.source_entries)?;
        let captured_snapshot =
            snapshot_from_entries(&reservation.staging_repository, &copied.copied_entries)?;
        if source_snapshot != *prepared_snapshot || captured_snapshot != *prepared_snapshot {
            return Err(Error::Invalid(
                "Worker Copy changed while its immutable Proposal Snapshot was copied".to_owned(),
            ));
        }
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_COPY",
        );
        self.promote_proposal_snapshot(reservation)?;
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_PROPOSAL_SNAPSHOT_PROMOTE",
        );
        let stored_repository = format!("{}/repository", reservation.relative_container);
        let resolved_repository = self.resolve_proposal_snapshot_repository(&stored_repository)?;
        if resolved_repository != reservation.final_repository {
            return Err(Error::Invalid(
                "Proposal Snapshot resolver returned a different repository path".to_owned(),
            ));
        }
        let promoted = scan_snapshot(&resolved_repository).map_err(snapshot_copy_problem)?;
        if promoted != captured_snapshot {
            return Err(Error::Invalid(
                "promoted Proposal Snapshot does not match its verified staging manifest"
                    .to_owned(),
            ));
        }
        Ok(promoted)
    }

    fn abort_proposal_preparation(
        &mut self,
        preparation_id: i64,
        reservation: &ProposalSnapshotReservation,
    ) -> Result<()> {
        if self.cleanup_proposal_snapshot_reservation(reservation)? == SnapshotCleanup::Ambiguous {
            return Err(Error::Invalid(format!(
                "proposal preparation {preparation_id} retained a runtime path whose ownership could not be proved; run recover"
            )));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        transaction.execute(
            "DELETE FROM proposal_preparation_evidence WHERE preparation_id = ?1",
            [preparation_id],
        )?;
        transaction.execute(
            "DELETE FROM proposal_preparation_files WHERE preparation_id = ?1",
            [preparation_id],
        )?;
        transaction.execute(
            "DELETE FROM proposal_preparations WHERE id = ?1 AND operation_id = ?2",
            params![preparation_id, reservation.operation_id],
        )?;
        transaction.execute(
            "DELETE FROM operation_claims WHERE id = ?1 AND kind = 'proposal-snapshot'",
            [reservation.operation_id],
        )?;
        transaction.commit()?;
        Ok(())
    }

    #[allow(
        clippy::too_many_arguments,
        reason = "proposal finalization repeats every prepared authorization and content invariant explicitly"
    )]
    fn finalize_proposal_preparation(
        &mut self,
        preparation_id: i64,
        reservation: &ProposalSnapshotReservation,
        slice_id: i64,
        worker_token: &str,
        worker_copy: &str,
        old_state: &str,
        generation: i64,
        commit_suggestion: &str,
        content_hash: &str,
        prepared_evidence: &[EvidenceRecord],
        evidence_snapshot_hash: &str,
        changes: &[crate::ProposalEntry],
        captured_snapshot: &RepositorySnapshot,
    ) -> Result<i64> {
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (state, token_hash, stored_worker_copy, run_id, run_state): (
            String,
            Option<String>,
            Option<String>,
            i64,
            String,
        ) = transaction.query_row(
            "SELECT s.state, s.worker_token_hash, s.worker_copy, r.id, r.state
             FROM slices s JOIN runs r ON r.id = s.run_id
             WHERE s.id = ?1",
            [slice_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                ))
            },
        )?;
        if state != old_state
            || token_hash.as_deref() != Some(hash_bytes(worker_token.as_bytes()).as_str())
            || stored_worker_copy.as_deref() != Some(worker_copy)
            || run_state != "active"
        {
            return Err(Error::Invalid(
                "Work Slice or Worker assignment changed during Proposal Snapshot capture"
                    .to_owned(),
            ));
        }
        ensure_no_open_review(&transaction, None, Some(slice_id), None)?;
        let (selected_evidence, selected_snapshot_hash) =
            Self::proposal_evidence_for_submission(&transaction, slice_id)?;
        if selected_evidence != prepared_evidence
            || selected_snapshot_hash != evidence_snapshot_hash
            || captured_snapshot.hash != selected_snapshot_hash
        {
            return Err(Error::Invalid(
                "proposal evidence selection changed during Proposal Snapshot capture".to_owned(),
            ));
        }
        let next_generation: i64 = transaction.query_row(
            "SELECT COALESCE(MAX(generation), 0) + 1
             FROM proposals WHERE slice_id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        if next_generation != generation {
            return Err(Error::Invalid(
                "proposal generation changed during Proposal Snapshot capture".to_owned(),
            ));
        }
        let prepared: (i64, i64, String) = transaction.query_row(
            "SELECT generation, operation_id, content_hash
             FROM proposal_preparations WHERE id = ?1 AND slice_id = ?2",
            params![preparation_id, slice_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )?;
        if prepared
            != (
                generation,
                reservation.operation_id,
                content_hash.to_owned(),
            )
            || hash_proposal(changes, commit_suggestion, prepared_evidence) != content_hash
        {
            return Err(Error::Invalid(
                "proposal preparation no longer matches its captured content".to_owned(),
            ));
        }
        if old_state == "failed" {
            let repairs: i64 = transaction.query_row(
                "SELECT repair_attempts FROM slices WHERE id = ?1",
                [slice_id],
                |row| row.get(0),
            )?;
            if repairs >= 2 {
                return Err(Error::Invalid(
                    "automatic Repair Attempt limit changed during proposal capture".to_owned(),
                ));
            }
        }

        transaction.execute(
            "INSERT INTO proposals(
                slice_id, content_hash, commit_suggestion, generation, state, created_at
             ) VALUES (?1, ?2, ?3, ?4, 'checking', ?5)",
            params![
                slice_id,
                content_hash,
                commit_suggestion,
                generation,
                now()?
            ],
        )?;
        let proposal_id = transaction.last_insert_rowid();
        transaction.execute(
            "INSERT INTO proposal_files(
                proposal_id, path, base_kind, base_mode, base_hash,
                new_kind, new_mode, new_hash, new_content
             )
             SELECT ?1, path, base_kind, base_mode, base_hash,
                    new_kind, new_mode, new_hash, new_content
             FROM proposal_preparation_files WHERE preparation_id = ?2",
            params![proposal_id, preparation_id],
        )?;
        transaction.execute(
            "INSERT INTO proposal_evidence(proposal_id, evidence_id)
             SELECT ?1, evidence_id FROM proposal_preparation_evidence
             WHERE preparation_id = ?2",
            params![proposal_id, preparation_id],
        )?;
        let relative_repository = format!("{}/repository", reservation.relative_container);
        transaction.execute(
            "INSERT INTO proposal_snapshots(
                proposal_id, algorithm, snapshot_hash, relative_path, origin, created_at
             ) VALUES (?1, ?2, ?3, ?4, 'worker-captured', ?5)",
            params![
                proposal_id,
                SNAPSHOT_HASH_ALGORITHM,
                captured_snapshot.hash,
                relative_repository,
                now()?
            ],
        )?;
        {
            let mut insert = transaction.prepare(
                "INSERT INTO proposal_snapshot_entries(
                    proposal_id, path, kind, mode, content_hash, logical_link_target
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            )?;
            for entry in &captured_snapshot.entries {
                insert.execute(params![
                    proposal_id,
                    entry.path,
                    entry.kind.name(),
                    i64::from(entry.mode),
                    entry.content_hash,
                    entry.logical_link_target
                ])?;
            }
        }
        transaction.execute(
            "UPDATE proposals SET state = 'superseded'
             WHERE slice_id = ?1 AND id <> ?2 AND state <> 'applied'",
            params![slice_id, proposal_id],
        )?;
        let superseded_at = now()?;
        transaction.execute(
            "UPDATE check_attempts
             SET state = 'revoked', completed_at = ?1,
                 reason = 'proposal generation was superseded'
             WHERE state IN ('staging', 'assigned')
               AND assignment_id IN (
                   SELECT a.id FROM check_assignments a
                   JOIN proposals p ON p.id = a.proposal_id
                   WHERE p.slice_id = ?2 AND p.id <> ?3
                         AND p.state = 'superseded'
               )",
            params![superseded_at, slice_id, proposal_id],
        )?;
        transaction.execute(
            "UPDATE check_assignments SET state = 'stopped'
             WHERE state <> 'submitted' AND proposal_id IN (
                 SELECT id FROM proposals
                 WHERE slice_id = ?1 AND id <> ?2 AND state = 'superseded'
             )",
            params![slice_id, proposal_id],
        )?;
        if old_state == "failed" {
            transaction.execute(
                "UPDATE slices SET repair_attempts = repair_attempts + 1 WHERE id = ?1",
                [slice_id],
            )?;
            clear_inactive_proposal_blobs(&transaction, slice_id)?;
        }
        let changed = transaction.execute(
            "UPDATE slices
             SET state = 'checking', current_proposal_id = ?1
             WHERE id = ?2 AND state = ?3 AND worker_token_hash = ?4
                   AND worker_copy = ?5",
            params![
                proposal_id,
                slice_id,
                old_state,
                hash_bytes(worker_token.as_bytes()),
                worker_copy
            ],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Work Slice changed while its prepared proposal was finalized".to_owned(),
            ));
        }
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "proposal",
            None,
            "checking",
            "Worker submitted immutable proposal generation",
        )?;
        transaction.execute(
            "DELETE FROM proposal_preparation_evidence WHERE preparation_id = ?1",
            [preparation_id],
        )?;
        transaction.execute(
            "DELETE FROM proposal_preparation_files WHERE preparation_id = ?1",
            [preparation_id],
        )?;
        transaction.execute(
            "DELETE FROM proposal_preparations WHERE id = ?1",
            [preparation_id],
        )?;
        transaction.execute(
            "DELETE FROM operation_claims WHERE id = ?1 AND kind = 'proposal-snapshot'",
            [reservation.operation_id],
        )?;
        transaction.commit()?;
        Ok(proposal_id)
    }

    pub(super) fn cleanup_inactive_proposal_snapshots(&mut self, slice_id: i64) -> Result<()> {
        let active_capture: bool = self.connection.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM operation_claims
                WHERE kind = 'proposal-snapshot' AND slice_id = ?1
             )",
            [slice_id],
            |row| row.get(0),
        )?;
        if active_capture {
            return Ok(());
        }
        let snapshots = {
            let mut statement = self.connection.prepare(
                "SELECT ps.proposal_id, ps.relative_path, s.run_id
                 FROM proposal_snapshots ps
                 JOIN proposals p ON p.id = ps.proposal_id
                 JOIN slices s ON s.id = p.slice_id
                 WHERE p.slice_id = ?1
                   AND p.state IN ('superseded', 'applied', 'failed', 'conflict', 'stopped')
                   AND NOT EXISTS (
                       SELECT 1 FROM check_assignments ca
                       JOIN check_attempts a ON a.assignment_id = ca.id
                       WHERE ca.proposal_id = p.id
                         AND (a.state IN ('staging', 'assigned')
                              OR a.workspace_path IS NOT NULL)
                   )
                 ORDER BY ps.proposal_id",
            )?;
            let rows = statement.query_map([slice_id], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, i64>(2)?,
                ))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        for (proposal_id, relative_repository, run_id) in snapshots {
            let reservation = crate::snapshots::stored_proposal_snapshot_reservation(
                &self.runtime,
                &relative_repository,
            );
            let cleanup = reservation.and_then(|reservation| {
                let aliased_claim: bool = self.connection.query_row(
                    "SELECT EXISTS(
                        SELECT 1 FROM operation_claims
                        WHERE kind = 'proposal-snapshot'
                          AND temporary_path = ?1
                     )",
                    [&reservation.relative_container],
                    |row| row.get(0),
                )?;
                if aliased_claim {
                    return Ok(SnapshotCleanup::Ambiguous);
                }
                self.cleanup_final_proposal_snapshot(&reservation)
            });
            if !matches!(
                cleanup,
                Ok(SnapshotCleanup::Missing | SnapshotCleanup::Removed)
            ) {
                let transaction = self.connection.transaction()?;
                let details = serde_json::to_string(&json!({
                    "proposal_id": proposal_id,
                    "relative_path": relative_repository,
                }))?;
                let existing: Option<i64> = transaction
                    .query_row(
                        "SELECT id FROM review_events
                         WHERE proposal_id = ?1 AND kind = 'proposal-snapshot-cleanup'
                               AND state = 'open' AND details = ?2
                         ORDER BY id LIMIT 1",
                        params![proposal_id, details],
                        |row| row.get(0),
                    )
                    .optional()?;
                if existing.is_none() {
                    create_review_event(
                        &transaction,
                        run_id,
                        Some(slice_id),
                        Some(proposal_id),
                        "proposal-snapshot-cleanup",
                        "retained an inactive Proposal Snapshot whose ownership could not be proved",
                        serde_json::from_str(&details)?,
                    )?;
                }
                transaction.commit()?;
                continue;
            }
            let transaction = self.connection.transaction()?;
            transaction.execute(
                "DELETE FROM proposal_snapshot_entries WHERE proposal_id = ?1",
                [proposal_id],
            )?;
            transaction.execute(
                "DELETE FROM proposal_snapshots WHERE proposal_id = ?1",
                [proposal_id],
            )?;
            transaction.execute(
                "UPDATE review_events SET state = 'resolved', resolved_at = ?1
                 WHERE proposal_id = ?2 AND kind = 'proposal-snapshot-cleanup'
                       AND state = 'open'",
                params![now()?, proposal_id],
            )?;
            transaction.commit()?;
        }
        Ok(())
    }

    pub(super) fn cleanup_run_proposal_snapshots(&mut self, run_id: i64) -> Result<()> {
        let slice_ids = {
            let mut statement = self
                .connection
                .prepare("SELECT id FROM slices WHERE run_id = ?1 ORDER BY id")?;
            let rows = statement.query_map([run_id], |row| row.get::<_, i64>(0))?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        for slice_id in slice_ids {
            self.cleanup_inactive_proposal_snapshots(slice_id)?;
        }
        Ok(())
    }

    fn require_worker(&self, slice_id: i64, token: &str, states: &[&str]) -> Result<()> {
        require_state(&self.connection, "slices", slice_id, states)?;
        let expected: Option<String> = self.connection.query_row(
            "SELECT worker_token_hash FROM slices WHERE id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        if expected.as_deref() != Some(hash_bytes(token.as_bytes()).as_str()) {
            return Err(Error::Invalid(
                "worker token does not match the assigned Work Slice".to_owned(),
            ));
        }
        Ok(())
    }

    fn proposal_evidence_for_submission(
        connection: &Connection,
        slice_id: i64,
    ) -> Result<(Vec<EvidenceRecord>, String)> {
        let failing = Self::load_one_evidence(
            connection,
            "SELECT id, kind, command, output, outcome
                 FROM evidence
                 WHERE slice_id = ?1 AND kind = 'failing' AND outcome = 'fail'
                 ORDER BY id LIMIT 1",
            slice_id,
        )?
        .ok_or_else(|| {
            Error::Invalid(format!(
                "Work Slice {slice_id} is missing failing test evidence"
            ))
        })?;
        let watermark: i64 = connection.query_row(
            "SELECT COALESCE(MAX(pe.evidence_id), 0)
             FROM proposal_evidence pe
             JOIN proposals p ON p.id = pe.proposal_id
             WHERE p.slice_id = ?1",
            [slice_id],
            |row| row.get(0),
        )?;
        let (passing, passing_hash): (EvidenceRecord, String) = connection
            .query_row(
                "SELECT e.id, e.kind, e.command, e.output, e.outcome,
                        es.snapshot_hash
                 FROM evidence e
                 JOIN evidence_snapshots es ON es.evidence_id = e.id
                 WHERE e.slice_id = ?1 AND e.kind = 'passing' AND e.outcome = 'pass'
                       AND e.id > ?2 AND es.algorithm = ?3
                 ORDER BY e.id DESC LIMIT 1",
                params![slice_id, watermark, SNAPSHOT_HASH_ALGORITHM],
                |row| {
                    Ok((
                        EvidenceRecord {
                            id: row.get(0)?,
                            kind: row.get(1)?,
                            command: row.get(2)?,
                            output: row.get(3)?,
                            outcome: row.get(4)?,
                        },
                        row.get(5)?,
                    ))
                },
            )
            .optional()?
            .ok_or_else(|| {
                Error::Invalid(format!(
                    "Work Slice {slice_id} is missing passing evidence recorded after proposal evidence watermark {watermark}"
                ))
            })?;
        let (package, package_hash): (EvidenceRecord, String) = connection
            .query_row(
                "SELECT e.id, e.kind, e.command, e.output, e.outcome,
                        es.snapshot_hash
                 FROM evidence e
                 JOIN evidence_snapshots es ON es.evidence_id = e.id
                 WHERE e.slice_id = ?1 AND e.kind = 'package' AND e.outcome = 'pass'
                       AND e.id > ?2 AND es.algorithm = ?3
                 ORDER BY e.id DESC LIMIT 1",
                params![slice_id, passing.id, SNAPSHOT_HASH_ALGORITHM],
                |row| {
                    Ok((
                        EvidenceRecord {
                            id: row.get(0)?,
                            kind: row.get(1)?,
                            command: row.get(2)?,
                            output: row.get(3)?,
                            outcome: row.get(4)?,
                        },
                        row.get(5)?,
                    ))
                },
            )
            .optional()?
            .ok_or_else(|| {
                Error::Invalid(format!(
                    "Work Slice {slice_id} is missing fresh affected-package evidence recorded after passing evidence {}",
                    passing.id
                ))
            })?;
        if passing_hash != package_hash {
            return Err(Error::Invalid(
                "passing and package evidence describe different Worker Copy content".to_owned(),
            ));
        }
        if failing.command != passing.command {
            return Err(Error::Invalid(format!(
                "failing and passing evidence must use the exact same focused command; got {:?} and {:?}",
                failing.command, passing.command
            )));
        }
        Ok((vec![failing, passing, package], passing_hash))
    }

    fn load_one_evidence(
        connection: &Connection,
        sql: &str,
        slice_id: i64,
    ) -> Result<Option<EvidenceRecord>> {
        Ok(connection
            .query_row(sql, [slice_id], |row| {
                Ok(EvidenceRecord {
                    id: row.get(0)?,
                    kind: row.get(1)?,
                    command: row.get(2)?,
                    output: row.get(3)?,
                    outcome: row.get(4)?,
                })
            })
            .optional()?)
    }

    pub(super) fn load_manifest(
        &self,
        slice_id: i64,
        worker_view: bool,
    ) -> Result<BTreeMap<String, Entry>> {
        let mut statement = self.connection.prepare(
            "SELECT path, kind, mode,
                    CASE WHEN ?2 THEN worker_content_hash ELSE content_hash END
             FROM worker_manifest WHERE slice_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map(params![slice_id, worker_view], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, i64>(2)?,
                row.get::<_, String>(3)?,
            ))
        })?;
        let mut entries = BTreeMap::new();
        for row in rows {
            let (path, kind, mode, hash) = row?;
            entries.insert(
                path.clone(),
                Entry {
                    path,
                    kind: EntryKind::parse(&kind)?,
                    mode: u32::try_from(mode)
                        .map_err(|_| Error::Invalid("invalid stored file mode".to_owned()))?,
                    hash,
                    content: None,
                },
            );
        }
        Ok(entries)
    }
}

fn snapshot_copy_problem(problem: CopyProblem) -> Error {
    match problem {
        CopyProblem::ExternalSymlink { path, target } => Error::Invalid(format!(
            "Worker Copy symbolic link {path:?} cannot be snapshot-bound: {target}"
        )),
        CopyProblem::Tool(error) => error,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ProposalEntry;

    #[test]
    fn proposal_hash_changes_with_metadata() {
        let first = ProposalEntry {
            path: "src/lib.rs".to_owned(),
            base_kind: Some(EntryKind::File),
            base_mode: Some(0o644),
            base_hash: Some(hash_bytes(b"old")),
            new_kind: Some(EntryKind::File),
            new_mode: Some(0o644),
            new_hash: Some(hash_bytes(b"new")),
            new_content: Some(b"new".to_vec()),
        };
        let mut second = first.clone();
        second.new_mode = Some(0o755);
        assert_ne!(
            hash_proposal(&[first], "Change behavior", &[]),
            hash_proposal(&[second], "Change behavior", &[])
        );
    }
}
