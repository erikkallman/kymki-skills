use crate::check_workspaces::{
    insert_check_workspace_claim, CheckWorkspaceCleanup, CheckWorkspaceReservation,
};
use crate::storage::{
    create_review_event, ensure_no_open_review, now, record_history, require_state,
};
use crate::{
    require_actor, require_nonempty, Actor, CheckKind, Coordinator, Error, EvidenceReference,
    Outcome, Result, ToolResult,
};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use std::collections::BTreeMap;

type CheckAssignmentView = (
    i64,
    String,
    i64,
    Option<i64>,
    Option<String>,
    Option<i64>,
    bool,
);

const RECENT_CHECK_ATTEMPT_LIMIT: i64 = 5;

#[derive(Debug)]
struct CheckAttemptStatus {
    id: i64,
    state: String,
    created_at: i64,
    completed_at: Option<i64>,
    workspace_ready: bool,
    replaced_by_attempt_id: Option<i64>,
    reason: Option<String>,
}

#[derive(Debug, Default)]
struct RequiredCheckStatus {
    checks: Vec<Value>,
    can_assign: bool,
    can_reassign: bool,
    needs_recovery: bool,
}

type CheckProposalView = (
    i64,
    String,
    String,
    i64,
    String,
    String,
    String,
    i64,
    Option<i64>,
    i64,
    i64,
    i64,
);

fn check_assignment_result(
    proposal_id: i64,
    proposal_hash: &str,
    assignment_id: i64,
    attempt_id: i64,
    kind: &str,
    workspace: Value,
) -> ToolResult {
    ToolResult::new(
        "check-assign",
        Outcome::Pass,
        "assigned",
        format!("assigned the {kind} check"),
    )
    .id("proposal_id", proposal_id)
    .id("proposal_hash", proposal_hash)
    .id("assignment_id", assignment_id)
    .id("attempt_id", attempt_id)
    .actions(&["proposal-show", "check-record"])
    .data(json!({"checker_workspace": workspace}))
}

impl Coordinator {
    pub fn assign_check(
        &mut self,
        actor: Actor,
        proposal_id: i64,
        kind: CheckKind,
    ) -> Result<ToolResult> {
        self.assign_check_with_owner(actor, proposal_id, kind, "check-assign")
    }

    pub fn assign_check_with_owner(
        &mut self,
        actor: Actor,
        proposal_id: i64,
        kind: CheckKind,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        let mut writer = self.writer_lock(owner)?;
        let result = self.assign_check_locked(proposal_id, kind);
        writer.release()?;
        result
    }

