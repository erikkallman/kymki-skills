use crate::{require_nonempty, Error, Result};
use std::path::{Component, Path};
use std::process::{Command, Output};

pub(super) fn command_output(output: &Output) -> String {
    let mut text = String::new();
    if !output.stdout.is_empty() {
        text.push_str("stdout:\n");
        text.push_str(&String::from_utf8_lossy(&output.stdout));
    }
    if !output.stderr.is_empty() {
        if !text.is_empty() {
            text.push('\n');
        }
        text.push_str("stderr:\n");
        text.push_str(&String::from_utf8_lossy(&output.stderr));
    }
    if text.is_empty() {
        text.push_str("(no output)");
    }
    text
}

pub(super) fn validate_command(command: &str) -> Result<()> {
    require_nonempty("command", command)?;
    let words = split_command(command)?;
    let executable = words
        .first()
        .ok_or_else(|| Error::Invalid("command must name an executable".to_owned()))?
        .as_str();
    if !matches!(executable, "cargo" | "rustc" | "rustdoc") {
        return Err(Error::Invalid(
            "verification commands must directly invoke cargo, rustc, or rustdoc; shells, env, Git, and other wrappers are not allowed".to_owned(),
        ));
    }
    if executable == "cargo" {
        let subcommand = words.get(1).map(String::as_str).ok_or_else(|| {
            Error::Invalid(
                "cargo verification command must name check, test, clippy, or fmt".to_owned(),
            )
        })?;
        if !matches!(subcommand, "check" | "test" | "clippy" | "fmt") {
            return Err(Error::Invalid(format!(
                "cargo subcommand {subcommand:?} is outside the v1 verification allowlist"
            )));
        }
        if subcommand == "fmt" && !words.iter().any(|word| word == "--check") {
            return Err(Error::Invalid(
                "cargo fmt verification must include --check".to_owned(),
            ));
        }
        for forbidden in [
            "--artifact-dir",
            "--config",
            "--lockfile-path",
            "--manifest-path",
            "--target-dir",
        ] {
            if words
                .iter()
                .any(|word| word == forbidden || word.starts_with(&format!("{forbidden}=")))
            {
                return Err(Error::Invalid(format!(
                    "cargo verification option {forbidden} is not allowed because it can escape or reconfigure the Verification Copy"
                )));
            }
        }
    } else if words.len() < 2 {
        return Err(Error::Invalid(format!(
            "{executable} verification must include explicit arguments"
        )));
    }
    for argument in words.iter().skip(1) {
        if argument_has_escaping_path(argument) {
            return Err(Error::Invalid(format!(
                "verification argument {argument:?} contains an absolute or parent path outside the Verification Copy"
            )));
        }
    }
    Ok(())
}

/// Validate the deliberately small `cargo test` grammar accepted for a Work
/// Slice's focused test. Cargo supports more flags than the Coordinator needs;
/// keeping this list explicit lets us identify positional test filters without
/// accidentally treating an option value as a second filter.
pub(super) fn validate_focused_test(command: &str) -> Result<()> {
    validate_command(command)?;
    let words = split_command(command)?;
    if words.first().map(String::as_str) != Some("cargo")
        || words.get(1).map(String::as_str) != Some("test")
    {
        return Err(Error::Invalid(
            "focused test must directly invoke cargo test".to_owned(),
        ));
    }

    let mut filters = Vec::new();
    let mut unsupported = Vec::new();
    let mut index = 2;
    while index < words.len() {
        let argument = words[index].as_str();
        if argument == "--" {
            // Everything after this separator belongs to the test binary, not
            // Cargo's single optional TESTNAME position.
            break;
        }
        if is_supported_cargo_test_flag(argument) {
            index += 1;
            continue;
        }
        if let Some(option) = supported_cargo_test_value_option(argument) {
            let value = words.get(index + 1).ok_or_else(|| {
                Error::Invalid(format!(
                    "focused cargo test option {option:?} requires a value"
                ))
            })?;
            if value == "--" || value.starts_with('-') {
                return Err(Error::Invalid(format!(
                    "focused cargo test option {option:?} requires a value, found {value:?}"
                )));
            }
            index += 2;
            continue;
        }
        if is_supported_cargo_test_joined_value_option(argument) {
            index += 1;
            continue;
        }
        if argument.starts_with('-') {
            unsupported.push(argument.to_owned());
        } else {
            filters.push(argument.to_owned());
        }
        index += 1;
    }

    if !unsupported.is_empty() {
        return Err(Error::Invalid(format!(
            "focused cargo test uses unsupported Cargo argument(s) before `--`: {unsupported:?}"
        )));
    }
    if filters.len() > 1 {
        return Err(Error::Invalid(format!(
            "focused cargo test accepts at most one positional test filter before `--`; found {filters:?}"
        )));
    }
    Ok(())
}

