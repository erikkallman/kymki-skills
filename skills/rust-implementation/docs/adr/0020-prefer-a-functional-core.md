# Keep calculations pure and effects at the boundary

Rust implementations prefer a Functional Core made from small structs, enums,
pure functions, and immutable values, with mutation and external effects kept
at an Effect Boundary. Methods remain appropriate for enforcing a type's rules
or expressing a natural operation; traits require a real shared contract, and
static dispatch is preferred over trait objects. Local Mutation remains
appropriate when it improves clarity or avoids unnecessary allocation without
exposing mutable state. This gives up some object-oriented extension patterns
to make data flow, tests, and scientific reasoning easier to follow.
