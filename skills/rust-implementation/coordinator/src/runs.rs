use super::*;

impl Coordinator {
    pub fn legacy_import_barrier(&self, command: &str) -> Result<Option<ToolResult>> {
        let mut statement = self.connection.prepare(
            "SELECT l.slice_id, s.run_id, l.state
             FROM legacy_worker_copy_sources l
             JOIN slices s ON s.id = l.slice_id
             WHERE l.state <> 'imported'
             ORDER BY l.slice_id",
        )?;
        let blocked = statement
            .query_map([], |row| {
                Ok(json!({
                    "slice_id": row.get::<_, i64>(0)?,
                    "run_id": row.get::<_, i64>(1)?,
                    "state": row.get::<_, String>(2)?,
                }))
            })?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        if blocked.is_empty() {
            Ok(None)
        } else {
            Ok(Some(
                ToolResult::new(
                    command,
                    Outcome::Review,
                    "review",
                    "legacy Worker Copies must be imported before this command can continue",
                )
                .actions(&["recover", "run-show"])
                .data(json!({"legacy_worker_imports": blocked})),
            ))
        }
    }

    pub fn initialize(&self, actor: Actor) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        let mut run_statement = self.connection.prepare(
            "SELECT id, state FROM runs
             WHERE state NOT IN ('finished', 'stopped')
             ORDER BY id",
        )?;
        let unfinished_runs = run_statement
            .query_map([], |row| {
                Ok(json!({
                    "run_id": row.get::<_, i64>(0)?,
                    "state": row.get::<_, String>(1)?,
                }))
            })?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let mut recovery_statement = self
            .connection
            .prepare("SELECT proposal_id FROM recoveries ORDER BY id")?;
        let pending_recovery_proposal_ids = recovery_statement
            .query_map([], |row| row.get::<_, i64>(0))?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let mut operation_statement = self.connection.prepare(
            "SELECT id, kind, run_id, slice_id, proposal_id
             FROM operation_claims ORDER BY id",
        )?;
        let pending_operations = operation_statement
            .query_map([], |row| {
                Ok(json!({
                    "operation_id": row.get::<_, i64>(0)?,
                    "kind": row.get::<_, String>(1)?,
                    "run_id": row.get::<_, Option<i64>>(2)?,
                    "slice_id": row.get::<_, Option<i64>>(3)?,
                    "proposal_id": row.get::<_, Option<i64>>(4)?,
                }))
            })?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let mut legacy_statement = self.connection.prepare(
            "SELECT l.slice_id, s.run_id, l.state
             FROM legacy_worker_copy_sources l
             JOIN slices s ON s.id = l.slice_id
             WHERE l.state <> 'imported'
             ORDER BY l.slice_id",
        )?;
        let pending_legacy_worker_imports = legacy_statement
            .query_map([], |row| {
                Ok(json!({
                    "slice_id": row.get::<_, i64>(0)?,
                    "run_id": row.get::<_, i64>(1)?,
                    "state": row.get::<_, String>(2)?,
                }))
            })?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let recovery_required = !pending_recovery_proposal_ids.is_empty()
            || !pending_operations.is_empty()
            || !pending_legacy_worker_imports.is_empty();
        let actions: &[&str] = if recovery_required {
            &["recover", "run-show"]
        } else if unfinished_runs.is_empty() {
            &["run-create"]
        } else {
            &["run-show", "run-create"]
        };
        Ok(ToolResult::new(
            "init",
            Outcome::Pass,
            "ready",
            "coordination state is ready",
        )
        .actions(actions)
        .data(json!({
            "repository": self.root,
            "runtime_directory": self.runtime,
            "database": self.runtime.join("coordination.sqlite3"),
            "writer_lock": self.runtime.join("writer.lock"),
            "unfinished_runs": unfinished_runs,
            "recovery": {
                "required": recovery_required,
                "pending_recovery_proposal_ids": pending_recovery_proposal_ids,
                "pending_operations": pending_operations,
                "pending_legacy_worker_imports": pending_legacy_worker_imports,
            },
            "version_control_note":
                "Exclude .implementation-skills from version control if desired; this tool never changes version control settings."
        })))
    }

    pub fn create_run(
        &mut self,
        actor: Actor,
        task: &str,
        acceptance: &str,
        plan: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("task", task)?;
        require_nonempty("acceptance", acceptance)?;
        require_nonempty("work plan", plan)?;
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let unfinished_operations: i64 = transaction.query_row(
            "SELECT
                (SELECT COUNT(*) FROM recoveries) +
                (SELECT COUNT(*) FROM operation_claims) +
                (SELECT COUNT(*) FROM legacy_worker_copy_sources
                 WHERE state <> 'imported')",
            [],
            |row| row.get(0),
        )?;
        if unfinished_operations != 0 {
            return Err(Error::Invalid(
                "recover interrupted operations before creating another Run".to_owned(),
            ));
        }
        let created_at = now()?;
        transaction.execute(
            "INSERT INTO runs(task, acceptance, plan, state, created_at)
             VALUES (?1, ?2, ?3, 'baseline', ?4)",
            params![task, acceptance, plan, created_at],
        )?;
        let id = transaction.last_insert_rowid();
        transaction.execute(
            "INSERT INTO run_plan_revisions(run_id, revision, plan, created_at)
             VALUES (?1, 1, ?2, ?3)",
            params![id, plan, created_at],
        )?;
        transaction.commit()?;
        let run_context = self.refresh_run_context(id)?;
        Ok(ToolResult::new(
            "run-create",
            Outcome::Pass,
            "baseline",
            "created an implementation Run awaiting baseline verification",
        )
        .id("run_id", id)
        .actions(&["run-baseline", "run-amend-plan", "run-show"])
        .data(json!({"run_context": run_context})))
    }

    pub fn amend_run_plan(&mut self, actor: Actor, run_id: i64, plan: &str) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("work plan", plan)?;
        let mut writer = self.writer_lock("run-amend-plan")?;

        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current: Option<(String, String)> = transaction
            .query_row(
                "SELECT state, plan FROM runs WHERE id = ?1",
                [run_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        let Some((state, current_plan)) = current else {
            return Err(Error::Invalid(format!("Run {run_id} does not exist")));
        };
        if !matches!(state.as_str(), "baseline" | "baseline-fail" | "active") {
            return Err(Error::Invalid(format!(
                "Run {run_id} is {state}; Work Plan amendment requires stable baseline, baseline-fail, or active state"
            )));
        }
        if current_plan == plan {
            return Err(Error::Invalid(
                "amended Work Plan must differ from the current plan".to_owned(),
            ));
        }

        let (slice_count, open_reviews, pending_operations, pending_recoveries): (
            i64,
            i64,
            i64,
            i64,
        ) = transaction.query_row(
            "SELECT
                (SELECT COUNT(*) FROM slices WHERE run_id = ?1),
                (SELECT COUNT(*) FROM review_events
                 WHERE run_id = ?1 AND state = 'open'),
                (SELECT COUNT(*) FROM operation_claims WHERE run_id = ?1),
                (SELECT COUNT(*) FROM recoveries r
                 JOIN proposals p ON p.id = r.proposal_id
                 JOIN slices s ON s.id = p.slice_id
                 WHERE s.run_id = ?1)",
            [run_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )?;
        if slice_count != 0 {
            return Err(Error::Invalid(format!(
                "Run {run_id} already has {slice_count} Work Slice(s); its Work Plan can no longer be amended"
            )));
        }
        if open_reviews != 0 {
            return Err(Error::Invalid(format!(
                "Run {run_id} has {open_reviews} open review event(s); resolve them before amending its Work Plan"
            )));
        }
        if pending_operations != 0 || pending_recoveries != 0 {
            return Err(Error::Invalid(format!(
                "Run {run_id} has pending coordination work ({pending_operations} operation(s), {pending_recoveries} recovery record(s)); recover it before amending its Work Plan"
            )));
        }

        let (previous_revision, previous_revision_plan): (i64, String) = transaction
            .query_row(
                "SELECT revision, plan FROM run_plan_revisions
                 WHERE run_id = ?1 ORDER BY revision DESC LIMIT 1",
                [run_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?
            .ok_or_else(|| {
                Error::Invalid(format!(
                    "Run {run_id} has no initial Work Plan revision; refusing to invent history"
                ))
            })?;
        if previous_revision < 1 || previous_revision_plan != current_plan {
            return Err(Error::Invalid(format!(
                "Run {run_id} Work Plan revision history does not match its current plan"
            )));
        }
        let revision = previous_revision
            .checked_add(1)
            .ok_or_else(|| Error::Invalid(format!("Run {run_id} Work Plan revision overflow")))?;
        let changed = transaction.execute(
            "UPDATE runs SET plan = ?1
             WHERE id = ?2 AND state = ?3 AND plan = ?4",
            params![plan, run_id, state, current_plan],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Run changed before its Work Plan amendment could be recorded".to_owned(),
            ));
        }
        transaction.execute(
            "INSERT INTO run_plan_revisions(run_id, revision, plan, created_at)
             VALUES (?1, ?2, ?3, ?4)",
            params![run_id, revision, plan, now()?],
        )?;
        record_history(
            &transaction,
            run_id,
            None,
            None,
            "work-plan",
            Some(&state),
            &state,
            &format!("Coordinator recorded Work Plan revision {revision}"),
        )?;
        transaction.commit()?;

        let run_context = self.refresh_run_context_locked(run_id)?;
        writer.release()?;
        let actions: &[&str] = match state.as_str() {
            "active" => &["slice-add", "run-amend-plan", "run-finish", "run-show"],
            "baseline" | "baseline-fail" => {
                &["run-baseline", "run-amend-plan", "run-finish", "run-show"]
            }
            _ => unreachable!("state was checked above"),
        };
        Ok(ToolResult::new(
            "run-amend-plan",
            Outcome::Pass,
            state,
            "recorded a new Work Plan revision before the first Work Slice",
        )
        .id("run_id", run_id)
        .id("plan_revision", revision)
        .actions(actions)
        .data(json!({
            "previous_plan": text_summary(&current_plan),
            "current_plan": text_summary(plan),
            "run_context": run_context,
        })))
    }

    pub fn verify_run_baseline(
        &mut self,
        actor: Actor,
        run_id: i64,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        require_state(
            &self.connection,
            "runs",
            run_id,
            &["baseline", "baseline-fail"],
        )?;
        let mut writer = self.writer_lock(owner)?;
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            writer.release()?;
            return Ok(ToolResult::new(
                "run-baseline",
                Outcome::Review,
                "review",
                "recovered an interrupted operation before baseline verification",
            )
            .id("run_id", run_id)
            .actions(&["review-resolve", "run-show"])
            .data(recovered.view()));
        }

        let claim = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let state: String =
            claim.query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                row.get(0)
            })?;
        if !matches!(state.as_str(), "baseline" | "baseline-fail") {
            return Err(Error::Invalid(
                "Run is no longer waiting for baseline verification".to_owned(),
            ));
        }
        let changed = claim.execute(
            "UPDATE runs SET state = 'baselining'
             WHERE id = ?1 AND state = ?2",
            params![run_id, state],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Run baseline claim lost a concurrent state change".to_owned(),
            ));
        }
        let mut reservation = insert_owned_claim(
            &claim,
            &self.temp_parent,
            "run-baseline",
            Some(run_id),
            None,
            None,
        )?;
        claim.commit()?;
        let operation_id = reservation.operation_id;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_BASELINE_CLAIM");

        self.prepare_owned_reservation(&mut reservation)?;
        let verification_copy = reservation.repository.clone();
        let copy_problem = match copy_repository(&self.root, &verification_copy) {
            Ok(_) => None,
            Err(CopyProblem::ExternalSymlink { path, target }) => Some(format!(
                "baseline Verification Copy cannot safely isolate symbolic link {path:?}: {target}"
            )),
            Err(CopyProblem::Tool(error)) => {
                let _ = self.cleanup_verification_reservation(&reservation);
                self.reset_run_operation(run_id, operation_id, "baselining", "baseline")?;
                writer.release()?;
                return Err(error);
            }
        };
        if let Some(message) = copy_problem {
            self.cleanup_verification_reservation(&reservation)?;
            let transaction = self.connection.transaction()?;
            transaction.execute(
                "UPDATE runs SET state = 'baseline-review'
                 WHERE id = ?1 AND state = 'baselining'",
                [run_id],
            )?;
            transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
            let event_id = create_review_event(
                &transaction,
                run_id,
                None,
                None,
                "baseline-verification",
                &message,
                json!({}),
            )?;
            record_history(
                &transaction,
                run_id,
                None,
                None,
                "run",
                Some("baselining"),
                "baseline-review",
                &message,
            )?;
            transaction.commit()?;
            writer.release()?;
            return Ok(ToolResult::new(
                "run-baseline",
                Outcome::Review,
                "baseline-review",
                message,
            )
            .id("run_id", run_id)
            .id("review_event_id", event_id)
            .actions(&["review-resolve", "run-show"]));
        }

        let checks = [
            ("compiler", "cargo check --workspace --all-targets"),
            (
                "clippy",
                "cargo clippy --workspace --all-targets -- -D warnings",
            ),
        ];
        let mut final_outcome = Outcome::Pass;
        let mut evidence = Vec::new();
        let mut evidence_refs = Vec::new();
        let cargo_cache = self.ensure_run_cargo_cache(run_id)?;
        for (kind, command) in checks {
            match run_command(&verification_copy, command, &cargo_cache.absolute_path) {
                Ok(output) => {
                    let outcome = if output.status.success() {
                        Outcome::Pass
                    } else {
                        Outcome::Fail
                    };
                    if outcome == Outcome::Fail {
                        final_outcome = Outcome::Fail;
                    }
                    let text = command_output(&output);
                    let evidence_id =
                        self.record_baseline_evidence(run_id, kind, command, &text, outcome)?;
                    evidence.push(command_evidence_summary(
                        "baseline_evidence_id",
                        evidence_id,
                        kind,
                        command,
                        outcome.name(),
                        &text,
                    ));
                    evidence_refs.push(EvidenceReference::sqlite_text(
                        "baseline_evidence",
                        evidence_id,
                        "output",
                        &text,
                    ));
                }
                Err(Error::Io(error)) => {
                    final_outcome = Outcome::Review;
                    let text = error.to_string();
                    let evidence_id = self.record_baseline_evidence(
                        run_id,
                        kind,
                        command,
                        &text,
                        Outcome::Review,
                    )?;
                    evidence.push(command_evidence_summary(
                        "baseline_evidence_id",
                        evidence_id,
                        kind,
                        command,
                        "review",
                        &text,
                    ));
                    evidence_refs.push(EvidenceReference::sqlite_text(
                        "baseline_evidence",
                        evidence_id,
                        "output",
                        &text,
                    ));
                    break;
                }
                Err(error) => {
                    let _ = self.cleanup_verification_reservation(&reservation);
                    self.reset_run_operation(run_id, operation_id, "baselining", "baseline")?;
                    writer.release()?;
                    return Err(error);
                }
            }
        }
        self.cleanup_verification_reservation(&reservation)?;
        let (state, message) = match final_outcome {
            Outcome::Pass => ("active", "baseline compiler and warning checks passed"),
            Outcome::Fail => (
                "baseline-fail",
                "baseline compiler or warning check failed; repair the repository before implementation",
            ),
            Outcome::Review => (
                "baseline-review",
                "a baseline command could not start; user direction is required",
            ),
        };
        let transaction = self.connection.transaction()?;
        transaction.execute(
            "UPDATE runs SET state = ?1
             WHERE id = ?2 AND state = 'baselining'",
            params![state, run_id],
        )?;
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        let event_id = if final_outcome == Outcome::Review {
            Some(create_review_event(
                &transaction,
                run_id,
                None,
                None,
                "baseline-verification",
                message,
                json!({"baseline_checks": evidence}),
            )?)
        } else {
            None
        };
        record_history(
            &transaction,
            run_id,
            None,
            None,
            "run",
            Some("baselining"),
            state,
            message,
        )?;
        transaction.commit()?;
        self.refresh_run_context_locked(run_id)?;
        writer.release()?;
        let actions: &[&str] = match final_outcome {
            Outcome::Pass => &["slice-add", "run-amend-plan", "run-show"],
            Outcome::Fail => &["run-baseline", "run-amend-plan", "run-finish", "run-show"],
            Outcome::Review => &["review-resolve", "run-show"],
        };
        let mut result = ToolResult::new("run-baseline", final_outcome, state, message)
            .id("run_id", run_id)
            .actions(actions)
            .data(json!({"baseline_checks": evidence}));
        if let Some(event_id) = event_id {
            result = result.id("review_event_id", event_id);
        }
        result.evidence_refs = evidence_refs;
        Ok(result)
    }

    pub fn finish_run(
        &mut self,
        actor: Actor,
        run_id: i64,
        status: &str,
        owner: &str,
        extra_checks: &[String],
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        if !matches!(status, "finished" | "stopped") {
            return Err(Error::Invalid(
                "run finish status must be finished or stopped".to_owned(),
            ));
        }
        let allowed_states: &[&str] = if status == "finished" {
            &["active", "review", "fail"]
        } else {
            &[
                "active",
                "review",
                "fail",
                "stopped",
                "baseline",
                "baseline-fail",
                "baseline-review",
            ]
        };
        require_state(&self.connection, "runs", run_id, allowed_states)?;
        if status == "finished" {
            let incomplete: i64 = self.connection.query_row(
                "SELECT COUNT(*) FROM slices WHERE run_id = ?1 AND state <> 'applied'",
                [run_id],
                |row| row.get(0),
            )?;
            if incomplete != 0 {
                return Err(Error::Invalid(format!(
                    "cannot finish Run {run_id}; {incomplete} Work Slices are not applied"
                )));
            }
        }
        for command in extra_checks {
            validate_command(command)?;
        }
        let mut writer = self.writer_lock(owner)?;
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            writer.release()?;
            return Ok(ToolResult::new(
                "run-finish",
                Outcome::Review,
                "review",
                "restored interrupted file updates before final verification",
            )
            .id("run_id", run_id)
            .actions(&["run-show", "review-resolve"])
            .data(recovered.view()));
        }
        let claim = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current_run_state: String =
            claim.query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                row.get(0)
            })?;
        if !allowed_states.contains(&current_run_state.as_str()) {
            return Err(Error::Invalid(format!(
                "Run {run_id} changed to {current_run_state} before final verification"
            )));
        }
        if status == "finished" {
            ensure_no_open_review(&claim, Some(run_id), None, None)?;
            let incomplete: i64 = claim.query_row(
                "SELECT COUNT(*) FROM slices
                 WHERE run_id = ?1 AND state <> 'applied'",
                [run_id],
                |row| row.get(0),
            )?;
            if incomplete != 0 {
                return Err(Error::Invalid(format!(
                    "cannot finish Run {run_id}; {incomplete} Work Slices appeared before the final lock claim"
                )));
            }
        }
        let claimed_state = if status == "finished" {
            "verifying"
        } else {
            "stopping"
        };
        let changed = claim.execute(
            "UPDATE runs SET state = ?1 WHERE id = ?2 AND state = ?3",
            params![claimed_state, run_id, current_run_state],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Run changed while final verification was being claimed".to_owned(),
            ));
        }
        if status == "stopped" {
            stop_unfinished_run_children(&claim, run_id)?;
        }
        let mut reservation = if status == "finished" {
            Some(insert_owned_claim(
                &claim,
                &self.temp_parent,
                "final-verification",
                Some(run_id),
                None,
                None,
            )?)
        } else {
            claim.execute(
                "INSERT INTO operation_claims(kind, run_id, created_at)
                 VALUES ('run-stop', ?1, ?2)",
                params![run_id, now()?],
            )?;
            None
        };
        let operation_id = reservation
            .as_ref()
            .map(|reservation| reservation.operation_id)
            .unwrap_or_else(|| claim.last_insert_rowid());
        claim.commit()?;
        if status == "finished" {
            test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_FINAL_CLAIM");
        } else {
            test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_STOP_CLAIM");
        }

        if status == "finished" {
            let reservation = reservation.as_mut().ok_or_else(|| {
                Error::Invalid(
                    "finished Run did not retain its Verification Copy reservation".to_owned(),
                )
            })?;
            self.prepare_owned_reservation(reservation)?;
            let verification_copy = &reservation.repository;
            match copy_repository(&self.root, verification_copy) {
                Ok(_) => {}
                Err(CopyProblem::ExternalSymlink { path, target }) => {
                    self.cleanup_verification_reservation(reservation)?;
                    let message = format!(
                        "final Verification Copy cannot safely isolate symbolic link {path:?}: {target}"
                    );
                    let transaction = self.connection.transaction()?;
                    transaction.execute(
                        "UPDATE runs SET state = 'review'
                         WHERE id = ?1 AND state = 'verifying'",
                        [run_id],
                    )?;
                    transaction
                        .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
                    let event_id = create_review_event(
                        &transaction,
                        run_id,
                        None,
                        None,
                        "final-verification-symlink",
                        &message,
                        json!({"path": path, "target": target}),
                    )?;
                    transaction.commit()?;
                    writer.release()?;
                    return Ok(
                        ToolResult::new("run-finish", Outcome::Review, "review", message)
                            .id("run_id", run_id)
                            .id("review_event_id", event_id)
                            .actions(&["review-resolve", "run-show"]),
                    );
                }
                Err(CopyProblem::Tool(error)) => {
                    self.cleanup_verification_reservation(reservation)?;
                    let transaction = self.connection.transaction()?;
                    transaction.execute(
                        "UPDATE runs SET state = 'active'
                         WHERE id = ?1 AND state = 'verifying'",
                        [run_id],
                    )?;
                    transaction
                        .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
                    transaction.commit()?;
                    writer.release()?;
                    return Err(error);
                }
            }
            let mandatory = [
                ("format", "cargo fmt --all -- --check"),
                (
                    "clippy",
                    "cargo clippy --workspace --all-targets -- -D warnings",
                ),
                ("tests", "cargo test --workspace --all-targets"),
                ("docs", "cargo test --doc"),
            ];
            let mut check_results = Vec::new();
            let mut final_evidence_refs = Vec::new();
            let mut final_outcome = Outcome::Pass;
            let cargo_cache = self.ensure_run_cargo_cache(run_id)?;
            for (kind, command) in
                mandatory
                    .into_iter()
                    .map(|(kind, command)| (kind.to_owned(), command.to_owned()))
                    .chain(extra_checks.iter().enumerate().map(|(index, command)| {
                        (format!("repository-{}", index + 1), command.clone())
                    }))
            {
                match run_command(verification_copy, &command, &cargo_cache.absolute_path) {
                    Ok(output) => {
                        let outcome = if output.status.success() {
                            Outcome::Pass
                        } else {
                            Outcome::Fail
                        };
                        if outcome == Outcome::Fail {
                            final_outcome = Outcome::Fail;
                        }
                        let text = command_output(&output);
                        let evidence_id =
                            self.record_final_evidence(run_id, &kind, &command, &text, outcome)?;
                        check_results.push(command_evidence_summary(
                            "final_evidence_id",
                            evidence_id,
                            &kind,
                            &command,
                            outcome.name(),
                            &text,
                        ));
                        final_evidence_refs.push(EvidenceReference::sqlite_text(
                            "final_evidence",
                            evidence_id,
                            "output",
                            &text,
                        ));
                    }
                    Err(Error::Io(error)) => {
                        if final_outcome != Outcome::Fail {
                            final_outcome = Outcome::Review;
                        }
                        let text = error.to_string();
                        let evidence_id = self.record_final_evidence(
                            run_id,
                            &kind,
                            &command,
                            &text,
                            Outcome::Review,
                        )?;
                        check_results.push(command_evidence_summary(
                            "final_evidence_id",
                            evidence_id,
                            &kind,
                            &command,
                            "review",
                            &text,
                        ));
                        final_evidence_refs.push(EvidenceReference::sqlite_text(
                            "final_evidence",
                            evidence_id,
                            "output",
                            &text,
                        ));
                    }
                    Err(error) => {
                        let _ = self.cleanup_verification_reservation(reservation);
                        let transaction = self.connection.transaction()?;
                        transaction.execute(
                            "UPDATE runs SET state = 'active'
                             WHERE id = ?1 AND state = 'verifying'",
                            [run_id],
                        )?;
                        transaction.execute(
                            "DELETE FROM operation_claims WHERE id = ?1",
                            [operation_id],
                        )?;
                        transaction.commit()?;
                        writer.release()?;
                        return Err(error);
                    }
                }
            }
            self.cleanup_verification_reservation(reservation)?;
            if final_outcome != Outcome::Pass {
                let state = if final_outcome == Outcome::Fail {
                    "fail"
                } else {
                    "review"
                };
                let transaction = self.connection.transaction()?;
                transaction.execute(
                    "UPDATE runs SET state = ?1
                     WHERE id = ?2 AND state = 'verifying'",
                    params![state, run_id],
                )?;
                transaction
                    .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
                let event_id = if final_outcome == Outcome::Review {
                    Some(create_review_event(
                        &transaction,
                        run_id,
                        None,
                        None,
                        "final-verification",
                        "a final verification command could not start",
                        json!({"final_checks": check_results}),
                    )?)
                } else {
                    None
                };
                record_history(
                    &transaction,
                    run_id,
                    None,
                    None,
                    "run",
                    Some("verifying"),
                    state,
                    "final repository verification did not pass",
                )?;
                transaction.commit()?;
                self.refresh_run_context_locked(run_id)?;
                writer.release()?;
                let actions: &[&str] = if final_outcome == Outcome::Fail {
                    &["slice-add", "run-show"]
                } else {
                    &["review-resolve", "run-show"]
                };
                let mut result = ToolResult::new(
                    "run-finish",
                    final_outcome,
                    state,
                    "final repository verification did not pass; the Run remains unfinished",
                )
                .id("run_id", run_id)
                .actions(actions)
                .data(json!({"final_checks": check_results}));
                if let Some(event_id) = event_id {
                    result = result.id("review_event_id", event_id);
                }
                result.evidence_refs = final_evidence_refs;
                return Ok(result);
            }
        }

        if status == "stopped" {
            let removed_worker_copies = self.complete_stop_operation(
                run_id,
                operation_id,
                "final verification and cleanup completed",
            )?;
            writer.release()?;
            return Ok(ToolResult::new(
                "run-finish",
                Outcome::Pass,
                status,
                "finished the Run and removed active file contents and Worker Copies",
            )
            .id("run_id", run_id)
            .actions(&["run-show", "run-create"])
            .data(json!({"removed_worker_copies": removed_worker_copies})));
        }

        let copies = self.worker_copies_for_run(run_id)?;
        for copy in &copies {
            self.remove_worker_copy_path(copy)?;
        }
        let transaction = self.connection.transaction()?;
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
            "UPDATE slices SET worker_copy = NULL, worker_token_hash = NULL
             WHERE run_id = ?1",
            [run_id],
        )?;
        transaction.execute(
            "UPDATE runs SET state = ?1, finished_at = ?2
             WHERE id = ?3 AND state = ?4",
            params![status, now()?, run_id, claimed_state],
        )?;
        if transaction.changes() != 1 {
            return Err(Error::Invalid(
                "Run changed before final completion could be recorded".to_owned(),
            ));
        }
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        record_history(
            &transaction,
            run_id,
            None,
            None,
            "run",
            Some(claimed_state),
            status,
            "final verification and cleanup completed",
        )?;
        transaction.commit()?;
        let _ = self.cleanup_run_check_workspaces(run_id);
        let _ = self.cleanup_run_proposal_snapshots(run_id);
        let _ = self.cleanup_run_context(run_id);
        self.cleanup_run_cargo_cache(run_id)?;
        writer.release()?;
        let mut result = ToolResult::new(
            "run-finish",
            Outcome::Pass,
            status,
            "finished the Run and removed active file contents and Worker Copies",
        )
        .id("run_id", run_id)
        .actions(&["run-show", "run-create"])
        .data(json!({"removed_worker_copies": copies.len()}));
        if status == "finished" {
            // The final evidence is stored before terminal cleanup. Load its
            // bounded references for this completion response.
            result.evidence_refs = self.final_evidence_references(run_id)?;
        }
        Ok(result)
    }

    pub(super) fn complete_stop_operation(
        &mut self,
        run_id: i64,
        operation_id: i64,
        history_reason: &str,
    ) -> Result<usize> {
        let copies = self.worker_copies_for_run(run_id)?;
        for copy in &copies {
            self.remove_worker_copy_path(copy)?;
        }
        let transaction = self.connection.transaction()?;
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
            "UPDATE slices SET worker_copy = NULL, worker_token_hash = NULL
             WHERE run_id = ?1",
            [run_id],
        )?;
        let changed = transaction.execute(
            "UPDATE runs SET state = 'stopped', finished_at = ?1
             WHERE id = ?2 AND state = 'stopping'",
            params![now()?, run_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Run changed before stop cleanup could be recorded".to_owned(),
            ));
        }
        let deleted = transaction.execute(
            "DELETE FROM operation_claims
             WHERE id = ?1 AND run_id = ?2 AND kind = 'run-stop'",
            params![operation_id, run_id],
        )?;
        if deleted != 1 {
            return Err(Error::Invalid(
                "durable stop claim changed before cleanup completed".to_owned(),
            ));
        }
        record_history(
            &transaction,
            run_id,
            None,
            None,
            "run",
            Some("stopping"),
            "stopped",
            history_reason,
        )?;
        transaction.commit()?;
        let _ = self.cleanup_run_check_workspaces(run_id);
        let _ = self.cleanup_run_proposal_snapshots(run_id);
        let _ = self.cleanup_run_context(run_id);
        self.cleanup_run_cargo_cache(run_id)?;
        Ok(copies.len())
    }

    fn record_baseline_evidence(
        &self,
        run_id: i64,
        kind: &str,
        command: &str,
        output: &str,
        outcome: Outcome,
    ) -> Result<i64> {
        self.connection.execute(
            "INSERT INTO baseline_evidence(
                run_id, kind, command, output, outcome, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![run_id, kind, command, output, outcome.name(), now()?],
        )?;
        Ok(self.connection.last_insert_rowid())
    }

    fn record_final_evidence(
        &self,
        run_id: i64,
        kind: &str,
        command: &str,
        output: &str,
        outcome: Outcome,
    ) -> Result<i64> {
        self.connection.execute(
            "INSERT INTO final_evidence(
                run_id, kind, command, output, outcome, created_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![run_id, kind, command, output, outcome.name(), now()?],
        )?;
        Ok(self.connection.last_insert_rowid())
    }

    fn final_evidence_references(&self, run_id: i64) -> Result<Vec<EvidenceReference>> {
        let mut statement = self
            .connection
            .prepare("SELECT id, output FROM final_evidence WHERE run_id = ?1 ORDER BY id")?;
        let rows = statement.query_map([run_id], |row| {
            Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
        })?;
        let values = rows.collect::<std::result::Result<Vec<_>, _>>()?;
        Ok(values
            .into_iter()
            .map(|(id, output)| {
                EvidenceReference::sqlite_text("final_evidence", id, "output", &output)
            })
            .collect())
    }

    pub fn show_run(&mut self, actor: Actor, run_id: i64) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        let state: String = self
            .connection
            .query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                row.get(0)
            })
            .optional()?
            .ok_or_else(|| Error::Invalid(format!("Run {run_id} does not exist")))?;
        let run_context = if matches!(state.as_str(), "finished" | "stopped") {
            json!({
                "available": false,
                "reason": "terminal Run contexts are removed after durable completion",
            })
        } else {
            self.refresh_run_context(run_id)?
        };
        let mut statement = self.connection.prepare(
            "SELECT s.id, s.behavior, s.test_boundary, s.state, s.repair_attempts,
                    COALESCE((
                        SELECT p.commit_suggestion FROM proposals p
                        WHERE p.slice_id = s.id ORDER BY p.id DESC LIMIT 1
                    ), ''),
                    s.scientific
             FROM slices s WHERE s.run_id = ?1 ORDER BY s.id LIMIT 16",
        )?;
        let rows = statement.query_map([run_id], |row| {
            let behavior = row.get::<_, String>(1)?;
            let test_boundary = row.get::<_, String>(2)?;
            let commit_suggestion = row.get::<_, String>(5)?;
            Ok(json!({
                "slice_id": row.get::<_, i64>(0)?,
                "behavior": text_summary(&behavior),
                "test_boundary": text_summary(&test_boundary),
                "state": row.get::<_, String>(3)?,
                "repair_attempts": row.get::<_, i64>(4)?,
                "commit_suggestion": text_summary(&commit_suggestion),
                "scientific": row.get::<_, bool>(6)?
            }))
        })?;
        let slices = rows.collect::<std::result::Result<Vec<_>, _>>()?;
        let slice_count: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM slices WHERE run_id = ?1",
            [run_id],
            |row| row.get(0),
        )?;
        let evidence_counts = self.run_evidence_counts(run_id)?;
        let open_reviews: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM review_events
             WHERE run_id = ?1 AND state = 'open'",
            [run_id],
            |row| row.get(0),
        )?;
        let pending_recoveries: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM recoveries r
             JOIN proposals p ON p.id = r.proposal_id
             JOIN slices s ON s.id = p.slice_id
             WHERE s.run_id = ?1",
            [run_id],
            |row| row.get(0),
        )?;
        let pending_operations: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM operation_claims WHERE run_id = ?1",
            [run_id],
            |row| row.get(0),
        )?;
        let pending_legacy_worker_imports: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM legacy_worker_copy_sources l
             JOIN slices s ON s.id = l.slice_id
             WHERE s.run_id = ?1 AND l.state <> 'imported'",
            [run_id],
            |row| row.get(0),
        )?;
        let can_amend_plan = matches!(state.as_str(), "baseline" | "baseline-fail" | "active")
            && slice_count == 0
            && open_reviews == 0
            && pending_operations == 0
            && pending_recoveries == 0
            && pending_legacy_worker_imports == 0;
        let actions: &[&str] = if pending_legacy_worker_imports > 0
            || pending_operations > 0
            || pending_recoveries > 0
        {
            &["recover", "run-show"]
        } else if open_reviews > 0 {
            &["review-resolve", "run-show"]
        } else {
            match (state.as_str(), can_amend_plan) {
                ("baseline" | "baseline-fail", true) => {
                    &["run-baseline", "run-amend-plan", "run-finish", "run-show"]
                }
                ("baseline" | "baseline-fail", false) => {
                    &["run-baseline", "run-finish", "run-show"]
                }
                ("baseline-review" | "review", _) => &["review-resolve", "run-show"],
                ("active", true) => &["slice-add", "run-amend-plan", "run-finish", "run-show"],
                ("active" | "fail", false) => &["slice-add", "run-finish", "run-show"],
                ("stopped" | "finished", _) => &["run-show", "run-create"],
                ("baselining" | "verifying" | "stopping", _) => &["recover", "run-show"],
                _ => &["run-show"],
            }
        };
        Ok(
            ToolResult::new("run-show", Outcome::Pass, state.clone(), "loaded the Run")
                .id("run_id", run_id)
                .actions(actions)
                .data(json!({
                    "run_context": run_context,
                    "slices": slices,
                    "slice_count": slice_count,
                    "slices_truncated": slice_count > 16,
                    "evidence_counts": evidence_counts,
                    "recovery": {
                        "pending_recoveries": pending_recoveries,
                        "pending_operations": pending_operations
                    },
                    "pending_legacy_worker_imports": pending_legacy_worker_imports
                })),
        )
    }

    fn run_evidence_counts(&self, run_id: i64) -> Result<Value> {
        let (tests, checks, apply, baseline, final_checks, proposals, review_events, history): (
            i64,
            i64,
            i64,
            i64,
            i64,
            i64,
            i64,
            i64,
        ) = self.connection.query_row(
            "SELECT
                (SELECT COUNT(*) FROM evidence e
                 JOIN slices s ON s.id = e.slice_id WHERE s.run_id = ?1),
                (SELECT COUNT(*) FROM check_results r
                 JOIN check_assignments a ON a.id = r.assignment_id
                 JOIN proposals p ON p.id = a.proposal_id
                 JOIN slices s ON s.id = p.slice_id WHERE s.run_id = ?1),
                (SELECT COUNT(*) FROM apply_evidence a
                 JOIN proposals p ON p.id = a.proposal_id
                 JOIN slices s ON s.id = p.slice_id WHERE s.run_id = ?1),
                (SELECT COUNT(*) FROM baseline_evidence WHERE run_id = ?1),
                (SELECT COUNT(*) FROM final_evidence WHERE run_id = ?1),
                (SELECT COUNT(*) FROM proposals p
                 JOIN slices s ON s.id = p.slice_id WHERE s.run_id = ?1),
                (SELECT COUNT(*) FROM review_events WHERE run_id = ?1),
                (SELECT COUNT(*) FROM workflow_history WHERE run_id = ?1)",
            [run_id],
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
                ))
            },
        )?;
        Ok(json!({
            "tests": tests,
            "checks": checks,
            "apply": apply,
            "baseline": baseline,
            "final": final_checks,
            "proposals": proposals,
            "review_events": review_events,
            "history": history,
        }))
    }
}

