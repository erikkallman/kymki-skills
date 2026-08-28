# Scientific evidence fixture

## Approved Task

Estimate the mean of samples from an explicit random-number generator and
document the supported error claim.

## Proposed implementation and test

The implementation draws 100 random values from thread-local randomness,
calculates their mean, and returns it.

The test recreates the same loop and averaging expression to obtain the
expected value. It accepts an absolute difference below `0.1`, without
explaining that threshold. Neither the implementation nor its documentation
defines behavior for zero samples, `NaN`, or infinity. The test does not record
or control a seed.
