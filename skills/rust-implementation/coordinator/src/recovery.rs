use super::*;
use crate::check_workspaces::{check_workspace_reservation, CheckWorkspaceCleanup};
use crate::snapshots::{proposal_snapshot_reservation, SnapshotCleanup};

impl Coordinator {
    pub fn recover(&mut self, actor: Actor, owner: &str) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        let mut writer = self.writer_lock(owner)?;
        let mut recovered = self.resume_legacy_worker_imports(true)?;
        recovered.merge(self.recover_locked()?);
        writer.release()?;
        if !recovered.did_work() {
            Ok(ToolResult::new(
                "recover",
                Outcome::Pass,
                "ready",
                "no interrupted file update required recovery",
            )
            .actions(&["apply", "run-show"]))
        } else if !recovered.requires_review() {
            Ok(ToolResult::new(
                "recover",
                Outcome::Pass,
                "ready",
                "completed interrupted stop cleanup",
            )
            .actions(&["run-show"])
            .data(recovered.view()))
        } else {
            Ok(ToolResult::new(
                "recover",
                Outcome::Review,
                "review",
                "restored interrupted file updates; inspect them before continuing",
            )
            .actions(&["review-resolve", "run-show"])
            .data(recovered.view()))
        }
    }
    pub(super) fn writer_lock(&self, owner: &str) -> Result<WriterGuard> {
        let path = self.runtime.join("writer.lock");
        let mut file = OpenOptions::new().read(true).write(true).open(path)?;
        FileExt::lock(&file)?;
        file.set_len(0)?;
        file.write_all(owner.as_bytes())?;
        file.sync_all()?;
        Ok(WriterGuard {
            file,
            released: false,
        })
    }

    pub(super) fn create_recovery(
        &mut self,
        proposal_id: i64,
        owner: &str,
        changes: &[ProposalEntry],
    ) -> Result<i64> {
        let transaction = self.connection.transaction()?;
        transaction.execute(
            "INSERT INTO recoveries(proposal_id, state, owner, created_at)
             VALUES (?1, 'applying', ?2, ?3)",
            params![proposal_id, owner, now()?],
        )?;
        let recovery_id = transaction.last_insert_rowid();
        {
            let mut insert = transaction.prepare(
                "INSERT INTO recovery_files(
                    recovery_id, path, original_kind, original_mode,
                    original_hash, original_content
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            )?;
            for change in changes {
                let entry = inspect_entry(&self.root, &change.path)?;
                insert.execute(params![
                    recovery_id,
                    change.path,
                    entry.as_ref().map(|entry| entry.kind.name()),
                    entry.as_ref().map(|entry| i64::from(entry.mode)),
                    entry.as_ref().map(|entry| entry.hash.as_str()),
                    entry.as_ref().and_then(|entry| entry.content.as_deref())
                ])?;
            }
        }
        transaction.execute(
            "UPDATE proposals SET state = 'applying' WHERE id = ?1",
            [proposal_id],
        )?;
        transaction.commit()?;
        Ok(recovery_id)
    }

    pub(super) fn reset_apply_claim(
        &mut self,
        proposal_id: i64,
        slice_id: i64,
        operation_id: i64,
        state: &str,
    ) -> Result<()> {
        let transaction = self.connection.transaction()?;
        let proposal_changed = transaction.execute(
            "UPDATE proposals SET state = ?1
             WHERE id = ?2 AND state = 'applying'",
            params![state, proposal_id],
        )?;
        let slice_changed = transaction.execute(
            "UPDATE slices SET state = ?1
             WHERE id = ?2 AND current_proposal_id = ?3 AND state = 'applying'",
            params![state, slice_id, proposal_id],
        )?;
        if proposal_changed != 1 || slice_changed != 1 {
            return Err(Error::Invalid(
                "could not reset a provisional apply claim after a tool error".to_owned(),
            ));
        }
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        transaction.commit()?;
        Ok(())
    }

    pub(super) fn reset_run_operation(
        &mut self,
        run_id: i64,
        operation_id: i64,
        claimed_state: &str,
        reset_state: &str,
    ) -> Result<()> {
        let transaction = self.connection.transaction()?;
        let changed = transaction.execute(
            "UPDATE runs SET state = ?1 WHERE id = ?2 AND state = ?3",
            params![reset_state, run_id, claimed_state],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "could not reset an interrupted Run operation after a tool error".to_owned(),
            ));
        }
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        transaction.commit()?;
        Ok(())
    }
    pub(super) fn recover_locked(&mut self) -> Result<RecoveryReport> {
        let mut report = self.resume_legacy_worker_imports(false)?;
        report.cleaned_cargo_cache_run_ids = self.recover_cargo_caches_locked()?;
        report.rebuilt_run_context_ids = self.recover_run_contexts_locked()?;
        let mut statement = self
            .connection
            .prepare("SELECT id, proposal_id FROM recoveries ORDER BY id")?;
        let rows =
            statement.query_map([], |row| Ok((row.get::<_, i64>(0)?, row.get::<_, i64>(1)?)))?;
        let pending = rows.collect::<std::result::Result<Vec<_>, _>>()?;
        drop(statement);
        for (recovery_id, proposal_id) in pending {
            if let Some(event_id) = self.restore_recovery(recovery_id, "review")? {
                report.review_event_ids.push(event_id);
            }
            report.proposal_ids.push(proposal_id);
        }

        let mut statement = self.connection.prepare(
            "SELECT id, kind, run_id, slice_id, proposal_id, attempt_id,
                    temporary_path, ownership_nonce
             FROM operation_claims ORDER BY id",
        )?;
        let rows = statement.query_map([], |row| {
            Ok((
                row.get::<_, i64>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, Option<i64>>(2)?,
                row.get::<_, Option<i64>>(3)?,
                row.get::<_, Option<i64>>(4)?,
                row.get::<_, Option<i64>>(5)?,
                row.get::<_, Option<String>>(6)?,
                row.get::<_, Option<String>>(7)?,
            ))
        })?;
        let operations = rows.collect::<std::result::Result<Vec<_>, _>>()?;
        drop(statement);
        for (
            operation_id,
            kind,
            run_id,
            slice_id,
            proposal_id,
            attempt_id,
            temporary_path,
            ownership_nonce,
        ) in operations
        {
            if kind == "legacy-worker-import" {
                // The importer either completed this claim or retained it with
                // a review event. Generic recovery must never second-guess it.
                continue;
            }
            if kind == "check-workspace" {
                let run_id = run_id.ok_or_else(|| {
                    Error::Invalid("check-workspace operation is missing its Run".to_owned())
                })?;
                let slice_id = slice_id.ok_or_else(|| {
                    Error::Invalid("check-workspace operation is missing its Work Slice".to_owned())
                })?;
                let proposal_id = proposal_id.ok_or_else(|| {
                    Error::Invalid("check-workspace operation is missing its proposal".to_owned())
                })?;
                let attempt_id = attempt_id.ok_or_else(|| {
                    Error::Invalid("check-workspace operation is missing its attempt".to_owned())
                })?;
                let scoped: bool = self.connection.query_row(
                    "SELECT EXISTS(
                        SELECT 1 FROM check_attempts t
                        JOIN check_assignments a ON a.id = t.assignment_id
                        JOIN proposals p ON p.id = a.proposal_id
                        JOIN slices s ON s.id = p.slice_id
                        WHERE t.id = ?1 AND p.id = ?2 AND s.id = ?3
                              AND s.run_id = ?4
                     )",
                    params![attempt_id, proposal_id, slice_id, run_id],
                    |row| row.get(0),
                )?;
                if !scoped {
                    return Err(Error::Invalid(format!(
                        "check-workspace operation {operation_id} does not match its attempt scope"
                    )));
                }
                let relative = temporary_path.as_deref().ok_or_else(|| {
                    Error::Invalid(
                        "check-workspace operation is missing its runtime path".to_owned(),
                    )
                })?;
                let nonce = ownership_nonce.as_deref().ok_or_else(|| {
                    Error::Invalid(
                        "check-workspace operation is missing its ownership nonce".to_owned(),
                    )
                })?;
                let reservation = check_workspace_reservation(
                    &self.runtime,
                    operation_id,
                    attempt_id,
                    relative,
                    nonce,
                )?;
                let cleanup = self.abandon_check_workspace_preparation(
                    &reservation,
                    "recovery aborted an interrupted Checker Workspace",
                )?;
                let details = serde_json::to_string(&json!({
                    "operation_id": operation_id,
                    "attempt_id": attempt_id,
                    "relative_path": relative,
                }))?;
                if cleanup == CheckWorkspaceCleanup::Ambiguous {
                    let transaction = self
                        .connection
                        .transaction_with_behavior(TransactionBehavior::Immediate)?;
                    let existing: Option<i64> = transaction
                        .query_row(
                            "SELECT id FROM review_events
                         WHERE run_id = ?1 AND slice_id = ?2 AND proposal_id = ?3
                               AND kind = 'check-workspace-ambiguous'
                               AND state = 'open' AND details = ?4
                         ORDER BY id LIMIT 1",
                            params![run_id, slice_id, proposal_id, details],
                            |row| row.get(0),
                        )
                        .optional()?;
                    let event_id = match existing {
                        Some(event_id) => event_id,
                        None => create_review_event(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            Some(proposal_id),
                            "check-workspace-ambiguous",
                            "retained an interrupted Checker Workspace whose ownership could not be proved",
                            serde_json::from_str(&details)?,
                        )?,
                    };
                    transaction.commit()?;
                    report.review_event_ids.push(event_id);
                } else {
                    self.connection.execute(
                        "UPDATE review_events SET state = 'resolved', resolved_at = ?1
                         WHERE run_id = ?2 AND slice_id = ?3 AND proposal_id = ?4
                               AND kind = 'check-workspace-ambiguous'
                               AND state = 'open' AND details = ?5",
                        params![now()?, run_id, slice_id, proposal_id, details],
                    )?;
                    report.aborted_check_attempt_ids.push(attempt_id);
                }
                continue;
            }
            if kind == "proposal-snapshot" {
                let run_id = run_id.ok_or_else(|| {
                    Error::Invalid("proposal-snapshot operation is missing its Run".to_owned())
                })?;
                let slice_id = slice_id.ok_or_else(|| {
                    Error::Invalid(
                        "proposal-snapshot operation is missing its Work Slice".to_owned(),
                    )
                })?;
                let relative = temporary_path.as_deref().ok_or_else(|| {
                    Error::Invalid(
                        "proposal-snapshot operation is missing its runtime path".to_owned(),
                    )
                })?;
                let nonce = ownership_nonce.as_deref().ok_or_else(|| {
                    Error::Invalid(
                        "proposal-snapshot operation is missing its ownership nonce".to_owned(),
                    )
                })?;
                let reservation =
                    proposal_snapshot_reservation(&self.runtime, operation_id, relative, nonce)?;
                if self.cleanup_proposal_snapshot_reservation(&reservation)?
                    == SnapshotCleanup::Ambiguous
                {
                    let transaction = self
                        .connection
                        .transaction_with_behavior(TransactionBehavior::Immediate)?;
                    let details = serde_json::to_string(&json!({
                        "operation_id": operation_id,
                        "relative_path": relative,
                    }))?;
                    let existing: Option<i64> = transaction
                        .query_row(
                            "SELECT id FROM review_events
                             WHERE run_id = ?1 AND slice_id = ?2
                                   AND proposal_id IS NULL
                                   AND kind = 'proposal-snapshot-ambiguous'
                                   AND state = 'open' AND details = ?3
                             ORDER BY id LIMIT 1",
                            params![run_id, slice_id, details],
                            |row| row.get(0),
                        )
                        .optional()?;
                    let event_id = match existing {
                        Some(event_id) => event_id,
                        None => create_review_event(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            None,
                            "proposal-snapshot-ambiguous",
                            "retained an interrupted Proposal Snapshot whose ownership could not be proved",
                            serde_json::from_str(&details)?,
                        )?,
                    };
                    transaction.commit()?;
                    report.review_event_ids.push(event_id);
                    continue;
                }
                let transaction = self
                    .connection
                    .transaction_with_behavior(TransactionBehavior::Immediate)?;
                let preparation_id: Option<i64> = transaction
                    .query_row(
                        "SELECT id FROM proposal_preparations WHERE operation_id = ?1",
                        [operation_id],
                        |row| row.get(0),
                    )
                    .optional()?;
                if let Some(preparation_id) = preparation_id {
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
                    report
                        .discarded_proposal_preparation_ids
                        .push(preparation_id);
                }
                transaction.execute(
                    "DELETE FROM operation_claims WHERE id = ?1 AND kind = 'proposal-snapshot'",
                    [operation_id],
                )?;
                let ambiguity_details = serde_json::to_string(&json!({
                    "operation_id": operation_id,
                    "relative_path": relative,
                }))?;
                transaction.execute(
                    "UPDATE review_events SET state = 'resolved', resolved_at = ?1
                     WHERE run_id = ?2 AND slice_id = ?3
                           AND proposal_id IS NULL
                           AND kind = 'proposal-snapshot-ambiguous'
                           AND state = 'open' AND details = ?4",
                    params![now()?, run_id, slice_id, ambiguity_details],
                )?;
                transaction.commit()?;
                continue;
            }
            match kind.as_str() {
                "worker-copy" | "apply-validation" | "final-verification" | "run-baseline" => {
                    let relative = temporary_path.as_deref().ok_or_else(|| {
                        Error::Invalid(format!("{kind} operation is missing its owned path"))
                    })?;
                    let nonce = ownership_nonce.as_deref().ok_or_else(|| {
                        Error::Invalid(format!("{kind} operation is missing its ownership nonce"))
                    })?;
                    let reservation = self.reservation_from_parts(operation_id, relative, nonce)?;
                    if self.cleanup_owned_reservation(&reservation)? == OwnedCleanup::Ambiguous {
                        let transaction = self
                            .connection
                            .transaction_with_behavior(TransactionBehavior::Immediate)?;
                        let event_run = run_id.ok_or_else(|| {
                            Error::Invalid(format!("ambiguous {kind} operation is missing its Run"))
                        })?;
                        let details = json!({
                            "operation_id": operation_id,
                            "kind": kind,
                            "relative_path": relative,
                        });
                        let details_text = serde_json::to_string(&details)?;
                        let existing_event_id: Option<i64> = transaction
                            .query_row(
                                "SELECT id FROM review_events
                                 WHERE state = 'open'
                                   AND run_id = ?1
                                   AND slice_id IS ?2
                                   AND proposal_id IS ?3
                                   AND kind = 'owned-path-ambiguous'
                                   AND details = ?4
                                 ORDER BY id LIMIT 1",
                                params![event_run, slice_id, proposal_id, details_text],
                                |row| row.get(0),
                            )
                            .optional()?;
                        let event_id = match existing_event_id {
                            Some(event_id) => event_id,
                            None => create_review_event(
                                &transaction,
                                event_run,
                                slice_id,
                                proposal_id,
                                "owned-path-ambiguous",
                                "retained an operation path whose ownership could not be proved",
                                details,
                            )?,
                        };
                        report.review_event_ids.push(event_id);
                        transaction.commit()?;
                        continue;
                    }
                }
                "run-stop" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("run-stop operation is missing its Run".to_owned())
                    })?;
                    for copy in self.worker_copies_for_run(run_id)? {
                        self.remove_worker_copy_path(&copy)?;
                    }
                }
                _ => {
                    return Err(Error::Invalid(format!(
                        "unknown durable operation kind {kind:?}"
                    )));
                }
            }

            let transaction = self
                .connection
                .transaction_with_behavior(TransactionBehavior::Immediate)?;
            match kind.as_str() {
                "worker-copy" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("worker-copy operation is missing its Run".to_owned())
                    })?;
                    let slice_id = slice_id.ok_or_else(|| {
                        Error::Invalid("worker-copy operation is missing its Work Slice".to_owned())
                    })?;
                    let state: String = transaction.query_row(
                        "SELECT state FROM slices WHERE id = ?1",
                        [slice_id],
                        |row| row.get(0),
                    )?;
                    if state == "snapshotting" {
                        let changed = transaction.execute(
                            "UPDATE slices SET state = 'approved'
                             WHERE id = ?1 AND state = 'snapshotting'",
                            [slice_id],
                        )?;
                        if changed != 1 {
                            return Err(Error::Invalid(
                                "interrupted Worker Copy claim changed during recovery".to_owned(),
                            ));
                        }
                        let event_id = create_review_event(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            None,
                            "interrupted-worker-copy",
                            "discarded an interrupted Worker Copy",
                            json!({"operation_id": operation_id}),
                        )?;
                        report.review_event_ids.push(event_id);
                        record_history(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            None,
                            "slice",
                            Some("snapshotting"),
                            "approved",
                            "discarded an interrupted Worker Copy",
                        )?;
                    }
                }
                "apply-validation" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("apply operation is missing its Run".to_owned())
                    })?;
                    let slice_id = slice_id.ok_or_else(|| {
                        Error::Invalid("apply operation is missing its Work Slice".to_owned())
                    })?;
                    let proposal_id = proposal_id.ok_or_else(|| {
                        Error::Invalid("apply operation is missing its proposal".to_owned())
                    })?;
                    let (proposal_state, slice_state, current): (String, String, Option<i64>) =
                        transaction.query_row(
                            "SELECT p.state, s.state, s.current_proposal_id
                         FROM proposals p JOIN slices s ON s.id = p.slice_id
                         WHERE p.id = ?1 AND s.id = ?2",
                            params![proposal_id, slice_id],
                            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
                        )?;
                    if proposal_state == "applying"
                        && slice_state == "applying"
                        && current == Some(proposal_id)
                    {
                        transaction.execute(
                            "UPDATE proposals SET state = 'review'
                             WHERE id = ?1 AND state = 'applying'",
                            [proposal_id],
                        )?;
                        transaction.execute(
                            "UPDATE slices SET state = 'review'
                             WHERE id = ?1 AND current_proposal_id = ?2
                                   AND state = 'applying'",
                            params![slice_id, proposal_id],
                        )?;
                        let event_id = create_review_event(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            Some(proposal_id),
                            "interrupted-apply-validation",
                            "discarded an interrupted Verification Copy before Main was changed",
                            json!({"operation_id": operation_id}),
                        )?;
                        report.proposal_ids.push(proposal_id);
                        report.review_event_ids.push(event_id);
                        record_history(
                            &transaction,
                            run_id,
                            Some(slice_id),
                            Some(proposal_id),
                            "proposal",
                            Some("applying"),
                            "review",
                            "discarded an interrupted Verification Copy before Main was changed",
                        )?;
                    }
                }
                "final-verification" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("final-verification operation is missing its Run".to_owned())
                    })?;
                    let state: String = transaction.query_row(
                        "SELECT state FROM runs WHERE id = ?1",
                        [run_id],
                        |row| row.get(0),
                    )?;
                    if state == "verifying" {
                        transaction.execute(
                            "UPDATE runs SET state = 'review'
                             WHERE id = ?1 AND state = 'verifying'",
                            [run_id],
                        )?;
                        let event_id = create_review_event(
                            &transaction,
                            run_id,
                            None,
                            None,
                            "interrupted-final-verification",
                            "discarded an interrupted final Verification Copy",
                            json!({"operation_id": operation_id}),
                        )?;
                        report.review_event_ids.push(event_id);
                        record_history(
                            &transaction,
                            run_id,
                            None,
                            None,
                            "run",
                            Some("verifying"),
                            "review",
                            "discarded an interrupted final Verification Copy",
                        )?;
                    }
                }
                "run-baseline" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("baseline operation is missing its Run".to_owned())
                    })?;
                    let state: String = transaction.query_row(
                        "SELECT state FROM runs WHERE id = ?1",
                        [run_id],
                        |row| row.get(0),
                    )?;
                    if state == "baselining" {
                        transaction.execute(
                            "UPDATE runs SET state = 'baseline-review'
                             WHERE id = ?1 AND state = 'baselining'",
                            [run_id],
                        )?;
                        let event_id = create_review_event(
                            &transaction,
                            run_id,
                            None,
                            None,
                            "interrupted-baseline-verification",
                            "discarded an interrupted baseline Verification Copy",
                            json!({"operation_id": operation_id}),
                        )?;
                        report.review_event_ids.push(event_id);
                        record_history(
                            &transaction,
                            run_id,
                            None,
                            None,
                            "run",
                            Some("baselining"),
                            "baseline-review",
                            "discarded an interrupted baseline Verification Copy",
                        )?;
                    }
                }
                "run-stop" => {
                    let run_id = run_id.ok_or_else(|| {
                        Error::Invalid("run-stop operation is missing its Run".to_owned())
                    })?;
                    let state: String = transaction.query_row(
                        "SELECT state FROM runs WHERE id = ?1",
                        [run_id],
                        |row| row.get(0),
                    )?;
                    if state == "stopping" {
                        stop_unfinished_run_children(&transaction, run_id)?;
                        transaction.execute(
                            "UPDATE proposal_files SET new_content = NULL
                             WHERE proposal_id IN (
                                SELECT p.id FROM proposals p
                                JOIN slices s ON s.id = p.slice_id
                                WHERE s.run_id = ?1
                             )",
                            [run_id],
                        )?;
                        transaction.execute(
                            "UPDATE slices
                             SET worker_copy = NULL, worker_token_hash = NULL
                             WHERE run_id = ?1",
                            [run_id],
                        )?;
                        transaction.execute(
                            "UPDATE runs SET state = 'stopped', finished_at = ?1
                             WHERE id = ?2 AND state = 'stopping'",
                            params![now()?, run_id],
                        )?;
                        report.completed_stop_run_ids.push(run_id);
                        record_history(
                            &transaction,
                            run_id,
                            None,
                            None,
                            "run",
                            Some("stopping"),
                            "stopped",
                            "completed an interrupted stop",
                        )?;
                    }
                }
                _ => unreachable!("operation kind was validated before transaction"),
            }
            transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            transaction.commit()?;
            if kind == "run-stop" {
                if let Some(run_id) = run_id {
                    let _ = self.cleanup_run_check_workspaces(run_id);
                    let _ = self.cleanup_run_proposal_snapshots(run_id);
                    let _ = self.cleanup_run_context(run_id);
                    self.cleanup_run_cargo_cache(run_id)?;
                }
            }
        }
        let terminal_attempts = {
            let mut statement = self.connection.prepare(
                "SELECT t.id, s.run_id, p.slice_id, p.id
                 FROM check_attempts t
                 JOIN check_assignments a ON a.id = t.assignment_id
                 JOIN proposals p ON p.id = a.proposal_id
                 JOIN slices s ON s.id = p.slice_id
                 WHERE t.workspace_path IS NOT NULL
                       AND t.state IN ('revoked', 'submitted', 'aborted')
                 ORDER BY t.id",
            )?;
            let rows = statement.query_map([], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, i64>(1)?,
                    row.get::<_, i64>(2)?,
                    row.get::<_, i64>(3)?,
                ))
            })?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        for (attempt_id, run_id, slice_id, proposal_id) in terminal_attempts {
            let cleanup = self.cleanup_check_workspace(attempt_id);
            if !matches!(
                cleanup,
                Ok(CheckWorkspaceCleanup::Missing | CheckWorkspaceCleanup::Removed)
            ) {
                let transaction = self.connection.transaction()?;
                let details = serde_json::to_string(&json!({"attempt_id": attempt_id}))?;
                let existing: Option<i64> = transaction
                    .query_row(
                        "SELECT id FROM review_events
                     WHERE run_id = ?1 AND slice_id = ?2 AND proposal_id = ?3
                           AND kind = 'check-workspace-cleanup'
                           AND state = 'open' AND details = ?4
                     ORDER BY id LIMIT 1",
                        params![run_id, slice_id, proposal_id, details],
                        |row| row.get(0),
                    )
                    .optional()?;
                let event_id = match existing {
                    Some(event_id) => event_id,
                    None => create_review_event(
                        &transaction,
                        run_id,
                        Some(slice_id),
                        Some(proposal_id),
                        "check-workspace-cleanup",
                        "retained a terminal Checker Workspace whose owned path could not be safely removed",
                        serde_json::from_str(&details)?,
                    )?,
                };
                transaction.commit()?;
                report.review_event_ids.push(event_id);
            } else {
                self.connection.execute(
                    "UPDATE review_events SET state = 'resolved', resolved_at = ?1
                     WHERE proposal_id = ?2 AND kind = 'check-workspace-cleanup'
                           AND state = 'open' AND details = ?3",
                    params![
                        now()?,
                        proposal_id,
                        serde_json::to_string(&json!({"attempt_id": attempt_id}))?
                    ],
                )?;
                report.cleaned_check_attempt_ids.push(attempt_id);
            }
        }
        // Terminal state transitions are committed before filesystem cleanup.
        // This sweep closes the intentional crash window for every caller,
        // including commands that died after committing but before removing a
        // Proposal Snapshot.
        let slice_ids = {
            let mut statement = self
                .connection
                .prepare("SELECT id FROM slices ORDER BY id")?;
            let rows = statement.query_map([], |row| row.get::<_, i64>(0))?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        for slice_id in slice_ids {
            self.cleanup_inactive_proposal_snapshots(slice_id)?;
        }
        let maintenance_events = {
            let mut statement = self.connection.prepare(
                "SELECT id FROM review_events
                 WHERE state = 'open' AND kind IN (
                    'proposal-snapshot-cleanup', 'proposal-snapshot-ambiguous'
                 ) ORDER BY id",
            )?;
            let rows = statement.query_map([], |row| row.get::<_, i64>(0))?;
            rows.collect::<std::result::Result<Vec<_>, _>>()?
        };
        report.review_event_ids.extend(maintenance_events);
        report.review_event_ids.sort_unstable();
        report.review_event_ids.dedup();
        let rebuilt_after_recovery = self.recover_run_contexts_locked()?;
        report
            .rebuilt_run_context_ids
            .extend(rebuilt_after_recovery);
        report.rebuilt_run_context_ids.sort_unstable();
        report.rebuilt_run_context_ids.dedup();
        let cleaned_caches = self.recover_cargo_caches_locked()?;
        report.cleaned_cargo_cache_run_ids.extend(cleaned_caches);
        report.cleaned_cargo_cache_run_ids.sort_unstable();
        report.cleaned_cargo_cache_run_ids.dedup();
        Ok(report)
    }

    pub(super) fn restore_recovery(
        &mut self,
        recovery_id: i64,
        final_state: &str,
    ) -> Result<Option<i64>> {
        if !matches!(final_state, "failed" | "review") {
            return Err(Error::Invalid(
                "recovery final state must be failed or review".to_owned(),
            ));
        }
        self.connection.execute(
            "UPDATE recoveries SET state = 'restoring' WHERE id = ?1",
            [recovery_id],
        )?;
        let originals = self.load_recovery_files(recovery_id)?;
        restore_entries(&self.root, &originals)?;
        for original in &originals {
            let actual = inspect_entry(&self.root, &original.path)?;
            if !entry_matches(
                actual.as_ref(),
                original.new_kind.as_ref(),
                original.new_mode,
                original.new_hash.as_deref(),
            ) {
                return Err(Error::Invalid(format!(
                    "restoration verification failed for {:?}; recovery remains pending",
                    original.path
                )));
            }
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (proposal_id, slice_id, run_id): (i64, i64, i64) = transaction.query_row(
            "SELECT r.proposal_id, p.slice_id, s.run_id
             FROM recoveries r
             JOIN proposals p ON p.id = r.proposal_id
             JOIN slices s ON s.id = p.slice_id
             WHERE r.id = ?1",
            [recovery_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )?;
        let proposal_changed = transaction.execute(
            "UPDATE proposals SET state = ?1
             WHERE id = ?2 AND state IN ('applying', 'review', 'failed')",
            params![final_state, proposal_id],
        )?;
        let slice_changed = transaction.execute(
            "UPDATE slices SET state = ?1
             WHERE id = ?2 AND current_proposal_id = ?3
                   AND state IN ('applying', 'review', 'failed')",
            params![final_state, slice_id, proposal_id],
        )?;
        if proposal_changed != 1 || slice_changed != 1 {
            return Err(Error::Invalid(
                "workflow state changed while recovery was pending; recovery record was retained"
                    .to_owned(),
            ));
        }
        let review_event_id = if final_state == "review" {
            Some(create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "interrupted-apply-recovery",
                "restored an interrupted Provisional Apply",
                json!({"recovery_id": recovery_id}),
            )?)
        } else {
            None
        };
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "recovery",
            Some("applying"),
            final_state,
            "restored and verified every affected path",
        )?;
        transaction.execute(
            "DELETE FROM recovery_files WHERE recovery_id = ?1",
            [recovery_id],
        )?;
        transaction.execute("DELETE FROM recoveries WHERE id = ?1", [recovery_id])?;
        transaction.commit()?;
        if final_state == "failed" {
            let _ = self.cleanup_proposal_check_workspaces(proposal_id);
            let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
        }
        Ok(review_event_id)
    }

    fn load_recovery_files(&self, recovery_id: i64) -> Result<Vec<ProposalEntry>> {
        let mut statement = self.connection.prepare(
            "SELECT path, original_kind, original_mode, original_hash, original_content
             FROM recovery_files WHERE recovery_id = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([recovery_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, Option<String>>(1)?,
                row.get::<_, Option<i64>>(2)?,
                row.get::<_, Option<String>>(3)?,
                row.get::<_, Option<Vec<u8>>>(4)?,
            ))
        })?;
        let mut entries = Vec::new();
        for row in rows {
            let (path, kind, mode, hash, content) = row?;
            entries.push(ProposalEntry {
                path,
                base_kind: None,
                base_mode: None,
                base_hash: None,
                new_kind: kind.map(|kind| EntryKind::parse(&kind)).transpose()?,
                new_mode: optional_mode(mode)?,
                new_hash: hash,
                new_content: content,
            });
        }
        Ok(entries)
    }

    pub(super) fn worker_copies_for_run(&self, run_id: i64) -> Result<Vec<PathBuf>> {
        let mut statement = self.connection.prepare(
            "SELECT worker_copy FROM slices
             WHERE run_id = ?1 AND worker_copy IS NOT NULL",
        )?;
        let rows = statement.query_map([run_id], |row| row.get::<_, String>(0))?;
        rows.collect::<std::result::Result<Vec<_>, _>>()?
            .into_iter()
            .map(|stored| self.resolve_worker_copy(&stored))
            .collect()
    }

    pub(super) fn remove_worker_copy_path(&self, repository: &Path) -> Result<()> {
        let container = repository.parent().ok_or_else(|| {
            Error::Invalid("Worker Copy repository path has no reservation container".to_owned())
        })?;
        let relative = container
            .strip_prefix(&self.temp_parent)
            .map_err(|_| Error::Invalid("Worker Copy is outside its owned parent".to_owned()))?
            .to_str()
            .ok_or_else(|| Error::Invalid("Worker Copy path is not UTF-8".to_owned()))?;
        let (operation, nonce) = parse_claim_container(relative)?;
        let reservation = self.reservation_from_parts(operation, relative, nonce)?;
        match self.cleanup_owned_reservation(&reservation)? {
            OwnedCleanup::Missing | OwnedCleanup::Removed => Ok(()),
            OwnedCleanup::Ambiguous => Err(Error::Invalid(format!(
                "refusing to remove Worker Copy {}; ownership could not be proved",
                repository.display()
            ))),
        }
    }
}

pub(super) struct WriterGuard {
    file: File,
    released: bool,
}

impl WriterGuard {
    pub(super) fn release(&mut self) -> Result<()> {
        if !self.released {
            self.file.set_len(0)?;
            FileExt::unlock(&self.file)?;
            self.released = true;
        }
        Ok(())
    }
}

impl Drop for WriterGuard {
    fn drop(&mut self) {
        if !self.released {
            // Best effort is sufficient in Drop: the OS releases the lock even
            // if clearing diagnostic text fails, but stale ownership text must
            // not be the normal result of an early return.
            let _ = self.file.set_len(0);
            let _ = FileExt::unlock(&self.file);
        }
    }
}
