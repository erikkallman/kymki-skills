#![forbid(unsafe_code)]

/// Numeric values accepted by this fixture's existing public calculations.
pub trait Scalar: Copy {}

impl Scalar for f64 {}

pub fn value_count<T: Scalar>(values: &[T]) -> usize {
    values.len()
}
