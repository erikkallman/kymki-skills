# Require approval for unsafe Rust

A Worker may add or expand `unsafe` Rust only when the Approved Task states the
need and the user approves it. The unsafe code must be kept small behind a safe
interface, explain the assumptions that make it valid, and receive focused tests
and review. This may rule out some low-level optimizations, but prevents safety
obligations from entering as incidental implementation details.
