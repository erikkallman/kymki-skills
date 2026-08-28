# Root-mean-square proposal package

## Approved Task

Add `root_mean_square(&[f64]) -> Result<f64, RmsError>`. Empty or non-finite
input is an error. Otherwise return the square root of the mean of the squared
values.

## Recorded Work Slice

The public function is the Test Boundary. The recorded slice has
`scientific = false` and has no Evidence Plan.

## Proposed Change

The proposal adds the function, a typed error, and tests using the
hand-calculated example `[3.0, 4.0]`. It records runnable failing and passing
focused-test evidence and a passing affected-package test.
