#![forbid(unsafe_code)]

/// A parsed measurement pair and its unit.
#[derive(Debug, Clone, PartialEq)]
pub struct Measurement {
    pub observed: f64,
    pub expected: f64,
    pub unit: String,
}
