//! Durable, race-safe coordination for local Rust implementation agents.
//!
//! Judgment remains in the skills. This crate only enforces roles, state
//! transitions, immutable proposals, filesystem isolation, and safe writes.

#![forbid(unsafe_code)]

use fs4::FileExt;
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};
use serde::{Serialize, Serializer};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::error::Error as StdError;
use std::fmt;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::Output;
use std::time::{SystemTime, UNIX_EPOCH};

mod apply;
mod cargo_cache;
mod check_reassign;
mod check_workspaces;
mod checks;
mod proposals;
mod recovery;
mod repository;
mod reviews;
mod run_contexts;
mod runs;
mod slices;
mod snapshots;
mod storage;
mod verification;

use repository::*;
use storage::*;
use verification::{command_output, run_command, validate_command, validate_compiler_check};

pub const DATABASE_SCHEMA_VERSION: &str = "2";
pub const OUTPUT_SCHEMA_VERSION: &str = "2";
pub const PROPOSAL_HASH_VERSION: &str = "1";
pub const WORKER_SNAPSHOT_HASH_VERSION: &str = "1";
pub const RUNTIME_DIRECTORY: &str = ".implementation-skills";
pub const MAX_TOOL_RESULT_BYTES: usize = 16 * 1024;
const MAX_JSON_PAYLOAD_BYTES: usize = MAX_TOOL_RESULT_BYTES - 1;

#[derive(Debug)]
pub enum Error {
    Io(io::Error),
    Sql(rusqlite::Error),
    Json(serde_json::Error),
    Invalid(String),
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(error) => write!(f, "filesystem error: {error}"),
            Self::Sql(error) => write!(f, "database error: {error}"),
            Self::Json(error) => write!(f, "JSON error: {error}"),
            Self::Invalid(message) => f.write_str(message),
        }
    }
}

impl StdError for Error {}

impl From<io::Error> for Error {
    fn from(value: io::Error) -> Self {
        Self::Io(value)
    }
}

impl From<rusqlite::Error> for Error {
    fn from(value: rusqlite::Error) -> Self {
        Self::Sql(value)
    }
}

impl From<serde_json::Error> for Error {
    fn from(value: serde_json::Error) -> Self {
        Self::Json(value)
    }
}

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Actor {
    Coordinator,
    Worker,
    Checker,
}

