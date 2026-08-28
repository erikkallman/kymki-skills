# Measure before adding performance complexity

Implementation starts with the clearest correct solution. Added complexity,
parallelism, or allocation-sensitive design requires a stated performance need
and reproducible before-and-after measurements focused on the demonstrated
bottleneck. When optimized scientific code is hard to inspect, a simple
reference implementation is retained for comparison. This may leave some
unmeasured speed available, but keeps complexity tied to evidence.
