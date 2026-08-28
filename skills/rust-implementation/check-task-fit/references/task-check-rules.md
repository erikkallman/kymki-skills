# Task Check rules

## Attempt isolation

Use the attempt ID, never the logical assignment ID, for `proposal-show` and
`check-record`. Inspect only the returned private Checker Workspace:

- `repository/` contains the immutable proposal snapshot to inspect;
- `context/task.txt` and `context/acceptance.txt` contain the approved intent;
- `context/work-plan.md` and `context/slice.json` define planned scope;
- `context/proposal-manifest.json` identifies the proposal and changed paths;
- evidence artifacts contain exact recorded command results; and
- `context/environment.json` supplies the absolute `CARGO_TARGET_DIR` for any
  Cargo command.

Do not expect large bodies in bounded JSON, access Main except as `--repo`,
enter another attempt's workspace, reveal another checker's result, edit code,
or invoke Git. Confirm that the attempt, proposal hash, and manifest agree
before judging content.

## Evidence meaning

Treat the runnable failing record as historical evidence that the original gap
existed. It may predate a repaired proposal generation. Require the focused
passing record and later affected-package record to share the exact Worker
Snapshot submitted. A content change after either record requires a fresh pair.
A compiler error is not a valid red test.

If a command is necessary, run it only inside `repository/` with
`CARGO_TARGET_DIR` set exactly from `context/environment.json`. Do not use a
local `target/` or a shared scratch directory.

## Task-fit decision

Map every applicable acceptance criterion to changed behavior and evidence.
Check that:

- the proposal delivers the slice's whole observable behavior through the
  agreed Test Boundary;
- every changed, added, and deleted path has an approved reason;
- no generated metadata, lockfile, public surface, dependency, documentation,
  or behavior widens Task Scope;
- no requested behavior, boundary, failure case, or documentation is omitted;
- documented project rules are followed or their conflict is exposed; and
- mathematical, numerical, statistical, or scientific content is marked for
  Scientific Check.

Record `pass` only after the complete check establishes fit without extra
scope. Record `fail` for a definite repairable mismatch and cite the requirement
and path/evidence. Record `review` for unclear intent, missing approval, a rule
conflict, missed scientific classification, or verification that cannot
finish. State what was checked and the precise unanswered question. Recording
the result is more important than optional commentary; incomplete work is
never `pass`.
