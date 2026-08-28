use super::*;

impl Coordinator {
    pub fn resolve_review(
        &mut self,
        actor: Actor,
        review_event_id: i64,
        decision: &str,
        reason: &str,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("review decision reason", reason)?;
        require_nonempty("lock owner", owner)?;
        if !matches!(decision, "continue" | "revise" | "stop") {
            return Err(Error::Invalid(
                "review decision must be continue, revise, or stop".to_owned(),
            ));
        }
        let mut writer = self.writer_lock(owner)?;
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            writer.release()?;
            return Ok(ToolResult::new(
                "review-resolve",
                Outcome::Review,
                "review",
                "restored an interrupted apply before resolving another review",
            )
            .id("review_event_id", review_event_id)
            .actions(&["run-show"])
            .data(recovered.view()));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (run_id, slice_id, proposal_id, kind, event_state): (
            i64,
            Option<i64>,
            Option<i64>,
            String,
            String,
        ) = transaction
            .query_row(
                "SELECT run_id, slice_id, proposal_id, kind, state
                 FROM review_events WHERE id = ?1",
                [review_event_id],
                |row| {
                    Ok((
                        row.get(0)?,
                        row.get(1)?,
                        row.get(2)?,
                        row.get(3)?,
                        row.get(4)?,
                    ))
                },
            )
            .optional()?
            .ok_or_else(|| {
                Error::Invalid(format!("review event {review_event_id} does not exist"))
            })?;
        if event_state != "open" {
            return Err(Error::Invalid(format!(
                "review event {review_event_id} is already {event_state}"
            )));
        }
        if kind == "work-plan-approval" {
            return Err(Error::Invalid(
                "use slice-approve for work-plan approval so the decision and Work Slice state change together"
                    .to_owned(),
            ));
        }
        if matches!(
            kind.as_str(),
            "proposal-snapshot-cleanup"
                | "proposal-snapshot-ambiguous"
                | "check-workspace-cleanup"
                | "check-workspace-ambiguous"
        ) {
            return Err(Error::Invalid(
                "this is a recovery-maintenance review; repair the owned-path problem and run recover"
                    .to_owned(),
            ));
        }
        if kind == "check-review" {
            let proposal_id = proposal_id.ok_or_else(|| {
                Error::Invalid("check-review event is missing its proposal".to_owned())
            })?;
            let (scientific, submitted): (bool, i64) = transaction.query_row(
                "SELECT s.scientific, COUNT(r.id)
                 FROM proposals p
                 JOIN slices s ON s.id = p.slice_id
                 LEFT JOIN check_assignments a ON a.proposal_id = p.id
                 LEFT JOIN check_results r ON r.assignment_id = a.id
                 WHERE p.id = ?1
                 GROUP BY s.scientific",
                [proposal_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )?;
            let required = if scientific { 3 } else { 2 };
            if submitted < required {
                return Err(Error::Invalid(
                    "all required independent checks must finish before this review can be resolved"
                        .to_owned(),
                ));
            }
        }
        if decision == "continue"
            && matches!(
                kind.as_str(),
                "apply-conflict"
                    | "worker-copy-symlink"
                    | "proposal-symlink"
                    | "final-verification-symlink"
                    | "baseline-verification"
                    | "interrupted-baseline-verification"
            )
        {
            return Err(Error::Invalid(format!(
                "review event kind {kind} cannot continue with the old snapshot; choose revise or stop"
            )));
        }
        transaction.execute(
            "INSERT INTO review_decisions(
                proposal_id, review_event_id, decision, reason, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![proposal_id, review_event_id, decision, reason, now()?],
        )?;
        transaction.execute(
            "UPDATE review_events SET state = 'resolved', resolved_at = ?1
             WHERE id = ?2 AND state = 'open'",
            params![now()?, review_event_id],
        )?;
        let mut stop_operation_id = None;
        match decision {
            "continue" => {
                if let (Some(slice_id), Some(proposal_id)) = (slice_id, proposal_id) {
                    if kind == "repair-limit" {
                        let current: Option<i64> = transaction.query_row(
                            "SELECT current_proposal_id FROM slices WHERE id = ?1",
                            [slice_id],
                            |row| row.get(0),
                        )?;
                        if current != Some(proposal_id) {
                            return Err(Error::Invalid(
                                "review belongs to an old proposal generation".to_owned(),
                            ));
                        }
                        transaction.execute(
                            "UPDATE proposals SET state = 'superseded' WHERE id = ?1",
                            [proposal_id],
                        )?;
                        transaction.execute(
                            "UPDATE proposal_files SET new_content = NULL WHERE proposal_id = ?1",
                            [proposal_id],
                        )?;
                        transaction.execute(
                            "UPDATE slices SET state = 'revision_requested'
                             WHERE id = ?1 AND current_proposal_id = ?2",
                            params![slice_id, proposal_id],
                        )?;
                    } else {
                        let next_state = if matches!(
                            kind.as_str(),
                            "apply-verification"
                                | "interrupted-apply-recovery"
                                | "interrupted-apply-validation"
                        ) {
                            Some("ready")
                        } else if kind == "check-review" {
                            Some("checking")
                        } else {
                            // Conflict and recovery events carry their own retry state.
                            None
                        };
                        if let Some(next_state) = next_state {
                            let current: Option<i64> = transaction.query_row(
                                "SELECT current_proposal_id FROM slices WHERE id = ?1",
                                [slice_id],
                                |row| row.get(0),
                            )?;
                            if current != Some(proposal_id) {
                                return Err(Error::Invalid(
                                    "review belongs to an old proposal generation".to_owned(),
                                ));
                            }
                            transaction.execute(
                                "UPDATE proposals SET state = ?1 WHERE id = ?2",
                                params![next_state, proposal_id],
                            )?;
                            transaction.execute(
                                "UPDATE slices SET state = ?1
                             WHERE id = ?2 AND current_proposal_id = ?3",
                                params![next_state, slice_id, proposal_id],
                            )?;
                        }
                    }
                } else if matches!(
                    kind.as_str(),
                    "final-verification"
                        | "final-verification-symlink"
                        | "interrupted-final-verification"
                ) {
                    transaction
                        .execute("UPDATE runs SET state = 'active' WHERE id = ?1", [run_id])?;
                } else if matches!(
                    kind.as_str(),
                    "baseline-verification" | "interrupted-baseline-verification"
                ) {
                    transaction
                        .execute("UPDATE runs SET state = 'baseline' WHERE id = ?1", [run_id])?;
                }
            }
            "revise" => {
                if let (Some(slice_id), Some(proposal_id)) = (slice_id, proposal_id) {
                    let current: Option<i64> = transaction.query_row(
                        "SELECT current_proposal_id FROM slices WHERE id = ?1",
                        [slice_id],
                        |row| row.get(0),
                    )?;
                    if current != Some(proposal_id) {
                        return Err(Error::Invalid(
                            "review belongs to an old proposal generation".to_owned(),
                        ));
                    }
                    transaction.execute(
                        "UPDATE proposals SET state = 'superseded' WHERE id = ?1",
                        [proposal_id],
                    )?;
                    if matches!(
                        kind.as_str(),
                        "apply-conflict" | "interrupted-apply-recovery"
                    ) {
                        transaction.execute(
                            "UPDATE slices
                             SET state = 'approved', worker_copy = NULL,
                                 worker_token_hash = NULL, current_proposal_id = NULL
                             WHERE id = ?1 AND current_proposal_id = ?2",
                            params![slice_id, proposal_id],
                        )?;
                        transaction.execute(
                            "DELETE FROM worker_manifest WHERE slice_id = ?1",
                            [slice_id],
                        )?;
                    } else {
                        transaction.execute(
                            "UPDATE slices SET state = 'revision_requested'
                             WHERE id = ?1 AND current_proposal_id = ?2",
                            params![slice_id, proposal_id],
                        )?;
                    }
                    transaction.execute(
                        "UPDATE proposal_files SET new_content = NULL WHERE proposal_id = ?1",
                        [proposal_id],
                    )?;
                } else if matches!(
                    kind.as_str(),
                    "final-verification"
                        | "final-verification-symlink"
                        | "interrupted-final-verification"
                ) {
                    transaction
                        .execute("UPDATE runs SET state = 'active' WHERE id = ?1", [run_id])?;
                } else if matches!(
                    kind.as_str(),
                    "baseline-verification" | "interrupted-baseline-verification"
                ) {
                    transaction
                        .execute("UPDATE runs SET state = 'baseline' WHERE id = ?1", [run_id])?;
                }
            }
            "stop" => {
                let current_run_state: String = transaction.query_row(
                    "SELECT state FROM runs WHERE id = ?1",
                    [run_id],
                    |row| row.get(0),
                )?;
                if matches!(
                    current_run_state.as_str(),
                    "finished" | "stopped" | "stopping"
                ) {
                    return Err(Error::Invalid(format!(
                        "Run {run_id} cannot begin stopping from state {current_run_state}"
                    )));
                }
                let changed = transaction.execute(
                    "UPDATE runs SET state = 'stopping' WHERE id = ?1 AND state = ?2",
                    params![run_id, current_run_state],
                )?;
                if changed != 1 {
                    return Err(Error::Invalid(
                        "Run changed while stop cleanup was being claimed".to_owned(),
                    ));
                }
                stop_unfinished_run_children(&transaction, run_id)?;
                transaction.execute(
                    "INSERT INTO operation_claims(kind, run_id, created_at)
                     VALUES ('run-stop', ?1, ?2)",
                    params![run_id, now()?],
                )?;
                stop_operation_id = Some(transaction.last_insert_rowid());
            }
            _ => unreachable!("decision was validated"),
        }
        record_history(
            &transaction,
            run_id,
            slice_id,
            proposal_id,
            "review",
            Some("open"),
            decision,
            reason,
        )?;
        transaction.commit()?;
        if decision != "stop" {
            if let (Some(slice_id), Some(proposal_id)) = (slice_id, proposal_id) {
                let _ = self.cleanup_proposal_check_workspaces(proposal_id);
                let _ = self.cleanup_inactive_proposal_snapshots(slice_id);
            }
        }
        if let Some(operation_id) = stop_operation_id {
            test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_STOP_CLAIM");
            let removed_worker_copies = self.complete_stop_operation(
                run_id,
                operation_id,
                "review decision stopped the Run",
            )?;
            writer.release()?;
            return Ok(ToolResult::new(
                "review-resolve",
                Outcome::Pass,
                "stopped",
                "recorded the stop decision and removed active file contents and Worker Copies",
            )
            .id("run_id", run_id)
            .id("review_event_id", review_event_id)
            .actions(&["run-show", "run-create"])
            .data(json!({"removed_worker_copies": removed_worker_copies})));
        }
        writer.release()?;
        let (state, actions): (&str, &[&str]) = match decision {
            "continue" if kind == "repair-limit" => (
                "revision_requested",
                &["evidence-record", "proposal-submit"],
            ),
            "continue"
                if matches!(
                    kind.as_str(),
                    "interrupted-apply-recovery" | "interrupted-apply-validation"
                ) =>
            {
                ("ready", &["apply", "run-show"])
            }
            "continue" if kind == "interrupted-worker-copy" => {
                ("approved", &["worker-copy", "run-show"])
            }
            "continue" if kind == "interrupted-final-verification" => {
                ("active", &["run-finish", "run-show"])
            }
            "continue" if kind == "final-verification" => ("active", &["run-finish", "run-show"]),
            "continue" => ("resumed", &["proposal-status", "apply", "worker-copy"]),
            "revise"
                if matches!(
                    kind.as_str(),
                    "apply-conflict" | "interrupted-apply-recovery" | "worker-copy-symlink"
                ) =>
            {
                ("approved", &["worker-copy", "run-show"])
            }
            "revise" if kind == "proposal-symlink" => ("working", &["proposal-submit", "run-show"]),
            "revise" if kind == "interrupted-worker-copy" => {
                ("approved", &["worker-copy", "run-show"])
            }
            "revise" if kind == "interrupted-final-verification" => {
                ("active", &["slice-add", "run-finish", "run-show"])
            }
            "revise"
                if matches!(
                    kind.as_str(),
                    "final-verification" | "final-verification-symlink"
                ) =>
            {
                ("active", &["slice-add", "run-finish", "run-show"])
            }
            "revise"
                if matches!(
                    kind.as_str(),
                    "baseline-verification" | "interrupted-baseline-verification"
                ) =>
            {
                ("baseline", &["run-baseline", "run-amend-plan", "run-show"])
            }
            "revise" => (
                "revision_requested",
                &["evidence-record", "proposal-submit"],
            ),
            "stop" => ("stopped", &["run-show", "run-create"]),
            _ => unreachable!("decision was validated"),
        };
        let mut result = ToolResult::new(
            "review-resolve",
            Outcome::Pass,
            state,
            format!("recorded review decision {decision}"),
        )
        .id("run_id", run_id)
        .id("review_event_id", review_event_id)
        .actions(actions);
        if let Some(slice_id) = slice_id {
            result = result.id("slice_id", slice_id);
        }
        if let Some(proposal_id) = proposal_id {
            result = result.id("proposal_id", proposal_id);
        }
        Ok(result)
    }
}
