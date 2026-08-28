# Use explicit Rust errors

Recoverable failures use typed `Result` errors, while `Option` represents only
expected absence that needs no explanation. Non-test code avoids `unwrap`,
`expect`, and `panic!`; assertions protect genuine internal invariants rather
than validate input, and tests may use a descriptive `expect` for setup that
must succeed. This adds error types and propagation code, but makes failure
paths visible, testable, and useful to callers.