fn is_supported_cargo_test_flag(argument: &str) -> bool {
    matches!(
        argument,
        "--lib"
            | "--bins"
            | "--examples"
            | "--tests"
            | "--benches"
            | "--all-targets"
            | "--doc"
            | "--workspace"
            | "--all"
            | "--all-features"
            | "--no-default-features"
            | "--release"
            | "--ignore-rust-version"
            | "--verbose"
            | "-vv"
            | "-v"
            | "--quiet"
            | "-q"
            | "--locked"
            | "--offline"
            | "--frozen"
            | "--keep-going"
            | "--no-run"
            | "--no-fail-fast"
            | "--future-incompat-report"
    )
}

fn supported_cargo_test_value_option(argument: &str) -> Option<&str> {
    matches!(
        argument,
        "--package"
            | "-p"
            | "--exclude"
            | "--features"
            | "-F"
            | "--jobs"
            | "-j"
            | "--profile"
            | "--target"
            | "--color"
            | "--message-format"
            | "--bin"
            | "--example"
            | "--test"
            | "--bench"
    )
    .then_some(argument)
}

fn is_supported_cargo_test_joined_value_option(argument: &str) -> bool {
    [
        "--package=",
        "--exclude=",
        "--features=",
        "--jobs=",
        "--profile=",
        "--target=",
        "--color=",
        "--message-format=",
        "--bin=",
        "--example=",
        "--test=",
        "--bench=",
    ]
    .iter()
    .any(|prefix| {
        argument
            .strip_prefix(prefix)
            .is_some_and(|value| !value.is_empty())
    }) || ["-p", "-F", "-j"].iter().any(|prefix| {
        argument
            .strip_prefix(prefix)
            .is_some_and(|value| !value.is_empty() && !value.starts_with('-'))
    })
}

fn argument_has_escaping_path(argument: &str) -> bool {
    std::iter::once(argument)
        .chain(
            argument
                .match_indices('=')
                .map(|(index, _)| &argument[index + 1..]),
        )
        .filter(|candidate| !candidate.is_empty())
        .any(|candidate| {
            let path = Path::new(candidate);
            path.is_absolute()
                || path.components().any(|component| {
                    matches!(component, Component::ParentDir | Component::Prefix(_))
                })
        })
}

pub(super) fn validate_compiler_check(command: &str) -> Result<()> {
    validate_command(command)?;
    let words = split_command(command)?;
    let executable = words
        .first()
        .and_then(|word| Path::new(word).file_name())
        .and_then(|name| name.to_str())
        .unwrap_or("");
    if executable != "cargo"
        || words.get(1).map(String::as_str) != Some("check")
        || !words.iter().any(|word| word == "--all-targets")
    {
        return Err(Error::Invalid(
            "compiler check must directly run cargo check with --all-targets (workspace flags may be added)"
                .to_owned(),
        ));
    }
    Ok(())
}

