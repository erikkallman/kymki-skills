use super::*;

enum ApplyCheckExecution {
    Completed(Output, EvidenceReference),
    Unavailable(EvidenceReference),
}

impl Coordinator {
    pub fn apply_proposal(
        &mut self,
        actor: Actor,
        proposal_id: i64,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        require_state(&self.connection, "proposals", proposal_id, &["ready"])?;
        let mut writer = self.writer_lock(owner)?;
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            writer.release()?;
            return Ok(ToolResult::new(
                "apply",
                Outcome::Review,
                "review",
                "restored an interrupted change before applying another proposal",
            )
            .id("proposal_id", proposal_id)
            .actions(&["run-show", "review-resolve"])
            .data(recovered.view()));
        }
        let claim = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (slice_id, run_id, proposal_state, current, run_state): (
            i64,
            i64,
            String,
            Option<i64>,
            String,
        ) = claim.query_row(
            "SELECT p.slice_id, s.run_id, p.state, s.current_proposal_id,
                        r.state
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
                ))
            },
        )?;
        if proposal_state != "ready" || current != Some(proposal_id) || run_state != "active" {
            return Err(Error::Invalid(
                "proposal is no longer the current ready generation after acquiring the Writer Lock"
                    .to_owned(),
            ));
        }
        ensure_no_open_review(&claim, Some(run_id), Some(slice_id), Some(proposal_id))?;
        let proposal_changed = claim.execute(
            "UPDATE proposals SET state = 'applying'
             WHERE id = ?1 AND state = 'ready'",
            [proposal_id],
        )?;
        let slice_changed = claim.execute(
            "UPDATE slices SET state = 'applying'
             WHERE id = ?1 AND current_proposal_id = ?2 AND state = 'ready'",
            params![slice_id, proposal_id],
        )?;
        if proposal_changed != 1 || slice_changed != 1 {
            return Err(Error::Invalid(
                "proposal apply claim lost a concurrent state change".to_owned(),
            ));
        }
        let mut reservation = insert_owned_claim(
            &claim,
            &self.temp_parent,
            "apply-validation",
            Some(run_id),
            Some(slice_id),
            Some(proposal_id),
        )?;
        claim.commit()?;
        let operation_id = reservation.operation_id;
        test_crash_after_apply_claim();
        let entries = self.load_proposal_files(proposal_id)?;
        if let Some(message) = self.find_conflict(slice_id, &entries)? {
            let worker_copy: Option<String> = self.connection.query_row(
                "SELECT worker_copy FROM slices WHERE id = ?1",
                [slice_id],
                |row| row.get(0),
            )?;
            if let Some(path) = worker_copy.as_deref() {
                self.remove_worker_copy_path(&self.resolve_worker_copy(path)?)?;
            }
            let transaction = self.connection.transaction()?;
            transaction.execute(
                "UPDATE proposals SET state = 'conflict' WHERE id = ?1",
                [proposal_id],
            )?;
            transaction.execute(
                "UPDATE proposal_files SET new_content = NULL WHERE proposal_id = ?1",
                [proposal_id],
            )?;
            transaction.execute(
                "DELETE FROM worker_manifest WHERE slice_id = ?1",
                [slice_id],
            )?;
            transaction.execute(
                "UPDATE slices
                 SET state = 'approved', worker_copy = NULL, worker_token_hash = NULL
                 WHERE id = ?1",
                [slice_id],
            )?;
            transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            let event_id = create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "apply-conflict",
                &message,
                json!({"requires_fresh_worker_copy": true}),
            )?;
            transaction.commit()?;
            let _ = self.cleanup_proposal_check_workspaces(proposal_id);
            let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
            writer.release()?;
            return Ok(
                ToolResult::new("apply", Outcome::Review, "approved", message)
                    .id("slice_id", slice_id)
                    .id("proposal_id", proposal_id)
                    .id("review_event_id", event_id)
                    .actions(&["review-resolve", "run-show"]),
            );
        }
        let (compiler_check, focused_test): (String, String) = self.connection.query_row(
            "SELECT compiler_check, focused_test FROM slices WHERE id = ?1",
            [slice_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        self.prepare_owned_reservation(&mut reservation)?;
        let verification_copy = reservation.repository.clone();
        let copy_result = copy_repository(&self.root, &verification_copy);
        let mut workflow = match copy_result {
            Ok(_) => match apply_entries(&verification_copy, &entries) {
                Ok(()) => None,
                Err(error) => Some((
                    Outcome::Fail,
                    format!("proposal could not be applied to its Verification Copy: {error}"),
                )),
            },
            Err(CopyProblem::ExternalSymlink { path, target }) => Some((
                Outcome::Review,
                format!("verification copy cannot safely isolate symbolic link {path:?}: {target}"),
            )),
            Err(CopyProblem::Tool(error)) => {
                self.cleanup_verification_reservation(&reservation)?;
                self.reset_apply_claim(proposal_id, slice_id, operation_id, "ready")?;
                writer.release()?;
                return Err(error);
            }
        };
        let mut apply_evidence_refs = Vec::new();
        if workflow.is_none() {
            for (kind, command, failure_message, unavailable_message) in [
                (
                    "compiler",
                    compiler_check.as_str(),
                    "compiler check failed in the combined proposal",
                    "compiler check could not be started in the Verification Copy",
                ),
                (
                    "clippy",
                    "cargo clippy --workspace --all-targets -- -D warnings",
                    "warning-strict Clippy check failed in the combined proposal",
                    "warning-strict Clippy check could not be started in the Verification Copy",
                ),
                (
                    "docs",
                    "cargo test --doc",
                    "documentation tests failed in the combined proposal",
                    "documentation tests could not be started in the Verification Copy",
                ),
                (
                    "focused",
                    focused_test.as_str(),
                    "focused test failed in the combined proposal",
                    "focused test could not be started in the Verification Copy",
                ),
            ] {
                let execution = match self.execute_apply_check(
                    proposal_id,
                    kind,
                    command,
                    &verification_copy,
                ) {
                    Ok(execution) => execution,
                    Err(error) => {
                        self.cleanup_verification_reservation(&reservation)?;
                        self.reset_apply_claim(proposal_id, slice_id, operation_id, "ready")?;
                        writer.release()?;
                        return Err(error);
                    }
                };
                match execution {
                    ApplyCheckExecution::Completed(output, evidence_ref)
                        if output.status.success() =>
                    {
                        apply_evidence_refs.push(evidence_ref);
                    }
                    ApplyCheckExecution::Completed(_, evidence_ref) => {
                        apply_evidence_refs.push(evidence_ref);
                        workflow = Some((Outcome::Fail, failure_message.to_owned()));
                        break;
                    }
                    ApplyCheckExecution::Unavailable(evidence_ref) => {
                        apply_evidence_refs.push(evidence_ref);
                        workflow = Some((Outcome::Review, unavailable_message.to_owned()));
                        break;
                    }
                }
            }
        }
        if let Some((outcome, message)) = workflow {
            self.cleanup_verification_reservation(&reservation)?;
            let state = if outcome == Outcome::Fail {
                "failed"
            } else {
                "review"
            };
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
                    "workflow changed while Verification Copy results were recorded".to_owned(),
                ));
            }
            transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            let event_id = if outcome == Outcome::Review {
                let event_id = create_review_event(
                    &transaction,
                    run_id,
                    Some(slice_id),
                    Some(proposal_id),
                    "apply-verification",
                    &message,
                    json!({}),
                )?;
                Some(event_id)
            } else {
                None
            };
            record_history(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "proposal",
                Some("applying"),
                state,
                &message,
            )?;
            transaction.commit()?;
            if outcome == Outcome::Fail {
                let _ = self.cleanup_proposal_check_workspaces(proposal_id);
                let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
            }
            writer.release()?;
            let actions: &[&str] = if outcome == Outcome::Fail {
                &["evidence-record", "proposal-submit"]
            } else {
                &["review-resolve"]
            };
            let mut result = ToolResult::new("apply", outcome, state, message)
                .id("slice_id", slice_id)
                .id("proposal_id", proposal_id)
                .actions(actions);
            if let Some(event_id) = event_id {
                result = result.id("review_event_id", event_id);
            }
            result.evidence_refs = apply_evidence_refs;
            return Ok(result);
        }
        if let Some(message) = self.find_conflict(slice_id, &entries)? {
            self.cleanup_verification_reservation(&reservation)?;
            let worker_copy: Option<String> = self.connection.query_row(
                "SELECT worker_copy FROM slices WHERE id = ?1",
                [slice_id],
                |row| row.get(0),
            )?;
            if let Some(path) = worker_copy.as_deref() {
                self.remove_worker_copy_path(&self.resolve_worker_copy(path)?)?;
            }
            let transaction = self.connection.transaction()?;
            transaction.execute(
                "UPDATE proposals SET state = 'conflict'
                 WHERE id = ?1 AND state = 'applying'",
                [proposal_id],
            )?;
            transaction.execute(
                "UPDATE proposal_files SET new_content = NULL WHERE proposal_id = ?1",
                [proposal_id],
            )?;
            transaction.execute(
                "DELETE FROM worker_manifest WHERE slice_id = ?1",
                [slice_id],
            )?;
            transaction.execute(
                "UPDATE slices
                 SET state = 'approved', worker_copy = NULL, worker_token_hash = NULL
                 WHERE id = ?1 AND current_proposal_id = ?2 AND state = 'applying'",
                params![slice_id, proposal_id],
            )?;
            transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            let event_id = create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "apply-conflict",
                &message,
                json!({
                    "requires_fresh_worker_copy": true,
                    "detected_after_verification": true
                }),
            )?;
            transaction.commit()?;
            let _ = self.cleanup_proposal_check_workspaces(proposal_id);
            let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
            writer.release()?;
            return Ok(
                ToolResult::new("apply", Outcome::Review, "approved", message)
                    .id("slice_id", slice_id)
                    .id("proposal_id", proposal_id)
                    .id("review_event_id", event_id)
                    .actions(&["review-resolve", "run-show"]),
            );
        }
        // Only checked bytes now reach the Main Working Directory. Recovery is
        // durable before the first write and remains until exact post-write
        // hashes and workflow acceptance are committed together.
        let recovery_id = self.create_recovery(proposal_id, owner, &entries)?;
        if let Err(error) = apply_entries_with_observer(&self.root, &entries, |write_count| {
            test_crash_after_main_write(write_count);
        }) {
            self.restore_recovery(recovery_id, "failed")?;
            self.cleanup_verification_reservation(&reservation)?;
            self.connection
                .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            writer.release()?;
            return Err(error);
        }
        if let Err(error) = verify_applied_entries(&self.root, &entries) {
            // A write that does not exactly match the immutable proposal is
            // never left in Main for a later command to discover. Keep the
            // same immediate rollback guarantee as an apply error.
            self.restore_recovery(recovery_id, "failed")?;
            self.cleanup_verification_reservation(&reservation)?;
            self.connection
                .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            writer.release()?;
            return Err(error);
        }
        self.cleanup_verification_reservation(&reservation)?;
        let transaction = self.connection.transaction()?;
        transaction.execute(
            "DELETE FROM recovery_files WHERE recovery_id = ?1",
            [recovery_id],
        )?;
        transaction.execute("DELETE FROM recoveries WHERE id = ?1", [recovery_id])?;
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        let proposal_changed = transaction.execute(
            "UPDATE proposals SET state = 'applied'
             WHERE id = ?1 AND state = 'applying'",
            [proposal_id],
        )?;
        let slice_changed = transaction.execute(
            "UPDATE slices SET state = 'applied'
             WHERE id = ?1 AND current_proposal_id = ?2 AND state = 'applying'",
            params![slice_id, proposal_id],
        )?;
        if proposal_changed != 1 || slice_changed != 1 {
            return Err(Error::Invalid(
                "workflow state changed before verified apply could be accepted; recovery was retained"
                    .to_owned(),
            ));
        }
        transaction.execute(
            "UPDATE proposal_files SET new_content = NULL WHERE proposal_id = ?1",
            [proposal_id],
        )?;
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "proposal",
            Some("applying"),
            "applied",
            "combined proposal passed compiler, focused, and documentation checks",
        )?;
        transaction.commit()?;
        let _ = self.cleanup_proposal_check_workspaces(proposal_id);
        let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
        writer.release()?;
        let mut result = ToolResult::new(
            "apply",
            Outcome::Pass,
            "applied",
            "verified and kept the Proposed Change",
        )
        .id("slice_id", slice_id)
        .id("proposal_id", proposal_id)
        .actions(&["worker-copy", "run-finish", "run-show"]);
        result.evidence_refs = apply_evidence_refs;
        Ok(result)
    }
    fn find_conflict(&self, slice_id: i64, changes: &[ProposalEntry]) -> Result<Option<String>> {
        if let Some(path) = unsafe_ancestor(&self.root, changes)? {
            return Ok(Some(format!(
                "target path {path:?} has a symbolic-link or non-directory ancestor; create a fresh Worker Copy"
            )));
        }
        let current = match scan_repository(&self.root) {
            Ok(entries) => entries
                .into_iter()
                .map(|entry| (entry.path.clone(), entry))
                .collect::<BTreeMap<_, _>>(),
            Err(CopyProblem::ExternalSymlink { path, target }) => {
                return Ok(Some(format!(
                    "symbolic link {path:?} cannot be safely coordinated ({target})"
                )))
            }
            Err(CopyProblem::Tool(error)) => return Err(error),
        };
        let base = self.load_manifest(slice_id, false)?;
        for change in changes {
            validate_relative_path(Path::new(&change.path))?;
            let actual = current.get(&change.path);
            if !entry_matches(
                actual,
                change.base_kind.as_ref(),
                change.base_mode,
                change.base_hash.as_deref(),
            ) {
                return Ok(Some(format!(
                    "target path {:?} changed after the Worker Copy was created; create a fresh Worker Copy",
                    change.path
                )));
            }
            if change.base_kind == Some(EntryKind::Directory)
                && change.new_kind != Some(EntryKind::Directory)
            {
                let prefix = format!("{}/", change.path);
                for (path, actual) in current.iter().filter(|(path, _)| path.starts_with(&prefix)) {
                    let expected = base.get(path);
                    if !entry_matches(
                        Some(actual),
                        expected.map(|entry| &entry.kind),
                        expected.map(|entry| entry.mode),
                        expected.map(|entry| entry.hash.as_str()),
                    ) {
                        return Ok(Some(format!(
                            "directory {:?} contains a change not seen by its Worker; create a fresh Worker Copy",
                            change.path
                        )));
                    }
                }
            }
        }
        Ok(None)
    }
    fn execute_apply_check(
        &self,
        proposal_id: i64,
        kind: &str,
        command: &str,
        working_directory: &Path,
    ) -> Result<ApplyCheckExecution> {
        let run_id: i64 = self.connection.query_row(
            "SELECT s.run_id FROM proposals p
             JOIN slices s ON s.id = p.slice_id
             WHERE p.id = ?1",
            [proposal_id],
            |row| row.get(0),
        )?;
        let cargo_cache = self.ensure_run_cargo_cache(run_id)?;
        let output = run_command(working_directory, command, &cargo_cache.absolute_path);
        match output {
            Ok(output) => {
                let text = command_output(&output);
                self.connection.execute(
                    "INSERT INTO apply_evidence(
                        proposal_id, kind, command, output, outcome, created_at
                     ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                    params![
                        proposal_id,
                        kind,
                        command,
                        text,
                        if output.status.success() {
                            "pass"
                        } else {
                            "fail"
                        },
                        now()?
                    ],
                )?;
                let evidence_id = self.connection.last_insert_rowid();
                Ok(ApplyCheckExecution::Completed(
                    output,
                    EvidenceReference::sqlite_text("apply_evidence", evidence_id, "output", &text),
                ))
            }
            Err(Error::Io(error)) => {
                let text = error.to_string();
                self.connection.execute(
                    "INSERT INTO apply_evidence(
                        proposal_id, kind, command, output, outcome, created_at
                     ) VALUES (?1, ?2, ?3, ?4, 'review', ?5)",
                    params![proposal_id, kind, command, text, now()?],
                )?;
                let evidence_id = self.connection.last_insert_rowid();
                Ok(ApplyCheckExecution::Unavailable(
                    EvidenceReference::sqlite_text("apply_evidence", evidence_id, "output", &text),
                ))
            }
            Err(error) => Err(error),
        }
    }
}
