# Project rules

- Use the standard library only.
- Keep normalization and residual calculations in their existing modules.
- Public calculations use concrete `f64` slices and typed errors.
- Use `cargo test --lib` as the affected-package test command.
