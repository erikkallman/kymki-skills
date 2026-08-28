use implementation_skills_coordinator::{Error, Result};
use std::collections::BTreeMap;

#[derive(Debug)]
pub(super) struct Arguments {
    pub(super) command: String,
    options: BTreeMap<String, Vec<String>>,
    flags: BTreeMap<String, bool>,
}

impl Arguments {
    pub(super) fn parse(arguments: Vec<String>) -> Result<Self> {
        let mut command = None;
        let mut options: BTreeMap<String, Vec<String>> = BTreeMap::new();
        let mut flags = BTreeMap::new();
        let mut index = 0;
        while index < arguments.len() {
            let argument = &arguments[index];
            if !argument.starts_with("--") {
                if command.replace(argument.clone()).is_some() {
                    return Err(Error::Invalid(format!(
                        "unexpected positional argument {argument:?}"
                    )));
                }
                index += 1;
                continue;
            }
            let key = argument.trim_start_matches("--");
            if key.is_empty() {
                return Err(Error::Invalid("empty option name".to_owned()));
            }
            if matches!(key, "human" | "scientific" | "approval-required") {
                if flags.insert(key.to_owned(), true).is_some() {
                    return Err(Error::Invalid(format!(
                        "flag --{key} may be supplied only once"
                    )));
                }
                index += 1;
                continue;
            }
            let value = arguments
                .get(index + 1)
                .ok_or_else(|| Error::Invalid(format!("option --{key} requires a value")))?;
            if value.starts_with("--") {
                return Err(Error::Invalid(format!(
                    "option --{key} requires a value, found {value:?}"
                )));
            }
            options
                .entry(key.to_owned())
                .or_default()
                .push(value.clone());
            index += 2;
        }
        Ok(Self {
            command: command.ok_or_else(|| Error::Invalid("a command is required".to_owned()))?,
            options,
            flags,
        })
    }

    pub(super) fn one(&self, key: &str) -> Option<&str> {
        self.options
            .get(key)
            .and_then(|values| values.last())
            .map(String::as_str)
    }

    pub(super) fn required(&self, key: &str) -> Result<&str> {
        self.one(key)
            .ok_or_else(|| Error::Invalid(format!("--{key} is required")))
    }

    pub(super) fn flag(&self, key: &str) -> bool {
        self.flags.get(key).copied().unwrap_or(false)
    }

    pub(super) fn integer(&self, key: &str) -> Result<i64> {
        self.required(key)?
            .parse()
            .map_err(|_| Error::Invalid(format!("--{key} must be an integer")))
    }

    pub(super) fn integer_list(&self, key: &str) -> Result<Vec<i64>> {
        self.many(key)
            .iter()
            .flat_map(|value| value.split(','))
            .filter(|value| !value.is_empty())
            .map(|value| {
                value.parse().map_err(|_| {
                    Error::Invalid(format!("--{key} value {value:?} must be an integer"))
                })
            })
            .collect()
    }

    pub(super) fn many(&self, key: &str) -> Vec<String> {
        self.options.get(key).cloned().unwrap_or_default()
    }