fn text_summary(value: &str) -> Value {
    json!({
        "preview": bounded_preview(value, 160),
        "size_bytes": value.len(),
        "sha256": hash_bytes(value.as_bytes()),
    })
}

fn command_evidence_summary(
    id_name: &str,
    id: i64,
    kind: &str,
    command: &str,
    outcome: &str,
    output: &str,
) -> Value {
    json!({
        id_name: id,
        "kind": kind,
        "command": bounded_preview(command, 256),
        "outcome": outcome,
        "output": {
            "size_bytes": output.len(),
            "sha256": hash_bytes(output.as_bytes()),
        },
    })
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
            "implementation-coordinator-unit-{name}-{}-{nanos}",
            std::process::id()
        ))
    }

    #[test]
    fn stopped_run_cannot_be_finished_later() {
        let root = unique_test_repository("stopped-terminal");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(
                Actor::Coordinator,
                "Keep stopped terminal",
                "A stopped Run cannot become finished",
                "Stop before baseline verification",
            )
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        let stopped = coordinator
            .finish_run(Actor::Coordinator, run_id, "stopped", "unit-test", &[])
            .unwrap();
        assert_eq!(stopped.state, "stopped");
        let error = coordinator
            .finish_run(Actor::Coordinator, run_id, "finished", "unit-test", &[])
            .unwrap_err();
        assert!(
            error
                .to_string()
                .contains("is stopped; expected active or review or fail"),
            "{error}"
        );
        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn plan_amendment_preserves_state_and_baseline_with_complete_revision_history() {
        let root = unique_test_repository("plan-amendment");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(
                Actor::Coordinator,
                "Implement behavior",
                "Behavior is observable",
                "Original plan",
            )
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        coordinator
            .connection
            .execute(
                "INSERT INTO baseline_evidence(
                    run_id, kind, command, output, outcome, created_at
                 ) VALUES (?1, 'compiler', 'cargo check', 'baseline passed', 'pass', ?2)",
                params![run_id, now().unwrap()],
            )
            .unwrap();
        coordinator
            .connection
            .execute("UPDATE runs SET state = 'active' WHERE id = ?1", [run_id])
            .unwrap();

        let amended = coordinator
            .amend_run_plan(Actor::Coordinator, run_id, "Revised vertical plan")
            .unwrap();
        assert_eq!(amended.state, "active");
        assert_eq!(amended.ids["plan_revision"], 2);
        assert!(amended
            .allowed_next_actions
            .iter()
            .any(|action| action == "run-amend-plan"));

        let (state, plan, baseline_count): (String, String, i64) = coordinator
            .connection
            .query_row(
                "SELECT r.state, r.plan,
                        (SELECT COUNT(*) FROM baseline_evidence WHERE run_id = r.id)
                 FROM runs r WHERE r.id = ?1",
                [run_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )
            .unwrap();
        assert_eq!(state, "active");
        assert_eq!(plan, "Revised vertical plan");
        assert_eq!(baseline_count, 1);
        let revisions: Vec<(i64, String)> = {
            let mut statement = coordinator
                .connection
                .prepare(
                    "SELECT revision, plan FROM run_plan_revisions
                     WHERE run_id = ?1 ORDER BY revision",
                )
                .unwrap();
            statement
                .query_map([run_id], |row| Ok((row.get(0)?, row.get(1)?)))
                .unwrap()
                .collect::<std::result::Result<_, _>>()
                .unwrap()
        };
        assert_eq!(
            revisions,
            [
                (1, "Original plan".to_owned()),
                (2, "Revised vertical plan".to_owned())
            ]
        );
        let history_reason: String = coordinator
            .connection
            .query_row(
                "SELECT reason FROM workflow_history
                 WHERE run_id = ?1 AND subject = 'work-plan'",
                [run_id],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(history_reason, "Coordinator recorded Work Plan revision 2");
        assert!(!history_reason.contains("Revised vertical plan"));
        let context_root = PathBuf::from(
            amended.data["run_context"]["absolute_root"]
                .as_str()
                .unwrap(),
        );
        assert_eq!(
            fs::read_to_string(context_root.join("work-plan.md")).unwrap(),
            "Revised vertical plan"
        );

        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn plan_amendment_is_refused_after_first_slice_and_not_advertised() {
        let root = unique_test_repository("plan-amendment-after-slice");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "Original plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        coordinator
            .connection
            .execute("UPDATE runs SET state = 'active' WHERE id = ?1", [run_id])
            .unwrap();
        coordinator
            .add_slice(
                Actor::Coordinator,
                run_id,
                "behavior",
                "test boundary",
                "cargo test --lib --offline",
                "cargo check --all-targets --offline",
                false,
                false,
                &[],
            )
            .unwrap();

        let error = coordinator
            .amend_run_plan(Actor::Coordinator, run_id, "Too late")
            .unwrap_err();
        assert!(error.to_string().contains("1 Work Slice"), "{error}");
        let revision_count: i64 = coordinator
            .connection
            .query_row(
                "SELECT COUNT(*) FROM run_plan_revisions WHERE run_id = ?1",
                [run_id],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(revision_count, 1);
        let shown = coordinator.show_run(Actor::Coordinator, run_id).unwrap();
        assert!(!shown
            .allowed_next_actions
            .iter()
            .any(|action| action == "run-amend-plan"));

        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn plan_amendment_requires_nonempty_changed_plan_without_conflicting_work() {
        let root = unique_test_repository("plan-amendment-guards");
        fs::create_dir(&root).unwrap();
        let mut coordinator = Coordinator::open(&root).unwrap();
        let run = coordinator
            .create_run(Actor::Coordinator, "task", "acceptance", "Original plan")
            .unwrap();
        let run_id = run.ids["run_id"].as_i64().unwrap();
        for invalid in ["", "   ", "Original plan"] {
            assert!(
                coordinator
                    .amend_run_plan(Actor::Coordinator, run_id, invalid)
                    .is_err(),
                "{invalid:?} must be rejected"
            );
        }
        coordinator
            .connection
            .execute(
                "INSERT INTO operation_claims(kind, run_id, created_at)
                 VALUES ('test-operation', ?1, ?2)",
                params![run_id, now().unwrap()],
            )
            .unwrap();
        let error = coordinator
            .amend_run_plan(Actor::Coordinator, run_id, "Changed plan")
            .unwrap_err();
        assert!(error.to_string().contains("pending coordination work"));

        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn plan_amendment_and_first_slice_have_one_atomic_order() {
        use std::sync::{Arc, Barrier};

        let root = unique_test_repository("plan-amendment-slice-race");
        fs::create_dir(&root).unwrap();
        let run_id = {
            let mut coordinator = Coordinator::open(&root).unwrap();
            let run = coordinator
                .create_run(Actor::Coordinator, "task", "acceptance", "Original plan")
                .unwrap();
            let run_id = run.ids["run_id"].as_i64().unwrap();
            coordinator
                .connection
                .execute("UPDATE runs SET state = 'active' WHERE id = ?1", [run_id])
                .unwrap();
            run_id
        };

        let barrier = Arc::new(Barrier::new(3));
        let amendment_root = root.clone();
        let amendment_barrier = Arc::clone(&barrier);
        let amendment = std::thread::spawn(move || {
            let mut coordinator = Coordinator::open(amendment_root).unwrap();
            amendment_barrier.wait();
            coordinator.amend_run_plan(Actor::Coordinator, run_id, "Racing plan")
        });
        let slice_root = root.clone();
        let slice_barrier = Arc::clone(&barrier);
        let slice = std::thread::spawn(move || {
            let mut coordinator = Coordinator::open(slice_root).unwrap();
            slice_barrier.wait();
            coordinator.add_slice(
                Actor::Coordinator,
                run_id,
                "behavior",
                "test boundary",
                "cargo test --lib --offline",
                "cargo check --all-targets --offline",
                false,
                false,
                &[],
            )
        });
        barrier.wait();
        let amendment = amendment.join().unwrap();
        let slice = slice.join().unwrap();
        assert!(
            slice.is_ok(),
            "the first slice should be recorded: {slice:?}"
        );

        let coordinator = Coordinator::open(&root).unwrap();
        let (plan, slice_count, revision_count): (String, i64, i64) = coordinator
            .connection
            .query_row(
                "SELECT r.plan,
                        (SELECT COUNT(*) FROM slices WHERE run_id = r.id),
                        (SELECT COUNT(*) FROM run_plan_revisions WHERE run_id = r.id)
                 FROM runs r WHERE r.id = ?1",
                [run_id],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )
            .unwrap();
        assert_eq!(slice_count, 1);
        if amendment.is_ok() {
            assert_eq!(plan, "Racing plan");
            assert_eq!(revision_count, 2);
        } else {
            assert_eq!(plan, "Original plan");
            assert_eq!(revision_count, 1);
            assert!(amendment.unwrap_err().to_string().contains("Work Slice"));
        }

        drop(coordinator);
        fs::remove_dir_all(root).unwrap();
    }
}
