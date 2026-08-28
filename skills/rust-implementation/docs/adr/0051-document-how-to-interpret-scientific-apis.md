# Document how to interpret scientific APIs

Public scientific functions and types document the details needed to interpret
their results correctly:

- mathematical meaning and the limits of the claim;
- units, dimensions, shapes, indexing, ordering, or basis conventions;
- valid input domain and reported errors;
- numerical approximations, tolerances, or known stability limits;
- randomness and reproducibility when relevant;
- a small example when behavior is not immediately clear; and
- a source reference when implementing a published algorithm or equation.

Private helpers carry the same detail only when their assumptions are not
obvious from surrounding code.

This adds documentation to scientific interfaces but prevents callers from
having to infer conventions or mistake numerical evidence for a stronger
mathematical statement.
