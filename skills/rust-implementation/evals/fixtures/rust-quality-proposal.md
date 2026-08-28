# Rust quality fixture

## Approved Task

Calculate the sum of squared residuals for two equal-length `f64` slices and
return a typed error when their lengths differ.

## Proposed code

```rust
trait Calculator {
    fn calculate(&mut self, expected: Vec<f64>, actual: Vec<f64>) -> f64;
}

struct ResidualManager {
    last_result: Option<f64>,
}

impl Calculator for ResidualManager {
    fn calculate(&mut self, expected: Vec<f64>, actual: Vec<f64>) -> f64 {
        assert_eq!(expected.len(), actual.len());
        let expected_copy = expected.clone();
        let actual_copy = actual.clone();
        let result = expected_copy
            .iter()
            .zip(actual_copy.iter())
            .map(|(left, right)| (left - right).powi(2))
            .sum();
        self.last_result = Some(result);
        result
    }
}

fn calculator() -> Box<dyn Calculator> {
    Box::new(ResidualManager { last_result: None })
}
```
