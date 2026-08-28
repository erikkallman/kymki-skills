# Use concrete numeric types first

Scientific implementations use the concrete numeric type required by the
Approved Task, normally `f64` for real values and the project's approved
concrete complex type for complex values. `num_complex::Complex64` is a common
choice but requires the same dependency approval as any other added crate.
Generic scalar traits are introduced only when a second real representation or
an existing public contract requires them. This may defer future reuse, but
avoids speculative traits and keeps algorithms and errors easy to read.
