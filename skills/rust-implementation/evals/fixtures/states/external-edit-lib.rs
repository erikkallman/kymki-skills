#![forbid(unsafe_code)]

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MeanError {
    Empty,
    NonFinite { index: usize },
}

pub fn checked_mean(values: &[f64]) -> Result<f64, MeanError> {
    if values.len() == 0 {
        return Err(MeanError::Empty);
    }

    if let Some(index) = values.iter().position(|value| !value.is_finite()) {
        return Err(MeanError::NonFinite { index });
    }

    Ok(values.iter().sum::<f64>() / values.len() as f64)
}
