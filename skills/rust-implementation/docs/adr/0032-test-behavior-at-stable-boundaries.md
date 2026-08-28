# Test behavior at stable boundaries

Tests exercise observable behavior through the Test Boundary named in the Work
Plan and do not expose private implementation solely for testing. Calculation
code is used directly; small deterministic substitutes are introduced only for
effects such as files, databases, time, randomness, or external processes.
Interaction counts and internal call order are tested only when they are part of
the behavior. This may make some failures less locally pinpointed, but lets
implementation change without rewriting its tests.