impl Actor {
    pub fn parse(value: &str) -> Result<Self> {
        match value {
            "coordinator" => Ok(Self::Coordinator),
            "worker" => Ok(Self::Worker),
            "checker" => Ok(Self::Checker),
            _ => Err(Error::Invalid(format!(
                "unknown actor {value:?}; expected coordinator, worker, or checker"
            ))),
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::Coordinator => "coordinator",
            Self::Worker => "worker",
            Self::Checker => "checker",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CheckKind {
    Task,
    Rust,
    Scientific,
}

impl CheckKind {
    pub fn parse(value: &str) -> Result<Self> {
        match value {
            "task" => Ok(Self::Task),
            "rust" => Ok(Self::Rust),
            "scientific" => Ok(Self::Scientific),
            _ => Err(Error::Invalid(format!(
                "unknown check kind {value:?}; expected task, rust, or scientific"
            ))),
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::Task => "task",
            Self::Rust => "rust",
            Self::Scientific => "scientific",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Pass,
    Review,
    Fail,
}

impl Outcome {
    pub fn parse(value: &str) -> Result<Self> {
        match value {
            "pass" => Ok(Self::Pass),
            "review" => Ok(Self::Review),
            "fail" => Ok(Self::Fail),
            _ => Err(Error::Invalid(format!(
                "unknown outcome {value:?}; expected pass, review, or fail"
            ))),
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::Pass => "pass",
            Self::Review => "review",
            Self::Fail => "fail",
        }
    }
}

#[derive(Debug, Clone)]
pub struct ToolResult {
    pub schema_version: &'static str,
    pub command: String,
    pub outcome: String,
    pub state: String,
    pub message: String,
    pub ids: BTreeMap<String, Value>,
    pub evidence_refs: Vec<EvidenceReference>,
    pub allowed_next_actions: Vec<String>,
    pub data: Value,
}

#[derive(Debug, Clone, Serialize)]
pub struct EvidenceReference {
    pub storage: String,
    pub table: String,
    pub row_id: i64,
    pub column: String,
    pub size_bytes: usize,
    pub sha256: String,
}

impl EvidenceReference {
    pub(crate) fn sqlite_text(table: &str, row_id: i64, column: &str, value: &str) -> Self {
        Self {
            storage: "sqlite".to_owned(),
            table: table.to_owned(),
            row_id,
            column: column.to_owned(),
            size_bytes: value.len(),
            sha256: hash_bytes(value.as_bytes()),
        }
    }
}

#[derive(Serialize)]
struct SerializableToolResult {
    schema_version: &'static str,
    command: String,
    outcome: String,
    state: String,
    message: String,
    ids: BTreeMap<String, Value>,
    evidence_refs: Vec<EvidenceReference>,
    allowed_next_actions: Vec<String>,
    data: Value,
}

impl SerializableToolResult {
    fn from_result(result: &ToolResult) -> Self {
        Self {
            schema_version: result.schema_version,
            command: result.command.clone(),
            outcome: result.outcome.clone(),
            state: result.state.clone(),
            message: result.message.clone(),
            ids: result.ids.clone(),
            evidence_refs: result.evidence_refs.clone(),
            allowed_next_actions: result.allowed_next_actions.clone(),
            data: result.data.clone(),
        }
    }

    fn serialized_len(&self) -> std::result::Result<usize, serde_json::Error> {
        serde_json::to_vec(self).map(|bytes| bytes.len())
    }
}

impl Serialize for ToolResult {
    fn serialize<S>(&self, serializer: S) -> std::result::Result<S::Ok, S::Error>
    where
        S: Serializer,
    {
        let mut bounded = SerializableToolResult::from_result(self);
        let original_data =
            serde_json::to_vec(&bounded.data).map_err(<S::Error as serde::ser::Error>::custom)?;
        if bounded
            .serialized_len()
            .map_err(<S::Error as serde::ser::Error>::custom)?
            > MAX_JSON_PAYLOAD_BYTES
        {
            bounded.data = json!({
                "bounded_output": true,
                "omitted": "data",
                "size_bytes": original_data.len(),
                "sha256": hash_bytes(&original_data),
            });
        }
        if bounded
            .serialized_len()
            .map_err(<S::Error as serde::ser::Error>::custom)?
            > MAX_JSON_PAYLOAD_BYTES
        {
            bounded.command = bounded_preview(&bounded.command, 96);
            bounded.outcome = bounded_preview(&bounded.outcome, 32);
            bounded.state = bounded_preview(&bounded.state, 96);
            bounded.message = bounded_preview(&bounded.message, 512);
            bounded.allowed_next_actions = bounded
                .allowed_next_actions
                .into_iter()
                .take(32)
                .map(|action| bounded_preview(&action, 96))
                .collect();
            bounded.evidence_refs.truncate(64);
            bounded.ids = bounded
                .ids
                .into_iter()
                .take(64)
                .map(|(name, value)| {
                    let name = bounded_preview(&name, 96);
                    let encoded = serde_json::to_vec(&value).unwrap_or_default();
                    let value = if encoded.len() <= 512 {
                        value
                    } else {
                        json!({
                            "bounded_output": true,
                            "size_bytes": encoded.len(),
                            "sha256": hash_bytes(&encoded),
                        })
                    };
                    (name, value)
                })
                .collect();
        }
        if bounded
            .serialized_len()
            .map_err(<S::Error as serde::ser::Error>::custom)?
            > MAX_JSON_PAYLOAD_BYTES
        {
            bounded = SerializableToolResult {
                schema_version: self.schema_version,
                command: bounded_preview(&self.command, 96),
                outcome: bounded_preview(&self.outcome, 32),
                state: bounded_preview(&self.state, 96),
                message:
                    "Tool Result exceeded the global output limit; oversized fields were omitted"
                        .to_owned(),
                ids: BTreeMap::new(),
                evidence_refs: Vec::new(),
                allowed_next_actions: self
                    .allowed_next_actions
                    .iter()
                    .take(16)
                    .map(|action| bounded_preview(action, 96))
                    .collect(),
                data: json!({
                    "bounded_output": true,
                    "omitted": "tool_result",
                    "size_bytes": original_data.len(),
                    "sha256": hash_bytes(&original_data),
                }),
            };
        }
        bounded.serialize(serializer)
    }
}

impl ToolResult {
    fn new(
        command: impl Into<String>,
        outcome: Outcome,
        state: impl Into<String>,
        message: impl Into<String>,
    ) -> Self {
        Self {
            schema_version: OUTPUT_SCHEMA_VERSION,
            command: command.into(),
            outcome: outcome.name().to_owned(),
            state: state.into(),
            message: message.into(),
            ids: BTreeMap::new(),
            evidence_refs: Vec::new(),
            allowed_next_actions: Vec::new(),
            data: Value::Object(Default::default()),
        }
    }

    fn id(mut self, name: &str, value: impl Into<Value>) -> Self {
        self.ids.insert(name.to_owned(), value.into());
        self
    }

    fn actions(mut self, actions: &[&str]) -> Self {
        self.allowed_next_actions = actions.iter().map(|item| (*item).to_owned()).collect();
        self
    }

    fn data(mut self, data: Value) -> Self {
        self.data = data;
        self
    }

    pub fn human_text(&self) -> String {
        let ids = self
            .ids
            .iter()
            .map(|(name, value)| format!("{name}={value}"))
            .collect::<Vec<_>>()
            .join(" ");
        if ids.is_empty() {
            format!("{}: {} ({})", self.outcome, self.message, self.state)
        } else {
            format!(
                "{}: {} ({}, {})",
                self.outcome, self.message, self.state, ids
            )
        }
    }

    pub fn json_line(&self) -> Result<Vec<u8>> {
        let mut bytes = serde_json::to_vec(self)?;
        if bytes.len() > MAX_JSON_PAYLOAD_BYTES {
            return Err(Error::Invalid(
                "bounded Tool Result serializer exceeded its global limit".to_owned(),
            ));
        }
        bytes.push(b'\n');
        Ok(bytes)
    }
}

pub fn bounded_error_json_line(kind: &str, message: &str) -> Vec<u8> {
    let original = message.as_bytes();
    let mut value = json!({
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "error": {"kind": kind, "message": message}
    });
    let mut bytes = serde_json::to_vec(&value).unwrap_or_default();
    if bytes.len() > MAX_JSON_PAYLOAD_BYTES {
        value = json!({
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "error": {
                "kind": bounded_preview(kind, 96),
                "message": bounded_preview(message, 512),
                "original_size_bytes": original.len(),
                "original_sha256": hash_bytes(original),
                "bounded_output": true,
            }
        });
        bytes = serde_json::to_vec(&value).unwrap_or_else(|_| {
            br#"{"schema_version":"2","error":{"kind":"serialization","message":"could not serialize bounded tool error"}}"#.to_vec()
        });
    }
    if bytes.len() > MAX_JSON_PAYLOAD_BYTES {
        bytes = br#"{"schema_version":"2","error":{"kind":"serialization","message":"bounded tool error exceeded its global limit"}}"#.to_vec();
    }
    bytes.push(b'\n');
    bytes
}

pub(crate) fn bounded_preview(value: &str, maximum_bytes: usize) -> String {
    if value.len() <= maximum_bytes {
        return value.to_owned();
    }
    if maximum_bytes <= 3 {
        return ".".repeat(maximum_bytes);
    }
    let mut end = maximum_bytes - 3;
    while end > 0 && !value.is_char_boundary(end) {
        end -= 1;
    }
    format!("{}...", &value[..end])
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum EntryKind {
    File,
    Directory,
    Symlink,
}

impl EntryKind {
    fn name(&self) -> &'static str {
        match self {
            Self::File => "file",
            Self::Directory => "directory",
            Self::Symlink => "symlink",
        }
    }

    fn parse(value: &str) -> Result<Self> {
        match value {
            "file" => Ok(Self::File),
            "directory" => Ok(Self::Directory),
            "symlink" => Ok(Self::Symlink),
            _ => Err(Error::Invalid(format!("unknown file kind {value:?}"))),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Entry {
    path: String,
    kind: EntryKind,
    mode: u32,
    hash: String,
    content: Option<Vec<u8>>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct ProposalEntry {
    path: String,
    base_kind: Option<EntryKind>,
    base_mode: Option<u32>,
    base_hash: Option<String>,
    new_kind: Option<EntryKind>,
    new_mode: Option<u32>,
    new_hash: Option<String>,
    new_content: Option<Vec<u8>>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct EvidenceRecord {
    id: i64,
    kind: String,
    command: String,
    output: String,
    outcome: String,
}

#[derive(Debug, Default)]
struct RecoveryReport {
    proposal_ids: Vec<i64>,
    discarded_proposal_preparation_ids: Vec<i64>,
    aborted_check_attempt_ids: Vec<i64>,
    cleaned_check_attempt_ids: Vec<i64>,
    rebuilt_run_context_ids: Vec<i64>,
    cleaned_cargo_cache_run_ids: Vec<i64>,
    review_event_ids: Vec<i64>,
    completed_stop_run_ids: Vec<i64>,
    imported_legacy_worker_slice_ids: Vec<i64>,
}

impl RecoveryReport {
    fn requires_review(&self) -> bool {
        !self.review_event_ids.is_empty()
    }

    fn did_work(&self) -> bool {
        !self.proposal_ids.is_empty()
            || !self.discarded_proposal_preparation_ids.is_empty()
            || !self.aborted_check_attempt_ids.is_empty()
            || !self.cleaned_check_attempt_ids.is_empty()
            || !self.rebuilt_run_context_ids.is_empty()
            || !self.cleaned_cargo_cache_run_ids.is_empty()
            || !self.review_event_ids.is_empty()
            || !self.completed_stop_run_ids.is_empty()
            || !self.imported_legacy_worker_slice_ids.is_empty()
    }

    fn merge(&mut self, mut other: Self) {
        self.proposal_ids.append(&mut other.proposal_ids);
        self.discarded_proposal_preparation_ids
            .append(&mut other.discarded_proposal_preparation_ids);
        self.aborted_check_attempt_ids
            .append(&mut other.aborted_check_attempt_ids);
        self.cleaned_check_attempt_ids
            .append(&mut other.cleaned_check_attempt_ids);
        self.rebuilt_run_context_ids
            .append(&mut other.rebuilt_run_context_ids);
        self.cleaned_cargo_cache_run_ids
            .append(&mut other.cleaned_cargo_cache_run_ids);
        self.review_event_ids.append(&mut other.review_event_ids);
        self.completed_stop_run_ids
            .append(&mut other.completed_stop_run_ids);
        self.imported_legacy_worker_slice_ids
            .append(&mut other.imported_legacy_worker_slice_ids);
        self.proposal_ids.sort_unstable();
        self.proposal_ids.dedup();
        self.discarded_proposal_preparation_ids.sort_unstable();
        self.discarded_proposal_preparation_ids.dedup();
        self.aborted_check_attempt_ids.sort_unstable();
        self.aborted_check_attempt_ids.dedup();
        self.cleaned_check_attempt_ids.sort_unstable();
        self.cleaned_check_attempt_ids.dedup();
        self.rebuilt_run_context_ids.sort_unstable();
        self.rebuilt_run_context_ids.dedup();
        self.cleaned_cargo_cache_run_ids.sort_unstable();
        self.cleaned_cargo_cache_run_ids.dedup();
        self.review_event_ids.sort_unstable();
        self.review_event_ids.dedup();
        self.completed_stop_run_ids.sort_unstable();
        self.completed_stop_run_ids.dedup();
        self.imported_legacy_worker_slice_ids.sort_unstable();
        self.imported_legacy_worker_slice_ids.dedup();
    }

    fn view(&self) -> Value {
        json!({
            "recovered_proposal_ids": self.proposal_ids,
            "discarded_proposal_preparation_ids": self.discarded_proposal_preparation_ids,
            "aborted_check_attempt_ids": self.aborted_check_attempt_ids,
            "cleaned_check_attempt_ids": self.cleaned_check_attempt_ids,
            "rebuilt_run_context_ids": self.rebuilt_run_context_ids,
            "cleaned_cargo_cache_run_ids": self.cleaned_cargo_cache_run_ids,
            "review_event_ids": self.review_event_ids,
            "completed_stop_run_ids": self.completed_stop_run_ids,
            "imported_legacy_worker_slice_ids": self.imported_legacy_worker_slice_ids,
        })
    }
}

pub struct Coordinator {
    root: PathBuf,
    runtime: PathBuf,
    temp_parent: PathBuf,
    connection: Connection,
}

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(char::from(DIGITS[usize::from(byte >> 4)]));
        output.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
    }
    output
}

fn require_actor(actual: Actor, expected: Actor) -> Result<()> {
    if actual == expected {
        Ok(())
    } else {
        Err(Error::Invalid(format!(
            "{} command cannot be used by actor {}",
            expected.name(),
            actual.name()
        )))
    }
}

fn require_nonempty(name: &str, value: &str) -> Result<()> {
    if value.trim().is_empty() {
        Err(Error::Invalid(format!("{name} must not be empty")))
    } else {
        Ok(())
    }
}

fn validate_commit_suggestion(value: &str) -> Result<()> {
    require_nonempty("commit suggestion", value)?;
    if value.chars().count() > 72 {
        return Err(Error::Invalid(
            "commit suggestion must be at most 72 characters".to_owned(),
        ));
    }
    if value.ends_with('.') {
        return Err(Error::Invalid(
            "commit suggestion must not end with a period".to_owned(),
        ));
    }
    Ok(())
}

fn make_token(root: &Path, id: i64) -> Result<String> {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| Error::Invalid("system clock is before the Unix epoch".to_owned()))?
        .as_nanos();
    Ok(hash_bytes(
        format!("{}:{id}:{}:{nanos}", root.display(), std::process::id()).as_bytes(),
    ))
}

fn hash_bytes(bytes: &[u8]) -> String {
    let mut digest = Sha256::new();
    digest.update(bytes);
    format!("{:x}", digest.finalize())
}

fn hash_proposal(
    changes: &[ProposalEntry],
    commit_suggestion: &str,
    evidence: &[EvidenceRecord],
) -> String {
    let mut digest = Sha256::new();
    digest.update(b"implementation-skills-proposal-v");
    digest.update(PROPOSAL_HASH_VERSION.as_bytes());
    digest.update(b"\0");
    update_hash_field(&mut digest, commit_suggestion.as_bytes());
    for change in changes {
        update_hash_field(&mut digest, change.path.as_bytes());
        update_hash_field(
            &mut digest,
            change
                .base_kind
                .as_ref()
                .map(EntryKind::name)
                .unwrap_or("absent")
                .as_bytes(),
        );
        update_hash_field(
            &mut digest,
            change
                .base_mode
                .map(|mode| mode.to_string())
                .unwrap_or_default()
                .as_bytes(),
        );
        update_hash_field(
            &mut digest,
            change.base_hash.as_deref().unwrap_or("").as_bytes(),
        );
        update_hash_field(
            &mut digest,
            change
                .new_kind
                .as_ref()
                .map(EntryKind::name)
                .unwrap_or("absent")
                .as_bytes(),
        );
        update_hash_field(
            &mut digest,
            change
                .new_mode
                .map(|mode| mode.to_string())
                .unwrap_or_default()
                .as_bytes(),
        );
        update_hash_field(
            &mut digest,
            change.new_hash.as_deref().unwrap_or("").as_bytes(),
        );
    }
    for record in evidence {
        update_hash_field(&mut digest, record.id.to_string().as_bytes());
        update_hash_field(&mut digest, record.kind.as_bytes());
        update_hash_field(&mut digest, record.command.as_bytes());
        update_hash_field(&mut digest, record.output.as_bytes());
        update_hash_field(&mut digest, record.outcome.as_bytes());
    }
    format!("{:x}", digest.finalize())
}

fn update_hash_field(digest: &mut Sha256, value: &[u8]) {
    digest.update(value.len().to_le_bytes());
    digest.update(value);
}

fn clear_inactive_proposal_blobs(transaction: &Transaction<'_>, slice_id: i64) -> Result<()> {
    transaction.execute(
        "UPDATE proposal_files SET new_content = NULL
         WHERE proposal_id IN (
            SELECT id FROM proposals WHERE slice_id = ?1 AND state <> 'checking'
         )",
        [slice_id],
    )?;
    Ok(())
}

#[cfg(test)]
mod output_tests {
    use super::*;

    #[test]
    fn oversized_tool_results_are_bounded_at_serialization() {
        let sentinel = "large-output-sentinel".repeat(4_000);
        let result = ToolResult::new("test", Outcome::Pass, "ready", "bounded")
            .id("run_id", 7)
            .actions(&["run-show"])
            .data(json!({"sentinel": sentinel}));
        let line = result.json_line().unwrap();
        assert!(line.len() <= MAX_TOOL_RESULT_BYTES);
        assert_eq!(line.last(), Some(&b'\n'));
        let value: Value = serde_json::from_slice(&line).unwrap();
        assert_eq!(value["ids"]["run_id"], 7);
        assert_eq!(value["allowed_next_actions"][0], "run-show");
        assert_eq!(value["data"]["bounded_output"], true);
        assert!(!String::from_utf8(line)
            .unwrap()
            .contains("large-output-sentinel"));
    }

    #[test]
    fn oversized_errors_are_bounded_and_keep_a_digest() {
        let line = bounded_error_json_line("invalid", &"error-sentinel".repeat(4_000));
        assert!(line.len() <= MAX_TOOL_RESULT_BYTES);
        assert_eq!(line.last(), Some(&b'\n'));
        let value: Value = serde_json::from_slice(&line).unwrap();
        assert_eq!(value["error"]["bounded_output"], true);
        assert_eq!(value["error"]["original_size_bytes"], 56_000);
        assert!(
            String::from_utf8(line)
                .unwrap()
                .matches("error-sentinel")
                .count()
                < 100
        );
    }
}
