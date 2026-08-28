/// Returns the number of values available for normalization.
pub fn value_count(values: &[f64]) -> usize {
    values.len()
}

#[cfg(test)]
mod tests {
    use super::value_count;

    #[test]
    fn count_is_local_to_normalization() {
        assert_eq!(value_count(&[1.0, 2.0]), 2);
    }
}
