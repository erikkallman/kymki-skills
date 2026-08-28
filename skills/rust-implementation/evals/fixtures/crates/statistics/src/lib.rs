#![forbid(unsafe_code)]

/// Returns the middle value from an already sorted slice.
pub fn median(sorted_values: &[f64]) -> Option<f64> {
    let middle = sorted_values.len() / 2;
    match sorted_values.len() {
        0 => None,
        length if length % 2 == 0 => {
            Some((sorted_values[middle - 1] + sorted_values[middle]) / 2.0)
        }
        _ => Some(sorted_values[middle]),
    }
}

#[cfg(test)]
mod tests {
    use super::median;

    #[test]
    fn median_reads_sorted_values() {
        assert_eq!(median(&[1.0, 3.0, 8.0]), Some(3.0));
        assert_eq!(median(&[]), None);
    }
}
