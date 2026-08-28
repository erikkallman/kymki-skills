use super::*;

impl Coordinator {
    #[allow(
        clippy::too_many_arguments,
        reason = "the CLI Work Slice fields remain explicit so they cannot be confused or silently defaulted"
    )]
    pub fn add_slice(
        &mut self,
        actor: Actor,
        run_id: i64,
        behavior: &str,
        test_boundary: &str,
        focused_test: &str,
        compiler_check: &str,
        scientific: bool,
        approval_required: bool,
        dependencies: &[i64],
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("behavior", behavior)?;
        require_nonempty("test boundary", test_boundary)?;
        crate::verification::validate_focused_test(focused_test)?;
        validate_compiler_check(compiler_check)?;
        require_state(&self.connection, "runs", run_id, &["active", "fail"])?;
        let transaction = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let locked_run_state: String =
            transaction.query_row("SELECT state FROM runs WHERE id = ?1", [run_id], |row| {
                row.get(0)
            })?;
        if !matches!(locked_run_state.as_str(), "active" | "fail") {
            return Err(Error::Invalid(format!(
                "Run {run_id} changed to {locked_run_state} before the Work Slice was inserted"
            )));
        }
        ensure_no_open_review(&transaction, Some(run_id), None, None)?;
        if locked_run_state == "fail" {
            let changed = transaction.execute(
                "UPDATE runs SET state = 'active' WHERE id = ?1 AND state = 'fail'",
                [run_id],
            )?;
            if changed != 1 {
                return Err(Error::Invalid(
                    "Run changed while opening a final-verification repair slice".to_owned(),
                ));
            }
        }
        let initial_state = if approval_required {
            "planned"
        } else {
            "approved"
        };
        transaction.execute(
            "INSERT INTO slices(
                run_id, behavior, test_boundary, focused_test, compiler_check,
                scientific, state
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![
                run_id,
                behavior,
                test_boundary,
                focused_test,
                compiler_check,
                scientific,
                initial_state
            ],
        )?;
        let slice_id = transaction.last_insert_rowid();
        for dependency in dependencies {
            let dependency_run: Option<i64> = transaction
                .query_row(
                    "SELECT run_id FROM slices WHERE id = ?1",
                    [dependency],
                    |row| row.get(0),
                )
                .optional()?;
            if dependency_run != Some(run_id) {
                return Err(Error::Invalid(format!(
                    "dependency {dependency} does not belong to run {run_id}"
                )));
            }
            transaction.execute(
                "INSERT INTO slice_dependencies(slice_id, dependency_id)
                 VALUES (?1, ?2)",
                params![slice_id, dependency],
            )?;
        }
        let review_event_id = if approval_required {
            Some(create_review_event(
                &transaction,
                run_id,
                Some(slice_id),
                None,
                "work-plan-approval",
                "approve the Work Slice before starting its Worker",
                json!({"behavior": behavior, "test_boundary": test_boundary}),
            )?)
        } else {
            None
        };
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            None,
            "slice",
            None,
            initial_state,
            if approval_required {
                "Coordinator added Work Slice requiring user approval"
            } else {
                "Coordinator added one obvious local Work Slice"
            },
        )?;
        transaction.commit()?;
        let outcome = if approval_required {
            Outcome::Review
        } else {
            Outcome::Pass
        };
        let message = if approval_required {
            "recorded the Work Slice; approval is required before a Worker starts"
        } else {
            "recorded and approved one obvious local Work Slice"
        };
        let actions: &[&str] = if approval_required {
            &["slice-approve", "slice-add", "run-show"]
        } else {
            &["worker-copy", "slice-add", "run-show"]
        };
        let mut result = ToolResult::new("slice-add", outcome, initial_state, message)
            .id("run_id", run_id)
            .id("slice_id", slice_id)
            .actions(actions);
        if let Some(event_id) = review_event_id {
            result = result.id("review_event_id", event_id);
        }
        Ok(result)
    }

    pub fn approve_slice(&self, actor: Actor, slice_id: i64) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_state(&self.connection, "slices", slice_id, &["planned"])?;
        let transaction = self.connection.unchecked_transaction()?;
        let (run_id, review_event_id): (i64, i64) = transaction
            .query_row(
                "SELECT s.run_id, e.id
                 FROM slices s JOIN review_events e ON e.slice_id = s.id
                 WHERE s.id = ?1 AND e.kind = 'work-plan-approval'
                       AND e.state = 'open'
                 ORDER BY e.id DESC LIMIT 1",
                [slice_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?
            .ok_or_else(|| Error::Invalid("Work Slice has no open approval event".to_owned()))?;
        let changed = transaction.execute(
            "UPDATE slices SET state = 'approved'
             WHERE id = ?1 AND state = 'planned'",
            [slice_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Work Slice changed before approval was recorded".to_owned(),
            ));
        }
        transaction.execute(
            "UPDATE review_events SET state = 'resolved', resolved_at = ?1
             WHERE id = ?2 AND state = 'open'",
            params![now()?, review_event_id],
        )?;
        transaction.execute(
            "INSERT INTO review_decisions(
                review_event_id, decision, reason, created_at
             ) VALUES (?1, 'continue', 'user approved Work Plan', ?2)",
            params![review_event_id, now()?],
        )?;
        record_history(
            &transaction,
            run_id,
            Some(slice_id),
            None,
            "slice",
            Some("planned"),
            "approved",
            "User approved Work Slice",
        )?;
        transaction.commit()?;
        Ok(ToolResult::new(
            "slice-approve",
            Outcome::Pass,
            "approved",
            "approved the work slice",
        )
        .id("slice_id", slice_id)
        .actions(&["worker-copy"]))
    }

    pub fn create_worker_copy(
        &mut self,
        actor: Actor,
        slice_id: i64,
        owner: &str,
    ) -> Result<ToolResult> {
        require_actor(actor, Actor::Coordinator)?;
        require_nonempty("lock owner", owner)?;
        require_state(&self.connection, "slices", slice_id, &["approved"])?;
        self.require_dependencies_applied(slice_id)?;
        let mut writer = self.writer_lock(owner)?;
        let recovered = self.recover_locked()?;
        if recovered.requires_review() {
            writer.release()?;
            return Ok(ToolResult::new(
                "worker-copy",
                Outcome::Review,
                "review",
                "restored an interrupted change before creating a Worker Copy",
            )
            .id("slice_id", slice_id)
            .actions(&["run-show"])
            .data(recovered.view()));
        }
        let claim = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (run_id, run_state): (i64, String) = claim.query_row(
            "SELECT r.id, r.state FROM slices s JOIN runs r ON r.id = s.run_id
             WHERE s.id = ?1",
            [slice_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )?;
        if run_state != "active" {
            return Err(Error::Invalid(
                "parent Run is no longer active after acquiring the Writer Lock".to_owned(),
            ));
        }
        ensure_no_open_review(&claim, None, Some(slice_id), None)?;
        let pending_dependency: Option<i64> = claim
            .query_row(
                "SELECT d.dependency_id
                 FROM slice_dependencies d
                 JOIN slices s ON s.id = d.dependency_id
                 WHERE d.slice_id = ?1 AND s.state <> 'applied' LIMIT 1",
                [slice_id],
                |row| row.get(0),
            )
            .optional()?;
        if let Some(dependency) = pending_dependency {
            return Err(Error::Invalid(format!(
                "dependency Work Slice {dependency} is no longer applied"
            )));
        }
        let changed = claim.execute(
            "UPDATE slices SET state = 'snapshotting'
             WHERE id = ?1 AND state = 'approved'",
            [slice_id],
        )?;
        if changed != 1 {
            return Err(Error::Invalid(
                "Work Slice changed before the Writer Lock snapshot claim".to_owned(),
            ));
        }
        let mut reservation = insert_owned_claim(
            &claim,
            &self.temp_parent,
            "worker-copy",
            Some(run_id),
            Some(slice_id),
            None,
        )?;
        claim.commit()?;
        let operation_id = reservation.operation_id;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_WORKER_COPY_CLAIM");

        self.prepare_owned_reservation(&mut reservation)?;
        let destination = reservation.repository.clone();
        let snapshot = match copy_repository(&self.root, &destination) {
            Ok(snapshot) => snapshot,
            Err(CopyProblem::ExternalSymlink { path, target }) => {
                if self.cleanup_owned_reservation(&reservation)? == OwnedCleanup::Ambiguous {
                    return Err(Error::Invalid(
                        "Worker Copy cleanup could not prove reservation ownership".to_owned(),
                    ));
                }
                let message = format!("symbolic link {path:?} cannot be safely isolated: {target}");
                let transaction = self.connection.transaction()?;
                transaction.execute(
                    "UPDATE slices SET state = 'approved'
                     WHERE id = ?1 AND state = 'snapshotting'",
                    [slice_id],
                )?;
                transaction
                    .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
                let event_id = create_review_event(
                    &transaction,
                    run_id,
                    Some(slice_id),
                    None,
                    "worker-copy-symlink",
                    &message,
                    json!({"path": path, "target": target}),
                )?;
                transaction.commit()?;
                writer.release()?;
                return Ok(
                    ToolResult::new("worker-copy", Outcome::Review, "approved", message)
                        .id("slice_id", slice_id)
                        .id("review_event_id", event_id)
                        .actions(&["review-resolve", "run-show"]),
                );
            }
            Err(CopyProblem::Tool(error)) => {
                if self.cleanup_owned_reservation(&reservation)? == OwnedCleanup::Ambiguous {
                    return Err(Error::Invalid(
                        "Worker Copy cleanup could not prove reservation ownership".to_owned(),
                    ));
                }
                let transaction = self.connection.transaction()?;
                transaction.execute(
                    "UPDATE slices SET state = 'approved'
                     WHERE id = ?1 AND state = 'snapshotting'",
                    [slice_id],
                )?;
                transaction
                    .execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
                transaction.commit()?;
                return Err(error);
            }
        };
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_WORKER_COPY_COPY");
        let worker_token = make_token(&self.root, slice_id)?;
        let worker_token_hash = hash_bytes(worker_token.as_bytes());
        let worker_copy_storage = self.worker_copy_storage_path(&reservation);
        let transaction = self.connection.transaction()?;
        transaction.execute(
            "DELETE FROM worker_manifest WHERE slice_id = ?1",
            [slice_id],
        )?;
        {
            let mut insert = transaction.prepare(
                "INSERT INTO worker_manifest(
                    slice_id, path, kind, mode, content_hash, worker_content_hash
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            )?;
            for (source, copied) in snapshot.source_entries.iter().zip(&snapshot.copied_entries) {
                if source.path != copied.path || source.kind != copied.kind {
                    return Err(Error::Invalid(
                        "Worker Copy manifest order diverged from its source".to_owned(),
                    ));
                }
                insert.execute(params![
                    slice_id,
                    source.path,
                    source.kind.name(),
                    i64::from(source.mode),
                    source.hash,
                    copied.hash
                ])?;
            }
        }
        transaction.execute(
            "UPDATE slices
             SET state = 'working', worker_copy = ?1, worker_token_hash = ?2
             WHERE id = ?3 AND state = 'snapshotting'",
            params![worker_copy_storage, worker_token_hash, slice_id],
        )?;
        if transaction.changes() != 1 {
            return Err(Error::Invalid(
                "Work Slice changed while its Worker Copy was being recorded".to_owned(),
            ));
        }
        transaction.execute("DELETE FROM operation_claims WHERE id = ?1", [operation_id])?;
        record_history(
            &transaction,
            slice_run_id(&transaction, slice_id)?,
            Some(slice_id),
            None,
            "slice",
            Some("approved"),
            "working",
            "Coordinator created locked filesystem snapshot",
        )?;
        transaction.commit()?;
        test_crash_if_requested("IMPLEMENTATION_COORDINATOR_TEST_CRASH_AFTER_WORKER_COPY_FINALIZE");
        writer.release()?;
        Ok(ToolResult::new(
            "worker-copy",
            Outcome::Pass,
            "working",
            "created an isolated Worker Copy",
        )
        .id("slice_id", slice_id)
        .actions(&["evidence-record", "proposal-submit"])
        .data(json!({
            "repository": self.root,
            "worker_copy": destination,
            "worker_token": worker_token,
            "manifest_entries": snapshot.source_entries.len()
        })))
    }
    fn require_dependencies_applied(&self, slice_id: i64) -> Result<()> {
        let pending: Option<i64> = self
            .connection
            .query_row(
                "SELECT d.dependency_id
                 FROM slice_dependencies d
                 JOIN slices s ON s.id = d.dependency_id
                 WHERE d.slice_id = ?1 AND s.state <> 'applied'
                 LIMIT 1",
                [slice_id],
                |row| row.get(0),
            )
            .optional()?;
        match pending {
            Some(id) => Err(Error::Invalid(format!(
                "dependency Work Slice {id} has not been applied"
            ))),
            None => Ok(()),
        }
    }
}