fn split_command(command: &str) -> Result<Vec<String>> {
    let mut words = Vec::new();
    let mut current = String::new();
    let mut quote = None;
    let mut escaped = false;
    for character in command.chars() {
        if escaped {
            current.push(character);
            escaped = false;
            continue;
        }
        if character == '\\' && quote != Some('\'') {
            escaped = true;
            continue;
        }
        if let Some(expected) = quote {
            if character == expected {
                quote = None;
            } else {
                current.push(character);
            }
            continue;
        }
        match character {
            '\'' | '"' => quote = Some(character),
            value if value.is_whitespace() => {
                if !current.is_empty() {
                    words.push(std::mem::take(&mut current));
                }
            }
            value => current.push(value),
        }
    }
    if escaped || quote.is_some() {
        return Err(Error::Invalid(
            "command contains an unfinished quote or escape".to_owned(),
        ));
    }
    if !current.is_empty() {
        words.push(current);
    }
    if words.is_empty() {
        return Err(Error::Invalid("command must not be empty".to_owned()));
    }
    Ok(words)
}

pub(super) fn run_command(
    repository: &Path,
    command: &str,
    cargo_target_directory: &Path,
) -> Result<Output> {
    validate_command(command)?;
    let words = split_command(command)?;
    let (program, arguments) = words
        .split_first()
        .ok_or_else(|| Error::Invalid("command must not be empty".to_owned()))?;
    if !cargo_target_directory.is_absolute() {
        return Err(Error::Invalid(
            "Cargo target cache path must be absolute".to_owned(),
        ));
    }
    let mut process = Command::new(program);
    process
        .args(arguments)
        .current_dir(repository)
        .env("CARGO_TARGET_DIR", cargo_target_directory);
    for variable in [
        "CARGO_BUILD_RUSTC",
        "CARGO_BUILD_RUSTC_WRAPPER",
        "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER",
        "CARGO_BUILD_RUSTDOC",
        "CARGO_BUILD_RUSTDOCFLAGS",
        "CARGO_ENCODED_RUSTFLAGS",
        "RUSTC",
        "RUSTC_WRAPPER",
        "RUSTC_WORKSPACE_WRAPPER",
        "RUSTDOC",
        "RUSTDOCFLAGS",
        "RUSTFLAGS",
    ] {
        process.env_remove(variable);
    }
    process.output().map_err(Error::Io)
}

