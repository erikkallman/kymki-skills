/// Returns the number of paired residual inputs.
pub fn pair_count(left: &[f64], right: &[f64]) -> usize {
    left.len().min(right.len())
}

#[cfg(test)]
mod tests {
    use super::pair_count;

    #[test]
    fn count_is_local_to_residuals() {
        assert_eq!(pair_count(&[1.0, 2.0], &[3.0]), 1);
    }
}
