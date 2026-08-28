# Coordinator dependencies

## Scope

The Coordination Tool keeps a small set of direct dependencies. This page
records why each dependency exists, where it comes from, and the limits of the
review. `Cargo.toml` declares compatible versions; `Cargo.lock` records the
exact versions used for reproducible tool builds.

| Dependency | Declared version and features | Locked version | Purpose | License and source |
| --- | --- | --- | --- | --- |
| `fs4` | `1.1.0`, `sync` | `1.1.0` | Hold the operating-system file lock that enforces one writer across processes. | MIT or Apache-2.0; [package](https://crates.io/crates/fs4/1.1.0), [documentation](https://docs.rs/fs4/1.1.0/fs4/) |
| `rusqlite` | `0.32.1`, `bundled` | `0.32.1` | Store Run state, Work Slices, proposals, checks, and recovery records in SQLite transactions. The `bundled` feature supplies a known SQLite build instead of depending on a system installation. | MIT; [package](https://crates.io/crates/rusqlite/0.32.1), [documentation](https://docs.rs/rusqlite/0.32.1/rusqlite/) |
| `serde` | `1.0`, `derive` | `1.0.229` | Define the versioned request, response, and stored-data shapes without hand-written serialization code. | MIT or Apache-2.0; [package](https://crates.io/crates/serde/1.0.229), [documentation](https://docs.rs/serde/1.0.229/serde/) |
| `serde_json` | `1.0` | `1.0.151` | Read and write the Coordination Tool's versioned JSON interface. | MIT or Apache-2.0; [package](https://crates.io/crates/serde_json/1.0.151), [documentation](https://docs.rs/serde_json/1.0.151/serde_json/) |
| `sha2` | `0.10.8` | `0.10.9` | Compute content hashes used to detect changed files and stale proposals. It is not used for authentication. | MIT or Apache-2.0; [package](https://crates.io/crates/sha2/0.10.9), [documentation](https://docs.rs/sha2/0.10.9/sha2/) |

The Coordination Tool declares Rust 1.84 as its minimum supported Rust
version. A dependency update is acceptable only if the complete locked graph
still builds and passes the tool's checks on Rust 1.84.

## Unsafe code boundary

The Coordination Tool's own crate does not use `unsafe` code. Operating-system
locking, SQLite bindings, and low-level hashing support may use `unsafe` inside
third-party dependencies. That does not expand the tool's own unsafe-code
policy. Adding `unsafe` to this crate requires a separate, explicit,
documented decision and approval.

## Review limits

This inventory was prepared from `Cargo.toml`, `Cargo.lock`, and the packages'
published metadata. The lockfile records crates.io sources, checksums, exact
versions, and the complete transitive graph.

This document is not a security audit and does not claim that the dependency
graph is free of vulnerabilities or license conflicts. In particular, creating
this inventory did not run `cargo audit` or `cargo deny`. Before a release, and
after dependency changes:

1. inspect the lockfile change and each newly introduced direct dependency;
2. run an available Rust advisory and license checker;
3. verify the Rust 1.84 build;
4. run formatting, warning-clean Clippy, unit and integration tests, and
   documentation tests; and
5. update this table when declared or locked direct versions change.
