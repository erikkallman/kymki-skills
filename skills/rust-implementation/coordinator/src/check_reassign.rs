use crate::check_workspaces::{
    insert_check_workspace_claim, CheckWorkspaceCleanup, CheckWorkspaceReservation,
};
use crate::repository::{test_crash_if_requested, test_pause_if_requested};
use crate::storage::{create_review_event, now, record_history};
use crate::{
    require_actor, require_nonempty, Actor, Coordinator, Error, Outcome, Result, ToolResult,
};
use rusqlite::{params, OptionalExtension, TransactionBehavior};
use serde_json::json;

type ReassignmentScope = (
    i64,
    i64,
    i64,
    i64,
    String,
    String,
    Option<String>,
    Option<i64>,
    String,
    String,
    bool,
);

impl Coordinator {
    pub fn reassign_check(
        &mut self,
        actor: Actor,
        attempt_id: i64,
        reason: &str,
    ) -> Result<ToolResult> {
        self.reassign_check_with_owner(actor, attempt_id, reason, "check-reassign")
    }

    pub fn reassign_check_with_owner(
        &mut self,
        actor: Actor,
        attempt_id: i64,
        reason: &str,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("reassignment reason", reason)?;
        require_nonempty("lock owner", owner)?;
        let mut writer = self.writer_lock(owner)?;
        let result = self.reassign_check_locked(attempt_id, reason);
        writer.release()?;
        result
    }

    fn reassign_check_locked(&mut self, old_attempt_id: i64, reason: &str) -> Result<ToolResult> {
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            return Ok(ToolResult::new(
                "check-reassign",
                Outcome::Review,
                "review",
                "restored an interrupted operation before replacing the check attempt",
            )
            .id("old_attempt_id", old_attempt_id)
            .actions(&["recover", "proposal-status"])
            .data(recovered.view()));
        }

        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (
            assignment_id,
            proposal_id,
            slice_id,
            run_id,
            proposal_hash,
            kind,
            old_workspace,
            current_proposal_id,
            proposal_state,
            run_state,
            scientific_fallback,
        ) = reassignment_scope(&transaction, old_attempt_id)?;
        ensure_replaceable(
            &transaction,
            old_attempt_id,
            assignment_id,
            proposal_id,
            old_workspace.as_deref(),
            current_proposal_id,
            &proposal_state,
            &run_state,
            scientific_fallback,
        )?;