    pub(super) fn validate_for_command(&self) -> Result<()> {
        let command_options: &[&str] = match self.command.as_str() {
            "init" => &[],
            "run-create" => &["task", "acceptance", "plan"],
            "run-amend-plan" => &["run", "plan"],
            "run-baseline" => &["run"],
            "slice-add" => &[
                "run",
                "behavior",
                "test-boundary",
                "focused-test",
                "compiler-check",
                "depends-on",
            ],
            "slice-approve" | "worker-copy" | "evidence-record" | "proposal-submit" => {
                match self.command.as_str() {
                    "slice-approve" | "worker-copy" => &["slice"],
                    "evidence-record" => &[
                        "slice",
                        "worker-token",
                        "kind",
                        "command",
                        "output",
                        "outcome",
                    ],
                    "proposal-submit" => &["slice", "worker-token", "commit-suggestion"],
                    _ => unreachable!(),
                }
            }
            "check-assign" => &["proposal", "kind"],
            "check-reassign" => &["attempt", "reason"],
            "proposal-show" => &["attempt"],
            "check-record" => &["attempt", "proposal-hash", "result", "evidence"],
            "proposal-status" | "apply" => &["proposal"],
            "review-resolve" => &["review-event", "decision", "reason"],
            "recover" => &[],
            "run-finish" => &["run", "status", "extra-check"],
            "run-show" => &["run"],
            _ => {
                return Err(Error::Invalid(format!(
                    "unknown command {:?}; run with --help for the command list",
                    self.command
                )));
            }
        };
        let mut allowed = vec!["repo", "actor"];
        if matches!(
            self.command.as_str(),
            "run-baseline"
                | "worker-copy"
                | "proposal-submit"
                | "check-assign"
                | "check-reassign"
                | "review-resolve"
                | "apply"
                | "recover"
                | "run-finish"
        ) {
            allowed.push("owner");
        }
        allowed.extend_from_slice(command_options);
        for (key, values) in &self.options {
            if !allowed.contains(&key.as_str()) {
                return Err(Error::Invalid(format!(
                    "unknown option --{key} for command {}",
                    self.command
                )));
            }
            if values.len() > 1 && !matches!(key.as_str(), "depends-on" | "extra-check") {
                return Err(Error::Invalid(format!(
                    "option --{key} may be supplied only once"
                )));
            }
        }
        let allowed_flags: &[&str] = match self.command.as_str() {
            "slice-add" => &["human", "scientific", "approval-required"],
            _ => &["human"],
        };
        for key in self.flags.keys() {
            if !allowed_flags.contains(&key.as_str()) {
                return Err(Error::Invalid(format!(
                    "unknown flag --{key} for command {}",
                    self.command
                )));
            }
        }
        Ok(())
    }
}

pub(super) fn print_help() {
    println!(
        "\
implementation-coordinator [--repo PATH] [--human] COMMAND OPTIONS

All workflow commands require --actor coordinator|worker|checker.
JSON schema version 2 is the default output. pass, review, and fail are
workflow data and exit successfully; invalid commands or tool failures exit 2.

Coordinator commands:
  init
  run-create --task TEXT --acceptance TEXT --plan TEXT
  run-amend-plan --run ID --plan TEXT
  run-baseline --run ID [--owner TEXT]
  slice-add --run ID --behavior TEXT --test-boundary TEXT
            --focused-test COMMAND --compiler-check COMMAND
            [--scientific] [--approval-required] [--depends-on ID[,ID]]
  slice-approve --slice ID
  worker-copy --slice ID [--owner TEXT]
  check-assign --proposal ID --kind task|rust|scientific [--owner TEXT]
  check-reassign --attempt ID --reason TEXT [--owner TEXT]
  proposal-status --proposal ID
  review-resolve --review-event ID --decision continue|revise|stop
                 --reason TEXT [--owner TEXT]
  apply --proposal ID [--owner TEXT]
  recover [--owner TEXT]
  run-finish --run ID --status finished|stopped [--extra-check COMMAND]
  run-show --run ID

Worker commands:
  evidence-record --slice ID --worker-token TOKEN
                  --kind failing|passing|package --command COMMAND
                  --output TEXT --outcome pass|fail
  proposal-submit --slice ID --worker-token TOKEN
                  --commit-suggestion TEXT [--owner TEXT]

Checker commands:
  proposal-show --attempt ID
  check-record --attempt ID --proposal-hash HASH
               --result pass|review|fail --evidence TEXT

Commands are direct argv, never shell text. Verification accepts only cargo,
rustc, or rustdoc as the executable; Git and command wrappers are rejected.
A focused command is cargo test with at most one positional filter before --;
arguments after -- are passed to the test binary."
    );
}

#[cfg(test)]
mod tests {
    use super::Arguments;

    #[test]
    fn parser_collects_repeated_values() {
        let arguments = Arguments::parse(vec![
            "run-finish".to_owned(),
            "--run".to_owned(),
            "3".to_owned(),
            "--extra-check".to_owned(),
            "cargo test -p a".to_owned(),
            "--extra-check".to_owned(),
            "cargo test -p b".to_owned(),
            "--actor".to_owned(),
            "coordinator".to_owned(),
        ])
        .unwrap();
        assert_eq!(arguments.integer("run").unwrap(), 3);
        assert_eq!(arguments.many("extra-check").len(), 2);
    }
}
