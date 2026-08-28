# Checked mean proposal package

## Approved Task

Add `checked_mean(&[f64]) -> Result<f64, MeanError>`.

- Empty input returns `MeanError::Empty`.
- A non-empty input containing only finite values whose sum is representable
  returns its arithmetic mean.
- A non-finite value returns `MeanError::NonFinite` with the first affected
  index.
- Add no dependency.

## Work Slice

The slice is marked scientific. Its public function is the Test Boundary.

The Evidence Plan claims only the behavior above. It uses hand-calculated
examples `[2.0, 4.0] -> 3.0` and `[7.0] -> 7.0`, plus explicit empty, `NaN`,
and infinity cases. These examples do not establish improved summation
stability or behavior when the finite sum overflows.

## Proposed Change

The change adds a public `MeanError` enum and a documented `checked_mean`
function. The function:

1. rejects an empty slice;
2. finds and reports the first non-finite value;
3. sums borrowed values without hidden state or allocation; and
4. divides by the nonzero length.

The focused integration test first ran against a compiling placeholder and
failed on the hand-calculated mean. The final proposal records the same command
passing, followed by a passing affected-package test command. Compiler and
Clippy output contain no warnings.