        let issued_at = now()?;
        transaction.execute(
            "INSERT INTO check_attempts(
                assignment_id, state, created_at, reason
             ) VALUES (?1, 'staging', ?2, ?3)",
            params![
                assignment_id,
                issued_at,
                format!("replacement requested: {reason}")
            ],
        )?;
        let new_attempt_id = transaction.last_insert_rowid();
        let mut reservation = insert_check_workspace_claim(
            &transaction,
            &self.runtime,
            run_id,
            slice_id,
            proposal_id,
            new_attempt_id,
        )?;
        transaction.commit()?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_REASSIGN_CLAIM");

        let workspace = match self.prepare_check_workspace(&mut reservation, proposal_id) {
            Ok(workspace) => workspace,
            Err(error) => {
                return self.finish_failed_reassignment_preparation(
                    &reservation,
                    "replacement Checker Workspace preparation failed",
                    error,
                )
            }
        };
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_REASSIGN_WORKSPACE",
        );
        if let Err(error) = test_pause_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_PAUSE_BEFORE_CHECK_REASSIGN_FINALIZE",
        ) {
            return self.finish_failed_reassignment_preparation(
                &reservation,
                "replacement test barrier failed",
                error,
            );
        }

        if let Err(error) = self.finalize_check_reassignment(
            &reservation,
            old_attempt_id,
            assignment_id,
            proposal_id,
            &proposal_hash,
            reason,
        ) {
            return self.finish_failed_reassignment_preparation(
                &reservation,
                "replacement lost its final state race",
                error,
            );
        }
        test_crash_if_requested(
            "IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_CHECK_REASSIGN_FINALIZE",
        );

        let maintenance_review_id = self.cleanup_after_reassignment(proposal_id, old_attempt_id);
        let mut result = ToolResult::new(
            "check-reassign",
            Outcome::Pass,
            "assigned",
            format!("replaced the outstanding {kind} check attempt"),
        )
        .id("assignment_id", assignment_id)
        .id("old_attempt_id", old_attempt_id)
        .id("attempt_id", new_attempt_id)
        .id("proposal_id", proposal_id)
        .id("proposal_hash", proposal_hash)
        .actions(&["proposal-status", "check-reassign"])
        .data(json!({
            "issued_at": issued_at,
            "reassignment_reason": reason,
            "checker_workspace": workspace,
        }));
        if let Some(review_event_id) = maintenance_review_id {
            result = result.id("maintenance_review_event_id", review_event_id);
            result.data["workspace_cleanup"] = json!("review");
        }
        Ok(result)
    }

    fn finalize_check_reassignment(
        &mut self,
        reservation: &CheckWorkspaceReservation,
        old_attempt_id: i64,
        assignment_id: i64,
        proposal_id: i64,
        proposal_hash: &str,
        reason: &str,
    ) -> Result<()> {
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (
            current_assignment_id,
            current_proposal_id,
            slice_id,
            run_id,
            current_proposal_hash,
            _kind,
            old_workspace,
            selected_proposal_id,
            proposal_state,
            run_state,
            scientific_fallback,
        ) = reassignment_scope(&transaction, old_attempt_id)?;
        if current_assignment_id != assignment_id
            || current_proposal_id != proposal_id
            || current_proposal_hash != proposal_hash
        {
            return Err(Error::Invalid(
                "check assignment changed while its replacement was staging".to_owned(),
            ));
        }
        ensure_replaceable(
            &transaction,
            old_attempt_id,
            assignment_id,
            proposal_id,
            old_workspace.as_deref(),
            selected_proposal_id,
            &proposal_state,
            &run_state,
            scientific_fallback,
        )?;
        let replacement_claimed: bool = transaction.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM check_attempts t
                JOIN operation_claims o
                  ON o.id = ?1 AND o.kind = 'check-workspace'
                     AND o.attempt_id = t.id
                WHERE t.id = ?2 AND t.assignment_id = ?3
                      AND t.state = 'staging' AND t.workspace_path IS NULL
                      AND o.run_id = ?4 AND o.proposal_id = ?5
                      AND o.temporary_path = ?6 AND o.ownership_nonce = ?7
             )",
            params![
                reservation.operation_id,
                reservation.attempt_id,
                assignment_id,
                run_id,
                proposal_id,
                reservation.relative_container,
                reservation.nonce,
            ],
            |row| row.get(0),
        )?;
        if !replacement_claimed {
            return Err(Error::Invalid(
                "replacement attempt or its workspace claim changed while staging".to_owned(),
            ));
        }

        let replaced_at = now()?;
        let old_changed = transaction.execute(
            "UPDATE check_attempts
             SET state = 'revoked', completed_at = ?1,
                 replaced_by_attempt_id = ?2, reason = ?3
             WHERE id = ?4 AND assignment_id = ?5 AND state = 'assigned'",
            params![
                replaced_at,
                reservation.attempt_id,
                format!("replaced: {reason}"),
                old_attempt_id,
                assignment_id,
            ],
        )?;
        if old_changed != 1 {
            return Err(Error::Invalid(
                "old check attempt changed before replacement promotion".to_owned(),
            ));
        }
        let replacement_changed = transaction.execute(
            "UPDATE check_attempts
             SET state = 'assigned', workspace_path = ?1,
                 reason = ?2
             WHERE id = ?3 AND assignment_id = ?4 AND state = 'staging'",
            params![
                reservation.relative_container,
                format!("replacement Checker Workspace ready: {reason}"),
                reservation.attempt_id,
                assignment_id,
            ],
        )?;
        if replacement_changed != 1 {
            return Err(Error::Invalid(
                "replacement attempt could not claim its prepared workspace".to_owned(),
            ));
        }
        transaction.execute(
            "DELETE FROM operation_claims
             WHERE id = ?1 AND kind = 'check-workspace' AND attempt_id = ?2",
            params![reservation.operation_id, reservation.attempt_id],
        )?;
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "check-attempt",
            Some("assigned"),
            "reassigned",
            &format!(
                "replaced attempt {old_attempt_id} with attempt {} at {replaced_at}: {reason}",
                reservation.attempt_id
            ),
        )?;
        transaction.commit()?;
        Ok(())
    }

    fn finish_failed_reassignment_preparation(
        &mut self,
        reservation: &CheckWorkspaceReservation,
        abort_reason: &str,
        original: Error,
    ) -> Result<ToolResult> {
        match self.abandon_check_workspace_preparation(reservation, abort_reason) {
            Ok(CheckWorkspaceCleanup::Missing | CheckWorkspaceCleanup::Removed) => Err(original),
            Ok(CheckWorkspaceCleanup::Ambiguous) => Err(Error::Invalid(format!(
                "{original}; replacement workspace ownership could not be proved, so recovery is required"
            ))),
            Err(cleanup_error) => Err(Error::Invalid(format!(
                "{original}; replacement workspace cleanup also failed: {cleanup_error}"
            ))),
        }
    }

    fn cleanup_after_reassignment(&mut self, proposal_id: i64, old_attempt_id: i64) -> Option<i64> {
        match self.cleanup_check_workspace(old_attempt_id) {
            Ok(CheckWorkspaceCleanup::Missing | CheckWorkspaceCleanup::Removed) => None,
            Ok(CheckWorkspaceCleanup::Ambiguous) => self
                .record_reassignment_cleanup_review(
                    proposal_id,
                    old_attempt_id,
                    "replaced Checker Workspace cleanup could not prove ownership",
                )
                .ok(),
            Err(error) => self
                .record_reassignment_cleanup_review(
                    proposal_id,
                    old_attempt_id,
                    &format!("replaced Checker Workspace cleanup failed: {error}"),
                )
                .ok(),
        }
    }

    fn record_reassignment_cleanup_review(
        &mut self,
        proposal_id: i64,
        attempt_id: i64,
        message: &str,
    ) -> Result<i64> {
        let (slice_id, run_id): (i64, i64) = self.connection.query_row(
            "SELECT p.slice_id, s.run_id FROM proposals p
             JOIN slices s ON s.id = p.slice_id WHERE p.id = ?1",
            [proposal_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        let details = serde_json::to_string(&json!({"attempt_id": attempt_id}))?;
        if let Some(event_id) = self
            .connection
            .query_row(
                "SELECT id FROM review_events
                 WHERE proposal_id = ?1 AND kind = 'check-workspace-cleanup'
                       AND state = 'open' AND details = ?2
                 ORDER BY id LIMIT 1",
                params![proposal_id, details],
                |row| row.get(0),
            )
            .optional()?
        {
            return Ok(event_id);
        }
        create_review_event(
            &self.connection,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "check-workspace-cleanup",
            message,
            json!({"attempt_id": attempt_id}),
        )
    }
}

fn reassignment_scope(
    transaction: &rusqlite::Transaction<'_>,
    attempt_id: i64,
) -> Result<ReassignmentScope> {
    transaction
        .query_row(
            "SELECT a.id, p.id, s.id, r.id, p.content_hash, a.kind,
                    t.workspace_path, s.current_proposal_id, p.state, r.state,
                    CASE WHEN a.kind = 'scientific' AND p.state = 'review'
                              AND EXISTS(
                                  SELECT 1 FROM review_events e
                                  WHERE e.proposal_id = p.id
                                        AND e.kind = 'check-review'
                                        AND e.state = 'open'
                              )
                         THEN 1 ELSE 0 END
             FROM check_attempts t
             JOIN check_assignments a ON a.id = t.assignment_id
             JOIN proposals p ON p.id = a.proposal_id
             JOIN slices s ON s.id = p.slice_id
             JOIN runs r ON r.id = s.run_id
             WHERE t.id = ?1",
            [attempt_id],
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
                ))
            },
        )
        .optional()?
        .ok_or_else(|| Error::Invalid(format!("check attempt {attempt_id} does not exist")))
}