#[cfg(test)]
mod tests {
    use super::{split_command, validate_command, validate_focused_test};
    use std::fs;
    use std::path::{Path, PathBuf};
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn command_parser_handles_quotes_without_a_shell() {
        assert_eq!(
            split_command(r#"cargo test "name with spaces" 'another value'"#).unwrap(),
            ["cargo", "test", "name with spaces", "another value"]
        );
    }

    fn unique_test_directory(name: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "implementation-coordinator-verification-{name}-{}-{nanos}",
            std::process::id()
        ))
    }

    fn write_test_crate(repository: &Path, package_name: &str, assertion: &str) {
        fs::create_dir_all(repository.join("src")).unwrap();
        fs::write(
            repository.join("Cargo.toml"),
            format!(
                "[package]\nname = \"{package_name}\"\nversion = \"0.1.0\"\nedition = \"2021\"\nbuild = \"build.rs\"\n"
            ),
        )
        .unwrap();
        fs::write(repository.join("src/lib.rs"), "pub fn probe() {}\n").unwrap();
        fs::write(repository.join("build.rs"), assertion).unwrap();
    }

    #[test]
    fn disposable_verification_copies_share_the_external_run_cache() {
        let root = unique_test_directory("cache-reuse");
        let first = root.join("copy-one");
        let second = root.join("copy-two");
        let cache = root.join("run-cache");
        fs::create_dir_all(&cache).unwrap();
        write_test_crate(
            &first,
            "cache_probe_one",
            r#"fn main() {
                let cache = std::env::var("CARGO_TARGET_DIR").unwrap();
                std::fs::write(std::path::Path::new(&cache).join("persistent-probe"), b"first").unwrap();
                std::fs::write(std::path::Path::new(&cache).join("first-environment"), cache).unwrap();
            }
            "#,
        );
        write_test_crate(
            &second,
            "cache_probe_two",
            r#"fn main() {
                let cache = std::env::var("CARGO_TARGET_DIR").unwrap();
                assert_eq!(std::fs::read(std::path::Path::new(&cache).join("persistent-probe")).unwrap(), b"first");
                std::fs::write(std::path::Path::new(&cache).join("second-environment"), cache).unwrap();
            }
            "#,
        );
        let cache = cache.canonicalize().unwrap();
        assert!(super::run_command(&first, "cargo check --quiet", &cache)
            .unwrap()
            .status
            .success());
        fs::remove_dir_all(&first).unwrap();
        assert_eq!(fs::read(cache.join("persistent-probe")).unwrap(), b"first");
        assert!(super::run_command(&second, "cargo check --quiet", &cache)
            .unwrap()
            .status
            .success());
        let expected = cache.to_str().unwrap().as_bytes();
        assert_eq!(fs::read(cache.join("first-environment")).unwrap(), expected);
        assert_eq!(
            fs::read(cache.join("second-environment")).unwrap(),
            expected
        );
        assert!(!second.join("target").exists());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn command_parser_rejects_git() {
        assert!(validate_command("git status").is_err());
        assert!(validate_command("/usr/bin/git status").is_err());
    }

    #[test]
    fn command_policy_accepts_read_only_rust_verification() {
        for command in [
            "cargo check --all-targets",
            "cargo test --lib",
            "cargo clippy --all-targets -- -D warnings",
            "cargo fmt --check",
            "rustc --version",
            "rustdoc --version",
        ] {
            assert!(
                validate_command(command).is_ok(),
                "{command:?} should be allowed"
            );
        }
    }

    #[test]
    fn command_policy_rejects_wrappers_writes_and_escaping_paths() {
        for command in [
            "sh -c 'cargo test'",
            "env cargo test",
            "/tmp/cargo test",
            "./cargo test",
            "Cargo test",
            "cargo run",
            "cargo fmt",
            "cargo test --manifest-path ../main/Cargo.toml",
            "cargo test --manifest-path=/tmp/main/Cargo.toml",
            "cargo test --target-dir ../main-target",
            "cargo test --config build.target-dir=/tmp/main-target",
            "rustc src/lib.rs --out-dir ../main-target",
            "rustdoc src/lib.rs -o=/tmp/main-docs",
        ] {
            assert!(
                validate_command(command).is_err(),
                "{command:?} should be rejected"
            );
        }
    }

    #[test]
    fn focused_test_grammar_distinguishes_cargo_filter_from_test_binary_arguments() {
        for command in [
            "cargo test --lib",
            "cargo test --package example module::case --offline",
            "cargo test -pexample module::case -- --exact --nocapture",
            "cargo test -j8 -vv module::case",
            "cargo test --test=integration -- --ignored first second",
        ] {
            assert!(
                validate_focused_test(command).is_ok(),
                "{command:?} should be accepted"
            );
        }
    }

    #[test]
    fn focused_test_grammar_names_invalid_cargo_arguments() {
        let error = validate_focused_test("cargo test --lib a:: b:: --offline")
            .expect_err("two Cargo filters must be rejected")
            .to_string();
        assert!(error.contains("a::"), "{error}");
        assert!(error.contains("b::"), "{error}");

        let error = validate_focused_test("cargo test --unknown module::case")
            .expect_err("unsupported Cargo options must be rejected")
            .to_string();
        assert!(error.contains("--unknown"), "{error}");

        let error = validate_focused_test("cargo test --package --offline")
            .expect_err("missing option values must be rejected")
            .to_string();
        assert!(error.contains("--package"), "{error}");
        assert!(error.contains("--offline"), "{error}");

        let error = validate_focused_test("cargo test --features=")
            .expect_err("empty joined option values must be rejected")
            .to_string();
        assert!(error.contains("--features="), "{error}");
    }
}
