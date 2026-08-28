# Schedule vertical behavior slices

The Coordinator decomposes an Approved Task into Work Slices, each delivering
one observable behavior through an agreed Test Boundary with its test, minimal
implementation, verification evidence, and suggested commit message. A slice
may cross several files or layers; organizing work by files would expose more
parallel tasks, but it would separate implementation from behavior and produce
changes that cannot be verified independently.
