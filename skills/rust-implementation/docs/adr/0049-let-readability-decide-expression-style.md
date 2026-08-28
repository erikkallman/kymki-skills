# Let readability decide expression style

Functional Rust means explicit data flow, limited shared state, and effects kept
at a clear boundary. It does not require expressing every calculation as an
iterator chain.

Implementation uses the clearest direct form among a plain loop, `match`, or a
short iterator pipeline. Mathematical and scientific intermediate values
receive domain names instead of being compressed into one expression.
Functions are split when doing so separates meaningful responsibilities, not
because they cross a fixed line count.

Comments explain assumptions, units, numerical choices, or non-obvious reasons
and do not repeat the syntax. Custom macros or internal languages require
substantial recurring complexity that they clearly remove.

This permits more than one surface style, but keeps the choice tied to how
easily a maintainer can follow and verify the calculation.