    fn assign_check_locked(&mut self, proposal_id: i64, kind: CheckKind) -> Result<ToolResult> {
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            return Ok(ToolResult::new(
                "check-assign",
                Outcome::Review,
                "review",
                "restored an interrupted operation before assigning a check",
            )
            .id("proposal_id", proposal_id)
            .actions(&["recover", "run-show"])
            .data(recovered.view()));
        }
        if let Some(review_event_id) = self.ensure_proposal_snapshot_locked(proposal_id)? {
            return Ok(ToolResult::new(
                "check-assign",
                Outcome::Review,
                "review",
                "the proposal's complete legacy content could not be proven",
            )
            .id("proposal_id", proposal_id)
            .id("review_event_id", review_event_id)
            .actions(&["review-resolve", "run-show"]));
        }
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (
            current,
            proposal_hash,
            proposal_state,
            run_state,
            slice_id,
            run_id,
            current_scientific,
        ): (Option<i64>, String, String, String, i64, i64, bool) = transaction.query_row(
            "SELECT s.current_proposal_id, p.content_hash, p.state, r.state,
                    s.id, r.id, s.scientific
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
                ))
            },
        )?;
        let open_review_kind: Option<String> = transaction
            .query_row(
                "SELECT kind FROM review_events
                 WHERE proposal_id = ?1 AND state = 'open'
                 ORDER BY id DESC LIMIT 1",
                [proposal_id],
                |row| row.get(0),
            )
            .optional()?;
        let scientific_fallback = kind == CheckKind::Scientific
            && !current_scientific
            && proposal_state == "review"
            && open_review_kind.as_deref() == Some("check-review");
        if current != Some(proposal_id)
            || run_state != "active"
            || (proposal_state != "checking" && !scientific_fallback)
        {
            return Err(Error::Invalid(
                "cannot assign this check in the current proposal state".to_owned(),
            ));
        }
        if !scientific_fallback {
            ensure_no_open_review(&transaction, None, None, Some(proposal_id))?;
        }
        if kind == CheckKind::Scientific && !current_scientific {
            transaction.execute(
                "UPDATE slices SET scientific = 1
                 WHERE id = ?1 AND current_proposal_id = ?2",
                params![slice_id, proposal_id],
            )?;
            record_history(
                &transaction,
                run_id,
                Some(slice_id),
                Some(proposal_id),
                "slice",
                Some("scientific=false"),
                "scientific=true",
                "Coordinator added Scientific Check after relevance was discovered",
            )?;
        }
        let assigned_at = now()?;
        let existing_assignment: Option<(i64, String)> = transaction
            .query_row(
                "SELECT id, state FROM check_assignments
                 WHERE proposal_id = ?1 AND kind = ?2",
                params![proposal_id, kind.name()],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        let assignment_id = match existing_assignment {
            Some((assignment_id, state)) if state == "assigned" => assignment_id,
            Some((assignment_id, state)) => {
                return Err(Error::Invalid(format!(
                    "check assignment {assignment_id} is {state}, not assignable"
                )))
            }
            None => {
                transaction.execute(
                    "INSERT INTO check_assignments(proposal_id, kind, state, created_at)
                     VALUES (?1, ?2, 'assigned', ?3)",
                    params![proposal_id, kind.name(), assigned_at],
                )?;
                transaction.last_insert_rowid()
            }
        };

        let active_attempt: Option<(i64, String, Option<String>)> = transaction
            .query_row(
                "SELECT id, state, workspace_path FROM check_attempts
                 WHERE assignment_id = ?1 AND state IN ('staging', 'assigned')
                 ORDER BY CASE state WHEN 'assigned' THEN 0 ELSE 1 END, id DESC
                 LIMIT 1",
                [assignment_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )
            .optional()?;
        if let Some((attempt_id, state, Some(_))) = active_attempt.as_ref() {
            if state == "assigned" {
                let attempt_id = *attempt_id;
                transaction.commit()?;
                let workspace = self.check_workspace_descriptor(attempt_id, proposal_id)?;
                return Ok(check_assignment_result(
                    proposal_id,
                    &proposal_hash,
                    assignment_id,
                    attempt_id,
                    kind.name(),
                    workspace,
                ));
            }
        }
        if let Some((attempt_id, state, _)) = active_attempt.as_ref() {
            if state == "staging" {
                return Err(Error::Invalid(format!(
                    "check attempt {attempt_id} is still staging; run recovery before retrying"
                )));
            }
        }
        let attempt_id = match active_attempt {
            Some((attempt_id, state, None)) if state == "assigned" => {
                let changed = transaction.execute(
                    "UPDATE check_attempts
                     SET state = 'staging', reason = 'preparing migrated Checker Workspace'
                     WHERE id = ?1 AND assignment_id = ?2
                           AND state = 'assigned' AND workspace_path IS NULL",
                    params![attempt_id, assignment_id],
                )?;
                if changed != 1 {
                    return Err(Error::Invalid(
                        "migrated check attempt changed while staging its workspace".to_owned(),
                    ));
                }
                attempt_id
            }
            Some((attempt_id, state, Some(_))) => {
                return Err(Error::Invalid(format!(
                    "check attempt {attempt_id} has workspace data in unexpected state {state}"
                )))
            }
            Some((attempt_id, state, None)) => {
                return Err(Error::Invalid(format!(
                    "check attempt {attempt_id} is unexpectedly {state}"
                )))
            }
            None => {
                transaction.execute(
                    "INSERT INTO check_attempts(
                        assignment_id, state, created_at, reason
                     ) VALUES (?1, 'staging', ?2, 'initial Checker Workspace')",
                    params![assignment_id, assigned_at],
                )?;
                transaction.last_insert_rowid()
            }
        };
        let mut reservation = insert_check_workspace_claim(
            &transaction,
            &self.runtime,
            run_id,
            slice_id,
            proposal_id,
            attempt_id,
        )?;
        transaction.commit()?;
        let workspace = match self.prepare_check_workspace(&mut reservation, proposal_id) {
            Ok(workspace) => workspace,
            Err(error) => {
                let cleanup = self.abandon_check_workspace_preparation(
                    &reservation,
                    "Checker Workspace preparation failed",
                );
                return match cleanup {
                    Ok(CheckWorkspaceCleanup::Missing | CheckWorkspaceCleanup::Removed) => {
                        Err(error)
                    }
                    Ok(CheckWorkspaceCleanup::Ambiguous) => Err(Error::Invalid(format!(
                        "{error}; Checker Workspace ownership could not be proved, so recovery is required"
                    ))),
                    Err(cleanup_error) => Err(Error::Invalid(format!(
                        "{error}; Checker Workspace cleanup also failed: {cleanup_error}"
                    ))),
                };
            }
        };
        self.finalize_check_workspace(&reservation, proposal_id, assignment_id, &proposal_hash)?;
        Ok(check_assignment_result(
            proposal_id,
            &proposal_hash,
            assignment_id,
            attempt_id,
            kind.name(),
            workspace,
        ))
    }

    fn finalize_check_workspace(
        &mut self,
        reservation: &CheckWorkspaceReservation,
        proposal_id: i64,
        assignment_id: i64,
        proposal_hash: &str,
    ) -> Result<()> {
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let unchanged: bool = transaction.query_row(
            "SELECT EXISTS(
                SELECT 1
                FROM check_attempts t
                JOIN check_assignments a ON a.id = t.assignment_id
                JOIN proposals p ON p.id = a.proposal_id
                JOIN slices s ON s.id = p.slice_id
                JOIN runs r ON r.id = s.run_id
                JOIN operation_claims o
                  ON o.id = ?1 AND o.kind = 'check-workspace'
                     AND o.attempt_id = t.id
                WHERE t.id = ?2 AND t.assignment_id = ?3
                      AND t.state = 'staging' AND t.workspace_path IS NULL
                      AND a.state = 'assigned' AND p.id = ?4
                      AND p.content_hash = ?5
                      AND s.current_proposal_id = p.id
                      AND r.state = 'active'
                      AND o.temporary_path = ?6 AND o.ownership_nonce = ?7
             )",
            params![
                reservation.operation_id,
                reservation.attempt_id,
                assignment_id,
                proposal_id,
                proposal_hash,
                reservation.relative_container,
                reservation.nonce,
            ],
            |row| row.get(0),
        )?;
        if !unchanged {
            return Err(Error::Invalid(
                "check lifecycle changed while its workspace was staging; run recovery".to_owned(),
            ));
        }
        let stored = reservation.relative_container.clone();
        let changed = transaction.execute(
            "UPDATE check_attempts
             SET state = 'assigned', workspace_path = ?1,
                 reason = 'Checker Workspace ready'
             WHERE id = ?2 AND assignment_id = ?3 AND state = 'staging'",
            params![stored, reservation.attempt_id, assignment_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "check attempt could not claim its prepared workspace".to_owned(),
            ));
        }
        transaction.execute(
            "DELETE FROM operation_claims
             WHERE id = ?1 AND kind = 'check-workspace' AND attempt_id = ?2",
            params![reservation.operation_id, reservation.attempt_id],
        )?;
        transaction.commit()?;
        Ok(())
    }

    pub fn show_proposal(&self, actor: Actor, attempt_id: i64) -> Result<ToolResult> {
        require_actor(actor, Actor::Checker)?;
        let (
            proposal_id,
            proposal_hash,
            snapshot_hash,
            assignment_id,
            kind,
            assignment_state,
            attempt_state,
            issued_at,
            current,
            changed_path_count,
            evidence_count,
            evidence_bytes,
        ): CheckProposalView = self
            .connection
            .query_row(
                "SELECT p.id, p.content_hash, ps.snapshot_hash, a.id, a.kind,
                            a.state, t.state, t.created_at, s.current_proposal_id,
                            (SELECT COUNT(*) FROM proposal_files f
                             WHERE f.proposal_id = p.id),
                            (SELECT COUNT(*) FROM proposal_evidence pe
                             WHERE pe.proposal_id = p.id),
                            (SELECT COALESCE(SUM(LENGTH(e.output)), 0)
                             FROM proposal_evidence pe
                             JOIN evidence e ON e.id = pe.evidence_id
                             WHERE pe.proposal_id = p.id)
                     FROM check_assignments a
                     JOIN check_attempts t ON t.assignment_id = a.id
                     JOIN proposals p ON p.id = a.proposal_id
                     JOIN slices s ON s.id = p.slice_id
                     JOIN proposal_snapshots ps ON ps.proposal_id = p.id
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
                        row.get(11)?,
                    ))
                },
            )
            .optional()?
            .ok_or_else(|| Error::Invalid(format!("check attempt {attempt_id} does not exist")))?;
        if assignment_state != "assigned" || attempt_state != "assigned" {
            return Err(Error::Invalid(format!(
                "check attempt {attempt_id} is {attempt_state}; logical assignment is {assignment_state}"
            )));
        }
        if current != Some(proposal_id) {
            return Err(Error::Invalid(
                "check attempt belongs to an old proposal generation".to_owned(),
            ));
        }
        let workspace = self.check_workspace_descriptor(attempt_id, proposal_id)?;
        Ok(ToolResult::new(
            "proposal-show",
            Outcome::Pass,
            "assigned",
            "loaded the immutable Proposed Change for its assigned check",
        )
        .id("assignment_id", assignment_id)
        .id("attempt_id", attempt_id)
        .id("proposal_id", proposal_id)
        .id("proposal_hash", proposal_hash)
        .actions(&["check-record"])
        .data(json!({
            "check_kind": kind,
            "attempt_state": attempt_state,
            "issued_at": issued_at,
            "protected_main": self.root,
            "snapshot_hash": snapshot_hash,
            "changed_path_count": changed_path_count,
            "evidence_count": evidence_count,
            "evidence_bytes": evidence_bytes,
            "checker_workspace": workspace,
        })))
    }

    pub fn record_check(
        &mut self,
        actor: Actor,
        attempt_id: i64,
        proposal_hash: &str,
        outcome: Outcome,
        evidence: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Checker)?;
        require_nonempty("check evidence", evidence)?;
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (
            proposal_id,
            assignment_id,
            actual_hash,
            kind,
            assignment_state,
            attempt_state,
            current,
            proposal_state,
            run_state,
        ): (
            i64,
            i64,
            String,
            String,
            String,
            String,
            Option<i64>,
            String,
            String,
        ) = transaction
            .query_row(
                "SELECT p.id, a.id, p.content_hash, a.kind, a.state, t.state,
                        s.current_proposal_id, p.state, r.state
                 FROM check_assignments a
                 JOIN check_attempts t ON t.assignment_id = a.id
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
                    ))
                },
            )
            .optional()?
            .ok_or_else(|| Error::Invalid(format!("check attempt {attempt_id} does not exist")))?;
        if assignment_state != "assigned" || attempt_state != "assigned" {
            return Err(Error::Invalid(format!(
                "check attempt {attempt_id} is {attempt_state}; logical assignment is {assignment_state}"
            )));
        }
        let scientific_fallback: bool = if kind == "scientific" && proposal_state == "review" {
            transaction.query_row(
                "SELECT EXISTS(
                    SELECT 1 FROM review_events
                    WHERE proposal_id = ?1 AND kind = 'check-review'
                          AND state = 'open'
                 )",
                [proposal_id],
                |row| row.get(0),
            )?
        } else {
            false
        };
        if current != Some(proposal_id)
            || run_state != "active"
            || (proposal_state != "checking" && !scientific_fallback)
        {
            return Err(Error::Invalid(
                "cannot record a check for an old proposal generation".to_owned(),
            ));
        }
        if actual_hash != proposal_hash {
            return Err(Error::Invalid(
                "check result hash does not match its immutable proposal".to_owned(),
            ));
        }
        let recorded_at = now()?;
        transaction.execute(
            "INSERT INTO check_results(
                assignment_id, attempt_id, proposal_hash, outcome, evidence, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![
                assignment_id,
                attempt_id,
                proposal_hash,
                outcome.name(),
                evidence,
                recorded_at
            ],
        )?;
        let result_id = transaction.last_insert_rowid();
        transaction.execute(
            "UPDATE check_assignments SET state = 'submitted' WHERE id = ?1",
            [assignment_id],
        )?;
        transaction.execute(
            "UPDATE check_attempts
             SET state = 'submitted', completed_at = ?2,
                 reason = 'independent check submitted'
             WHERE id = ?1 AND assignment_id = ?3 AND state = 'assigned'",
            params![attempt_id, recorded_at, assignment_id],
        )?;
        transaction.commit()?;
        let maintenance_review_id =
            self.cleanup_after_recorded_check(run_state.as_str(), proposal_id, attempt_id);
        // Do not expose other check results here. That keeps checks independent.
        let mut result = ToolResult::new(
            "check-record",
            Outcome::Pass,
            "submitted",
            format!("recorded the independent {kind} check"),
        )
        .id("assignment_id", assignment_id)
        .id("attempt_id", attempt_id)
        .id("check_result_id", result_id)
        .id("proposal_id", proposal_id)
        .id("proposal_hash", actual_hash)
        .actions(&["proposal-status"]);
        result.evidence_refs.push(EvidenceReference::sqlite_text(
            "check_results",
            result_id,
            "evidence",
            evidence,
        ));
        if let Some(review_event_id) = maintenance_review_id {
            result = result.id("maintenance_review_event_id", review_event_id);
            result.data = json!({"workspace_cleanup": "review"});
        }
        Ok(result)
    }

    fn cleanup_after_recorded_check(
        &mut self,
        _run_state: &str,
        proposal_id: i64,
        attempt_id: i64,
    ) -> Option<i64> {
        let cleanup = (|| -> Result<CheckWorkspaceCleanup> {
            let mut writer = self.writer_lock("check-record-cleanup")?;
            let result = self.cleanup_check_workspace(attempt_id);
            writer.release()?;
            result
        })();
        match cleanup {
            Ok(CheckWorkspaceCleanup::Missing | CheckWorkspaceCleanup::Removed) => None,
            Ok(CheckWorkspaceCleanup::Ambiguous) => self
                .record_check_workspace_maintenance_review(
                    proposal_id,
                    attempt_id,
                    "Checker Workspace cleanup could not prove ownership",
                )
                .ok(),
            Err(error) => self
                .record_check_workspace_maintenance_review(
                    proposal_id,
                    attempt_id,
                    &format!("Checker Workspace cleanup failed after result commit: {error}"),
                )
                .ok(),
        }
    }

    fn record_check_workspace_maintenance_review(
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
        if let Some(id) = self
            .connection
            .query_row(
                "SELECT id FROM review_events
                 WHERE proposal_id = ?1 AND kind = 'check-workspace-cleanup'
                       AND state = 'open' AND details = ?2
                 ORDER BY id LIMIT 1",
                params![
                    proposal_id,
                    serde_json::to_string(&json!({"attempt_id": attempt_id}))?
                ],
                |row| row.get(0),
            )
            .optional()?
        {
            return Ok(id);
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

    pub fn proposal_status(&mut self, actor: Actor, proposal_id: i64) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_state(
            &self.connection,
            "proposals",
            proposal_id,
            &["checking", "review", "failed", "ready"],
        )?;
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (
            slice_id,
            run_id,
            proposal_hash,
            scientific,
            repairs,
            current_proposal_id,
            proposal_state,
            slice_state,
            run_state,
        ): (
            i64,
            i64,
            String,
            bool,
            i64,
            Option<i64>,
            String,
            String,
            String,
        ) = transaction.query_row(
            "SELECT p.slice_id, s.run_id, p.content_hash, s.scientific,
                    s.repair_attempts, s.current_proposal_id, p.state, s.state,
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
                    row.get(5)?,
                    row.get(6)?,
                    row.get(7)?,
                    row.get(8)?,
                ))
            },
        )?;
        if current_proposal_id != Some(proposal_id)
            || run_state != "active"
            || !matches!(
                proposal_state.as_str(),
                "checking" | "review" | "failed" | "ready"
            )
            || !matches!(
                slice_state.as_str(),
                "checking" | "review" | "failed" | "ready"
            )
        {
            return Err(Error::Invalid(
                "proposal is not the current checkable generation of an active Run".to_owned(),
            ));
        }
        let required = if scientific {
            vec!["task", "rust", "scientific"]
        } else {
            vec!["task", "rust"]
        };
        let status_observed_at = now()?;
        let results = Self::load_check_results(&transaction, proposal_id)?;
        let required_status = Self::load_required_check_status(
            &transaction,
            proposal_id,
            &required,
            status_observed_at,
        )?;
        let missing = required
            .iter()
            .filter(|kind| !results.contains_key(**kind))
            .copied()
            .collect::<Vec<_>>();
        if !missing.is_empty() {
            let assignments = Self::load_check_assignments(&transaction, proposal_id)?;
            let mut unassigned = Vec::new();
            let mut outstanding = Vec::new();
            let mut preparation_required = Vec::new();
            let mut unavailable = Vec::new();
            for kind in &missing {
                match assignments.get(*kind) {
                    None => unassigned.push(*kind),
                    Some((
                        assignment_id,
                        assignment_state,
                        assignment_created_at,
                        Some(attempt_id),
                        attempt_state,
                        attempt_created_at,
                        workspace_ready,
                    )) if assignment_state == "assigned"
                        && attempt_state.as_deref() == Some("assigned")
                        && *workspace_ready =>
                    {
                        outstanding.push(json!({
                            "kind": kind,
                            "assignment_id": assignment_id,
                            "assignment_created_at": assignment_created_at,
                            "attempt_id": attempt_id,
                            "attempt_state": attempt_state,
                            "issued_at": attempt_created_at,
                            "age_seconds": attempt_created_at
                                .map(|issued_at| status_observed_at.saturating_sub(issued_at).max(0)),
                            "workspace_ready": workspace_ready,
                        }));
                    }
                    Some((
                        assignment_id,
                        assignment_state,
                        assignment_created_at,
                        Some(attempt_id),
                        attempt_state,
                        attempt_created_at,
                        false,
                    )) if assignment_state == "assigned"
                        && attempt_state.as_deref() == Some("assigned") =>
                    {
                        preparation_required.push(json!({
                            "kind": kind,
                            "assignment_id": assignment_id,
                            "assignment_created_at": assignment_created_at,
                            "attempt_id": attempt_id,
                            "attempt_state": attempt_state,
                            "issued_at": attempt_created_at,
                            "age_seconds": attempt_created_at
                                .map(|issued_at| status_observed_at.saturating_sub(issued_at).max(0)),
                            "workspace_ready": false,
                        }));
                    }
                    Some((_, assignment_state, _, None, _, _, _))
                        if assignment_state == "assigned" =>
                    {
                        unassigned.push(*kind);
                    }
                    Some((_, assignment_state, _, Some(_), Some(attempt_state), _, false))
                        if assignment_state == "assigned"
                            && matches!(attempt_state.as_str(), "assigned" | "aborted") =>
                    {
                        // A migrated assigned attempt may have no workspace,
                        // and a failed initial staging leaves only an aborted
                        // attempt. In both cases check-assign prepares the
                        // existing logical obligation instead of inserting a
                        // duplicate assignment.
                        unassigned.push(*kind);
                    }
                    Some((
                        assignment_id,
                        assignment_state,
                        assignment_created_at,
                        attempt_id,
                        attempt_state,
                        attempt_created_at,
                        workspace_ready,
                    )) => {
                        unavailable.push(json!({
                            "kind": kind,
                            "assignment_id": assignment_id,
                            "assignment_state": assignment_state,
                            "assignment_created_at": assignment_created_at,
                            "attempt_id": attempt_id,
                            "attempt_state": attempt_state,
                            "issued_at": attempt_created_at,
                            "age_seconds": attempt_created_at
                                .map(|issued_at| status_observed_at.saturating_sub(issued_at).max(0)),
                            "workspace_ready": workspace_ready,
                        }));
                    }
                }
            }
            if !unavailable.is_empty() {
                transaction.commit()?;
                let actions = coordinator_pending_actions(&required_status);
                let result = ToolResult::new(
                    "proposal-status",
                    Outcome::Review,
                    "review",
                    "a required check has no usable active attempt",
                )
                .id("slice_id", slice_id)
                .id("proposal_id", proposal_id)
                .id("proposal_hash", proposal_hash)
                .actions(&actions)
                .data(json!({
                    "observed_at": status_observed_at,
                    "required_checks": required_status.checks,
                    "missing_checks": missing,
                    "unassigned_checks": unassigned,
                    "outstanding_checks": outstanding,
                    "workspace_preparation_required": preparation_required,
                    "unavailable_checks": unavailable,
                }));
                return Ok(with_check_result_evidence_refs(result, &results));
            }
            let waiting_under_review = proposal_state == "review" && slice_state == "review";
            if !waiting_under_review && (proposal_state != "checking" || slice_state != "checking")
            {
                transaction.execute(
                    "UPDATE proposals SET state = 'checking' WHERE id = ?1",
                    [proposal_id],
                )?;
                transaction.execute(
                    "UPDATE slices SET state = 'checking'
                     WHERE id = ?1 AND current_proposal_id = ?2",
                    params![slice_id, proposal_id],
                )?;
                record_history(
                    &transaction,
                    run_id,
                    Some(slice_id),
                    Some(proposal_id),
                    "proposal",
                    Some(&proposal_state),
                    "checking",
                    "waiting for newly required independent checks",
                )?;
            }
            transaction.commit()?;
            let outcome = if waiting_under_review {
                Outcome::Review
            } else {
                Outcome::Pass
            };
            let state = if waiting_under_review {
                "review"
            } else {
                "checking"
            };
            let actions = coordinator_pending_actions(&required_status);
            let result = ToolResult::new(
                "proposal-status",
                outcome,
                state,
                "waiting for all independent checks",
            )
            .id("slice_id", slice_id)
            .id("proposal_id", proposal_id)
            .id("proposal_hash", proposal_hash)
            .actions(&actions)
            .data(json!({
                "observed_at": status_observed_at,
                "required_checks": required_status.checks,
                "missing_checks": missing,
                "unassigned_checks": unassigned,
                "outstanding_checks": outstanding,
                "workspace_preparation_required": preparation_required,
            }));
            return Ok(with_check_result_evidence_refs(result, &results));
        }
        let review_result_ids = results
            .values()
            .filter(|(_, outcome, _)| outcome == "review")
            .map(|(id, _, _)| *id)
            .collect::<Vec<_>>();
        let failed_result_ids = results
            .values()
            .filter(|(_, outcome, _)| outcome == "fail")
            .map(|(id, _, _)| *id)
            .collect::<Vec<_>>();
        let check_review_details = serde_json::to_string(&json!({
            "proposal_hash": proposal_hash,
            "check_result_ids": review_result_ids,
        }))?;
        let review_continued: bool = transaction.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM review_events e
                JOIN review_decisions d ON d.review_event_id = e.id
                WHERE e.proposal_id = ?1 AND e.kind = 'check-review'
                      AND e.details = ?2 AND d.decision = 'continue'
             )",
            params![proposal_id, check_review_details],
            |row| row.get(0),
        )?;
        let has_unresolved_review = !review_result_ids.is_empty() && !review_continued;
        let has_fail = !failed_result_ids.is_empty();
        let (outcome, state, message, actions): (Outcome, &str, &str, &[&str]) =
            if has_unresolved_review {
                (
                    Outcome::Review,
                    "review",
                    "a check requires the user's decision",
                    &["review-resolve"],
                )
            } else if has_fail && repairs >= 2 {
                (
                    Outcome::Review,
                    "review",
                    "the proposal still fails after two automatic Repair Attempts",
                    &["review-resolve"],
                )
            } else if has_fail {
                (
                    Outcome::Fail,
                    "failed",
                    "a check failed; return the proposal to its Worker",
                    &["proposal-status", "run-show"],
                )
            } else {
                (
                    Outcome::Pass,
                    "ready",
                    "all required checks passed",
                    &["apply"],
                )
            };
        transaction.execute(
            "UPDATE proposals SET state = ?1 WHERE id = ?2",
            params![state, proposal_id],
        )?;
        let changed = transaction.execute(
            "UPDATE slices SET state = ?1
             WHERE id = ?2 AND current_proposal_id = ?3",
            params![state, slice_id, proposal_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "proposal status could not claim the current Work Slice generation".to_owned(),
            ));
        }
        let review_event_id = if outcome == Outcome::Review {
            let (event_kind, event_details) = if has_unresolved_review {
                ("check-review", check_review_details)
            } else {
                (
                    "repair-limit",
                    serde_json::to_string(&json!({
                        "proposal_hash": proposal_hash,
                        "failed_check_result_ids": failed_result_ids,
                        "repair_attempts": repairs,
                    }))?,
                )
            };
            let existing: Option<i64> = transaction
                .query_row(
                    "SELECT id FROM review_events
                     WHERE proposal_id = ?1 AND kind = ?2 AND details = ?3
                           AND state = 'open'
                     ORDER BY id DESC LIMIT 1",
                    params![proposal_id, event_kind, event_details],
                    |row| row.get(0),
                )
                .optional()?;
            if existing.is_none() && event_kind == "check-review" {
                transaction.execute(
                    "UPDATE review_events
                     SET state = 'superseded', resolved_at = ?1
                     WHERE proposal_id = ?2 AND kind = 'check-review'
                           AND state = 'open' AND details <> ?3",
                    params![now()?, proposal_id, event_details],
                )?;
            }
            Some(match existing {
                Some(event_id) => event_id,
                None => create_review_event(
                    &transaction,
                    run_id,
                    Some(slice_id),
                    Some(proposal_id),
                    event_kind,
                    message,
                    serde_json::from_str(&event_details)?,
                )?,
            })
        } else {
            None
        };
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            Some(proposal_id),
            "proposal",
            Some(&proposal_state),
            state,
            message,
        )?;
        transaction.commit()?;
        let cleanup_review_id = if state == "failed" {
            self.cleanup_failed_proposal_after_status(proposal_id, slice_id, run_id)
        } else {
            None
        };
        let findings = results
            .iter()
            .map(|(kind, (result_id, result, evidence))| {
                json!({
                    "kind": kind,
                    "check_result_id": result_id,
                    "result": result,
                    "evidence_bytes": evidence.len(),
                    "evidence_sha256": crate::hash_bytes(evidence.as_bytes())
                })
            })
            .collect::<Vec<_>>();
        let mut result = ToolResult::new("proposal-status", outcome, state, message)
            .id("slice_id", slice_id)
            .id("proposal_id", proposal_id)
            .id("proposal_hash", proposal_hash)
            .actions(actions)
            .data(json!({
                "observed_at": status_observed_at,
                "required_checks": required_status.checks,
                "check_results": findings,
                "repair_attempts": repairs,
            }));
        for (result_id, _, evidence) in results.values() {
            result.evidence_refs.push(EvidenceReference::sqlite_text(
                "check_results",
                *result_id,
                "evidence",
                evidence,
            ));
        }
        if let Some(event_id) = review_event_id {
            result = result.id("review_event_id", event_id);
        }
        if let Some(event_id) = cleanup_review_id {
            result = result.id("maintenance_review_event_id", event_id);
        }
        Ok(result)
    }

    fn cleanup_failed_proposal_after_status(
        &mut self,
        proposal_id: i64,
        slice_id: i64,
        _run_id: i64,
    ) -> Option<i64> {
        let cleanup = (|| -> Result<Vec<i64>> {
            let mut writer = self.writer_lock("proposal-status-cleanup")?;
            let ambiguous = self.cleanup_proposal_check_workspaces(proposal_id)?;
            self.cleanup_inactive_proposal_snapshots(slice_id)?;
            writer.release()?;
            Ok(ambiguous)
        })();
        match cleanup {
            Ok(ambiguous) if ambiguous.is_empty() => None,
            Ok(ambiguous) => self
                .record_check_workspace_maintenance_review(
                    proposal_id,
                    ambiguous[0],
                    "one or more terminal Checker Workspaces could not be removed safely",
                )
                .ok(),
            Err(error) => self
                .record_check_workspace_maintenance_review(
                    proposal_id,
                    0,
                    &format!(
                        "post-status cleanup failed after the failed state committed: {error}"
                    ),
                )
                .ok(),
        }
    }

    fn load_check_results(
        connection: &Connection,
        proposal_id: i64,
    ) -> Result<BTreeMap<String, (i64, String, String)>> {
        let mut statement = connection.prepare(
            "SELECT a.kind, r.id, r.outcome, r.evidence
             FROM check_assignments a
             JOIN check_results r ON r.assignment_id = a.id
             WHERE a.proposal_id = ?1",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                (
                    row.get::<_, i64>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                ),
            ))
        })?;
        Ok(rows.collect::<std::result::Result<BTreeMap<_, _>, _>>()?)
    }

    fn load_required_check_status(
        connection: &Connection,
        proposal_id: i64,
        required: &[&str],
        observed_at: i64,
    ) -> Result<RequiredCheckStatus> {
        let mut status = RequiredCheckStatus::default();
        for kind in required {
            let assignment: Option<(i64, String, i64)> = connection
                .query_row(
                    "SELECT id, state, created_at FROM check_assignments
                     WHERE proposal_id = ?1 AND kind = ?2",
                    params![proposal_id, kind],
                    |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
                )
                .optional()?;
            let Some((assignment_id, assignment_state, assignment_created_at)) = assignment else {
                status.can_assign = true;
                status.checks.push(json!({
                    "kind": kind,
                    "assignment_id": null,
                    "assignment_state": "unassigned",
                    "assignment_issued_at": null,
                    "current_attempt_id": null,
                    "attempt_state": null,
                    "issued_at": null,
                    "age_seconds": null,
                    "workspace_ready": false,
                    "current_attempt": null,
                    "preparing_attempt": null,
                    "result": null,
                    "recent_attempts": [],
                    "total_attempts": 0,
                }));
                continue;
            };

            let result: Option<(i64, i64, String, String, i64)> = connection
                .query_row(
                    "SELECT id, attempt_id, outcome, evidence, created_at
                     FROM check_results WHERE assignment_id = ?1",
                    [assignment_id],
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
                .optional()?;
            let assigned_attempt =
                Self::load_attempt_in_state(connection, assignment_id, "assigned")?;
            let staging_attempt =
                Self::load_attempt_in_state(connection, assignment_id, "staging")?;
            let result_attempt = if let Some((_, result_attempt_id, _, _, _)) = result.as_ref() {
                Self::load_attempt_by_id(connection, *result_attempt_id)?
            } else {
                None
            };
            // A non-result assignment can have only terminal attempts after a
            // failed preparation or revocation. Surface the newest one as the
            // current lifecycle state while still advertising a fresh assign.
            let fallback_attempt = if assigned_attempt.is_none()
                && staging_attempt.is_none()
                && result_attempt.is_none()
            {
                Self::load_latest_attempt(connection, assignment_id)?
            } else {
                None
            };
            let current_attempt = assigned_attempt
                .as_ref()
                .or(staging_attempt.as_ref())
                .or(result_attempt.as_ref())
                .or(fallback_attempt.as_ref());
            let current_attempt_id = current_attempt.map(|attempt| attempt.id);
            let total_attempts: i64 = connection.query_row(
                "SELECT COUNT(*) FROM check_attempts WHERE assignment_id = ?1",
                [assignment_id],
                |row| row.get(0),
            )?;
            let recent_attempts = Self::load_recent_terminal_attempts(
                connection,
                assignment_id,
                current_attempt_id,
                observed_at,
            )?;
            let current_json = current_attempt
                .map(|attempt| attempt_status_json(attempt, observed_at))
                .unwrap_or(Value::Null);
            let preparing_json = if assigned_attempt.is_some() {
                staging_attempt
                    .as_ref()
                    .map(|attempt| attempt_status_json(attempt, observed_at))
                    .unwrap_or(Value::Null)
            } else {
                Value::Null
            };
            let result_json = result
                .as_ref()
                .map(|(result_id, attempt_id, outcome, evidence, created_at)| {
                    json!({
                        "check_result_id": result_id,
                        "attempt_id": attempt_id,
                        "result": outcome,
                        "created_at": created_at,
                        "evidence_bytes": evidence.len(),
                        "evidence_sha256": crate::hash_bytes(evidence.as_bytes()),
                    })
                })
                .unwrap_or(Value::Null);

            if result.is_none() {
                if staging_attempt.is_some() {
                    status.needs_recovery = true;
                } else if assigned_attempt
                    .as_ref()
                    .is_some_and(|attempt| attempt.workspace_ready)
                {
                    status.can_reassign = true;
                } else if assignment_state == "assigned" {
                    status.can_assign = true;
                }
            }
            status.checks.push(json!({
                "kind": kind,
                "assignment_id": assignment_id,
                "assignment_state": assignment_state,
                "assignment_issued_at": assignment_created_at,
                "current_attempt_id": current_attempt.map(|attempt| attempt.id),
                "attempt_state": current_attempt.map(|attempt| attempt.state.as_str()),
                "issued_at": current_attempt.map(|attempt| attempt.created_at),
                "age_seconds": current_attempt.map(|attempt| {
                    observed_at.saturating_sub(attempt.created_at).max(0)
                }),
                "workspace_ready": current_attempt
                    .is_some_and(|attempt| attempt.workspace_ready),
                "current_attempt": current_json,
                "preparing_attempt": preparing_json,
                "result": result_json,
                "recent_attempts": recent_attempts,
                "total_attempts": total_attempts,
            }));
        }
        Ok(status)
    }

    fn load_attempt_in_state(
        connection: &Connection,
        assignment_id: i64,
        state: &str,
    ) -> Result<Option<CheckAttemptStatus>> {
        connection
            .query_row(
                "SELECT id, state, created_at, completed_at,
                        CASE WHEN workspace_path IS NULL THEN 0 ELSE 1 END,
                        replaced_by_attempt_id, reason
                 FROM check_attempts
                 WHERE assignment_id = ?1 AND state = ?2
                 ORDER BY id DESC LIMIT 1",
                params![assignment_id, state],
                decode_attempt_status,
            )
            .optional()
            .map_err(Into::into)
    }

    fn load_attempt_by_id(
        connection: &Connection,
        attempt_id: i64,
    ) -> Result<Option<CheckAttemptStatus>> {
        connection
            .query_row(
                "SELECT id, state, created_at, completed_at,
                        CASE WHEN workspace_path IS NULL THEN 0 ELSE 1 END,
                        replaced_by_attempt_id, reason
                 FROM check_attempts WHERE id = ?1",
                [attempt_id],
                decode_attempt_status,
            )
            .optional()
            .map_err(Into::into)
    }

    fn load_latest_attempt(
        connection: &Connection,
        assignment_id: i64,
    ) -> Result<Option<CheckAttemptStatus>> {
        connection
            .query_row(
                "SELECT id, state, created_at, completed_at,
                        CASE WHEN workspace_path IS NULL THEN 0 ELSE 1 END,
                        replaced_by_attempt_id, reason
                 FROM check_attempts WHERE assignment_id = ?1
                 ORDER BY id DESC LIMIT 1",
                [assignment_id],
                decode_attempt_status,
            )
            .optional()
            .map_err(Into::into)
    }

    fn load_recent_terminal_attempts(
        connection: &Connection,
        assignment_id: i64,
        current_attempt_id: Option<i64>,
        observed_at: i64,
    ) -> Result<Vec<Value>> {
        let mut statement = connection.prepare(
            "SELECT id, state, created_at, completed_at,
                    CASE WHEN workspace_path IS NULL THEN 0 ELSE 1 END,
                    replaced_by_attempt_id, reason
             FROM check_attempts
             WHERE assignment_id = ?1
                   AND state IN ('revoked', 'aborted', 'submitted')
                   AND (?2 IS NULL OR id <> ?2)
             ORDER BY id DESC LIMIT ?3",
        )?;
        let attempts = statement.query_map(
            params![
                assignment_id,
                current_attempt_id,
                RECENT_CHECK_ATTEMPT_LIMIT
            ],
            decode_attempt_status,
        )?;
        attempts
            .map(|attempt| {
                attempt
                    .map(|attempt| attempt_status_json(&attempt, observed_at))
                    .map_err(Error::from)
            })
            .collect()
    }

    fn load_check_assignments(
        connection: &Connection,
        proposal_id: i64,
    ) -> Result<BTreeMap<String, CheckAssignmentView>> {
        let mut statement = connection.prepare(
            "SELECT a.kind, a.id, a.state, a.created_at,
                    t.id, t.state, t.created_at,
                    CASE WHEN t.workspace_path IS NULL THEN 0 ELSE 1 END
             FROM check_assignments a
             LEFT JOIN check_attempts t
               ON t.id = (
                   SELECT t2.id FROM check_attempts t2
                   WHERE t2.assignment_id = a.id
                         AND t2.state IN ('assigned', 'staging')
                   ORDER BY CASE t2.state WHEN 'assigned' THEN 0 ELSE 1 END,
                            t2.id DESC
                   LIMIT 1
               )
             WHERE a.proposal_id = ?1",
        )?;
        let rows = statement.query_map([proposal_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                (
                    row.get::<_, i64>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, i64>(3)?,
                    row.get::<_, Option<i64>>(4)?,
                    row.get::<_, Option<String>>(5)?,
                    row.get::<_, Option<i64>>(6)?,
                    row.get::<_, bool>(7)?,
                ),
            ))
        })?;
        Ok(rows.collect::<std::result::Result<BTreeMap<_, _>, _>>()?)
    }
}