#[allow(clippy::too_many_arguments)]
fn ensure_replaceable(
    transaction: &rusqlite::Transaction<'_>,
    old_attempt_id: i64,
    assignment_id: i64,
    proposal_id: i64,
    old_workspace: Option<&str>,
    current_proposal_id: Option<i64>,
    proposal_state: &str,
    run_state: &str,
    scientific_fallback: bool,
) -> Result<()> {
    let (attempt_state, assignment_state, result_id): (String, String, Option<i64>) = transaction
        .query_row(
        "SELECT t.state, a.state, r.id
             FROM check_attempts t
             JOIN check_assignments a ON a.id = t.assignment_id
             LEFT JOIN check_results r ON r.assignment_id = a.id
             WHERE t.id = ?1 AND a.id = ?2 AND a.proposal_id = ?3",
        params![old_attempt_id, assignment_id, proposal_id],
        |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
    )?;
    if result_id.is_some() || assignment_state == "submitted" || attempt_state == "submitted" {
        return Err(Error::Invalid(format!(
            "check attempt {old_attempt_id} cannot be replaced because its result is already submitted"
        )));
    }
    if assignment_state != "assigned" || attempt_state != "assigned" {
        return Err(Error::Invalid(format!(
            "check attempt {old_attempt_id} is {attempt_state}; logical assignment is {assignment_state}"
        )));
    }
    if old_workspace.is_none() {
        return Err(Error::Invalid(format!(
            "check attempt {old_attempt_id} has no ready Checker Workspace"
        )));
    }
    if current_proposal_id != Some(proposal_id)
        || run_state != "active"
        || (proposal_state != "checking" && !scientific_fallback)
    {
        return Err(Error::Invalid(
            "cannot replace a check attempt for an old or inactive proposal generation".to_owned(),
        ));
    }
    Ok(())
}
