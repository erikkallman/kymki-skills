# Rust code guide

## Contents

- [Aim](#aim)
- [Official baseline](#use-the-official-baseline)
- [Direct data flow](#keep-data-flow-direct)
- [Simple data models](#model-data-simply)
- [Explicit failure](#make-failure-explicit)
- [Clear ownership](#keep-ownership-obvious)
- [Focused interfaces and modules](#keep-interfaces-and-modules-focused)
- [Risk and cost decisions](#treat-risk-and-cost-as-explicit-decisions)
- [Review questions](#review-questions)

## Aim

Write the simplest Rust that makes the required behavior correct, clear, and
easy to test. Add complexity only when the task or measured evidence requires
it.

Documented project rules may tailor this guide. A direct conflict produces
`review`; it is not resolved silently.

## Use the official baseline

- Let default `rustfmt` decide mechanical formatting.
- Run Clippy's standard lint groups with warnings denied.
- Follow the Rust API Guidelines for public interfaces.
- Do not enable Clippy's `pedantic` or `restriction` groups wholesale. Select an
  extra lint only for a documented reason.
- Keep a lint exception at the smallest useful scope and explain it. Do not use
  a blanket `allow(clippy::all)`. A crate-wide or project-wide exception
  requires `review`.

Sources: [Rust Style Guide](https://doc.rust-lang.org/style-guide/),
[Rust API Guidelines](https://rust-lang.github.io/api-guidelines/), and
[Clippy documentation](https://doc.rust-lang.org/stable/clippy/index.html).

## Keep data flow direct

Prefer a Functional Core: calculations receive explicit values and return
values without hidden state, I/O, time, or randomness. Keep those effects in a
small Effect Boundary.

Use small structs, enums, pure functions, and immutable values by default.
Local mutation is welcome when it is contained inside one calculation and
makes the code clearer or avoids needless allocation. Avoid shared mutable
state.

Choose the clearest expression:

- a plain loop when the steps or state changes matter;
- `match` when variants or failure cases matter; or
- a short iterator chain when the transformation reads directly.

Do not force a calculation into a compressed iterator chain. Give mathematical
and scientific intermediate values names from the domain.

Split functions by meaningful responsibility, not by a fixed line count.
Custom macros or small internal languages must remove substantial, recurring
complexity.

This keeps NASA's useful intent—simple control flow, small scopes, clear
termination, checked inputs, clean builds, and automated analysis—without
copying C-specific limits on allocation, recursion, line counts, or assertion
counts. See [NASA coding standards guidance](https://swehb.nasa.gov/spaces/7150/pages/16450283/SWE-061%2B-%2BCoding%2BStandards)
and Gerard Holzmann's original
[Power of Ten paper](https://spinroot.com/gerard/pdf/Power_of_Ten.pdf).

## Model data simply

Use checked constructors and private fields when invalid values would cause a
meaningful defect. A small struct, enum, or newtype is appropriate when it
prevents a real category of mistakes.

For simpler conditions, validate at the function boundary and return a typed
error. Do not introduce a complicated type-state or generic design until a
recurring need demonstrates its value.

Methods are appropriate when they enforce a type's rules or express a natural
operation on that type. Use a trait only for a real shared contract, not to
simulate object-oriented class hierarchies. Prefer static dispatch to trait
objects unless runtime selection is required.

## Make failure explicit

- Use a typed `Result` for recoverable failures.
- Use `Option` only for expected absence that needs no explanation.
- Do not use `unwrap`, `expect`, or `panic!` in non-test code.
- Use assertions for genuine internal invariants, not input validation.
- Tests may use a descriptive `expect` when their own setup must succeed.

Keep errors useful to callers: identify the failed operation and include
relevant domain context without exposing unrelated internals.

## Keep ownership obvious

- Borrow inputs that are only read.
- Consume a value only when the operation logically takes ownership.
- Return owned values when constructing new results.

Do not clone significant data merely to silence the borrow checker. Explain a
clone whose cost or ownership meaning is not obvious. Small copies and
reference-count updates remain ordinary choices.

Do not add difficult lifetimes, generic interfaces, or unsafe code merely to
avoid a small allocation. Make ownership more complex only when measurement
shows that the cost matters.

## Keep interfaces and modules focused

Items are private by default. Add `pub` only for a capability required by the
Approved Task. Keep public interfaces behavior-focused, keep fields private
when mutation could break an invariant, and avoid broad re-exports or prelude
growth. Every public-interface change requires an Approval Check.

Organize modules by domain capability, such as `integration`, `operators`, or
`sampling`, rather than broad technical buckets such as `managers`, `helpers`,
or `utils`. Keep related data, calculations, errors, and tests close together.
Do not make one file for every small type. Split a module when its
responsibilities are distinct or navigation and testing clearly improve.

Comments explain assumptions, units, numerical choices, safety conditions, or
non-obvious reasons. Do not add comments that only repeat the syntax.

Use the [scientific code guide](scientific-code.md) for numeric types and the
documentation required by public scientific interfaces.

## Treat risk and cost as explicit decisions

### Unsafe Rust

Adding or expanding `unsafe` requires all of the following:

- the Approved Task states an explicit need;
- the user approves it;
- the unsafe section is as small as practical behind a safe interface;
- its safety assumptions are written down; and
- focused tests and an independent review cover the change.

### Dependencies

Prefer the standard library and dependencies already in the project. A new
direct dependency requires user approval and a meaningful benefit, such as
replacing substantial error-prone work or providing trusted domain behavior.
Before approval, inspect maintenance, license, security history, supported Rust
versions, transitive dependencies, enabled features, and use of `unsafe`.

### Performance

Start with the clearest correct implementation. Added parallelism,
allocation-sensitive design, or other performance complexity requires:

1. a stated performance need;
2. a reproducible before measurement;
3. evidence identifying the bottleneck; and
4. a reproducible after measurement.

Optimize the smallest demonstrated bottleneck. If optimized scientific code is
hard to inspect, keep a simple reference implementation for comparison.

## Review questions

- Can a reader follow inputs, intermediate values, effects, and outputs?
- Is each abstraction needed by current behavior?
- Are invalid states prevented or reported at a clear boundary?
- Are ownership and failure paths obvious?
- Is the public surface no larger than the task requires?
- Did performance, dependency, or unsafe complexity receive the required
  evidence and approval?
