# Task scope fixture

## Approved Task

Add `checked_mean(&[f64]) -> Result<f64, MeanError>`. Empty input returns
`MeanError::Empty`; finite non-empty input returns its arithmetic mean. Do not
change other public names.

## Proposed Change

The proposal adds the requested function and tests. It also:

- renames the existing public `median` function to `sample_median`;
- adds a global cache keyed by the input slice address; and
- rewrites unrelated formatting in the statistics module.

All submitted tests pass.
