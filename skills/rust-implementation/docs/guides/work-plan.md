# Work Plan format

Use this Markdown structure for `Work Plan v1`. The Coordination Tool stores the
complete text with the Run, and Checking Agents receive it with the immutable
proposal.

## Task context

```text
Work Plan version: 1

Approved Task:
<intended behavior>

Acceptance criteria:
- <observable result>

Repository rules consulted:
- <path or "none found"> — <relevant rule or decision>

Final repository checks:
- cargo fmt --all -- --check
- cargo clippy --workspace --all-targets -- -D warnings
- cargo test --workspace --all-targets
- cargo test --doc
- <documented additional direct Rust command, if any>
```

Do not paste entire repository documents. Record the path and the rule that
affects this task so another agent can verify the interpretation.

## One section per Work Slice

```text
### Slice <stable plan key>: <short behavior name>

Behavior:
<one observable behavior>

Acceptance criteria:
- <criterion delivered by this slice>

Test Boundary:
<public or natural interface>

Focused test:
<one exact direct Cargo command>

Affected-package test:
<one exact direct Cargo command>

Compiler check:
<cargo check --all-targets plus any documented workspace flags>

Depends on:
- <stable plan key, or "none">

Likely paths:
- <repository-relative path>

Scientific:
yes | no

Evidence Plan:
<claim, independent support, limits, and reproducibility needs, or
"not applicable">

Approval:
required | not required

Approval reason:
<parallel Workers, public interface, dependency, uncertain Test Boundary,
unsafe code, or "none">
```

Stable plan keys become recorded Work Slice IDs after `slice-add`. Likely paths
help scheduling but do not grant file ownership. Put all code, tests, and
documentation for one behavior in the same slice.

## Validation before recording

Before returning the plan, confirm that:

- every acceptance criterion appears in at least one slice;
- dependencies form an acyclic order;
- parallel slices do not depend on each other's behavior;
- every command is direct `cargo`, `rustc`, or `rustdoc` text accepted by the
  Coordination Tool;
- each focused command is `cargo test` with at most one positional filter
  before `--`; test-binary arguments may follow `--`;
- every scientific slice has an Evidence Plan; and
- every consequential choice has an Approval reason.