fn decode_attempt_status(row: &rusqlite::Row<'_>) -> rusqlite::Result<CheckAttemptStatus> {
    Ok(CheckAttemptStatus {
        id: row.get(0)?,
        state: row.get(1)?,
        created_at: row.get(2)?,
        completed_at: row.get(3)?,
        workspace_ready: row.get(4)?,
        replaced_by_attempt_id: row.get(5)?,
        reason: row.get(6)?,
    })
}

fn attempt_status_json(attempt: &CheckAttemptStatus, observed_at: i64) -> Value {
    json!({
        "attempt_id": attempt.id,
        "state": attempt.state,
        "issued_at": attempt.created_at,
        "age_seconds": observed_at.saturating_sub(attempt.created_at).max(0),
        "completed_at": attempt.completed_at,
        "workspace_ready": attempt.workspace_ready,
        "replaced_by_attempt_id": attempt.replaced_by_attempt_id,
        "reason": attempt
            .reason
            .as_deref()
            .map(|reason| crate::bounded_preview(reason, 256)),
    })
}

fn coordinator_pending_actions(status: &RequiredCheckStatus) -> Vec<&'static str> {
    let mut actions = Vec::new();
    if status.needs_recovery {
        actions.push("recover");
    } else {
        if status.can_assign {
            actions.push("check-assign");
        }
        if status.can_reassign {
            actions.push("check-reassign");
        }
    }
    actions.push("proposal-status");
    actions
}

fn with_check_result_evidence_refs(
    mut result: ToolResult,
    check_results: &BTreeMap<String, (i64, String, String)>,
) -> ToolResult {
    for (result_id, _, evidence) in check_results.values() {
        result.evidence_refs.push(EvidenceReference::sqlite_text(
            "check_results",
            *result_id,
            "evidence",
            evidence,
        ));
    }
    result
}
