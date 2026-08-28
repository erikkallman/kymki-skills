# Use official Rust style baselines

Default `rustfmt` owns mechanical formatting, Clippy's standard lint groups run
with warnings denied, and public interfaces follow the Rust API Guidelines. The
Shared Rules document judgment that those tools cannot enforce instead of
repeating their output. Clippy's `pedantic` and `restriction` groups are not
enabled wholesale; individual extra lints require a documented reason because
those groups intentionally contain false positives or mutually unsuitable
restrictions. A lint exception is limited to the smallest useful scope and
includes a reason; blanket suppression is forbidden, while crate-wide or
project-wide exceptions require `review`.

## References

- [Rust Style Guide](https://doc.rust-lang.org/style-guide/)
- [Rust API Guidelines](https://rust-lang.github.io/api-guidelines/)
- [Clippy documentation](https://doc.rust-lang.org/stable/clippy/index.html)
