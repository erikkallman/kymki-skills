#![forbid(unsafe_code)]

use implementation_skills_coordinator::{
    bounded_error_json_line, Actor, CheckKind, Coordinator, Error, Outcome, Result, ToolResult,
};
use std::env;
use std::io::Write;
use std::path::PathBuf;
use std::process::ExitCode;

mod cli;

use cli::{print_help, Arguments};

fn main() -> ExitCode {
    match run(env::args().skip(1).collect()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            let _ = std::io::stderr().write_all(&bounded_error_json_line(
                error_kind(&error),
                &error.to_string(),
            ));
            ExitCode::from(2)
        }
    }
}

fn run(arguments: Vec<String>) -> Result<()> {
    if arguments.is_empty() || arguments.iter().any(|argument| argument == "--help") {
        print_help();
        return Ok(());
    }
    let parsed = Arguments::parse(arguments)?;
    parsed.validate_for_command()?;
    let repository = parsed
        .one("repo")
        .map(PathBuf::from)
        .unwrap_or(env::current_dir()?);
    let human = parsed.flag("human");
    let actor = parsed
        .one("actor")
        .ok_or_else(|| Error::Invalid("--actor is required".to_owned()))
        .and_then(Actor::parse)?;
    let owner = parsed
        .one("owner")
        .map(ToOwned::to_owned)
        .unwrap_or_else(|| format!("coordinator-process-{}", std::process::id()));
    let mut coordinator = Coordinator::open(repository)?;

    if !matches!(
        parsed.command.as_str(),
        "init" | "run-show" | "proposal-status" | "recover"
    ) {
        if let Some(blocked) = coordinator.legacy_import_barrier(&parsed.command)? {
            return print_result(&blocked, human);
        }
    }

    let result = match parsed.command.as_str() {
        "init" => coordinator.initialize(actor)?,
        "run-create" => coordinator.create_run(
            actor,
            parsed.required("task")?,
            parsed.required("acceptance")?,
            parsed.required("plan")?,
        )?,
        "run-amend-plan" => {
            coordinator.amend_run_plan(actor, parsed.integer("run")?, parsed.required("plan")?)?
        }
        "run-baseline" => coordinator.verify_run_baseline(actor, parsed.integer("run")?, &owner)?,
        "slice-add" => coordinator.add_slice(
            actor,
            parsed.integer("run")?,
            parsed.required("behavior")?,
            parsed.required("test-boundary")?,
            parsed.required("focused-test")?,
            parsed.required("compiler-check")?,
            parsed.flag("scientific"),
            parsed.flag("approval-required"),
            &parsed.integer_list("depends-on")?,
        )?,
        "slice-approve" => coordinator.approve_slice(actor, parsed.integer("slice")?)?,
        "worker-copy" => coordinator.create_worker_copy(actor, parsed.integer("slice")?, &owner)?,
        "evidence-record" => coordinator.record_evidence(
            actor,
            parsed.integer("slice")?,
            parsed.required("worker-token")?,
            parsed.required("kind")?,
            parsed.required("command")?,
            parsed.required("output")?,
            Outcome::parse(parsed.required("outcome")?)?,
        )?,
        "proposal-submit" => coordinator.submit_proposal_with_owner(
            actor,
            parsed.integer("slice")?,
            parsed.required("worker-token")?,
            parsed.required("commit-suggestion")?,
            &owner,
        )?,
        "check-assign" => coordinator.assign_check_with_owner(
            actor,
            parsed.integer("proposal")?,
            CheckKind::parse(parsed.required("kind")?)?,
            &owner,
        )?,
        "check-reassign" => coordinator.reassign_check_with_owner(
            actor,
            parsed.integer("attempt")?,
            parsed.required("reason")?,
            &owner,
        )?,
        "proposal-show" => coordinator.show_proposal(actor, parsed.integer("attempt")?)?,
        "check-record" => coordinator.record_check(
            actor,
            parsed.integer("attempt")?,
            parsed.required("proposal-hash")?,
            Outcome::parse(parsed.required("result")?)?,
            parsed.required("evidence")?,
        )?,
        "proposal-status" => coordinator.proposal_status(actor, parsed.integer("proposal")?)?,
        "review-resolve" => coordinator.resolve_review(
            actor,
            parsed.integer("review-event")?,
            parsed.required("decision")?,
            parsed.required("reason")?,
            &owner,
        )?,
        "apply" => coordinator.apply_proposal(actor, parsed.integer("proposal")?, &owner)?,
        "recover" => coordinator.recover(actor, &owner)?,
        "run-finish" => coordinator.finish_run(
            actor,
            parsed.integer("run")?,
            parsed.required("status")?,
            &owner,
            &parsed.many("extra-check"),
        )?,
        "run-show" => coordinator.show_run(actor, parsed.integer("run")?)?,
        command => {
            return Err(Error::Invalid(format!(
                "unknown command {command:?}; run with --help for the command list"
            )))
        }
    };
    print_result(&result, human)
}

fn print_result(result: &ToolResult, human: bool) -> Result<()> {
    if human {
        println!("{}", result.human_text());
    } else {
        std::io::stdout().write_all(&result.json_line()?)?;
    }
    Ok(())
}

fn error_kind(error: &Error) -> &'static str {
    match error {
        Error::Io(_) => "filesystem",
        Error::Sql(_) => "database",
        Error::Json(_) => "json",
        Error::Invalid(_) => "invalid-command-or-state",
    }
}
