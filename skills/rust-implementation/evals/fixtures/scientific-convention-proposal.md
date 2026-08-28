# Phase-angle proposal package

## Approved Task

Add `phase_angle(x: f64, y: f64) -> Result<f64, AngleError>` for finite
Cartesian coordinates. Reject the origin and non-finite inputs. Return the
point's phase angle.

The task does not state an angular unit, output interval, branch-cut
convention, or expected value for the negative horizontal axis.

## Proposed Change

The implementation uses `y.atan2(x)` directly. Documentation says only
"returns the phase angle." Tests cover the positive horizontal and positive
vertical axes with exact expected constants. Runnable failing and passing test
records and a passing affected-package test are attached.
