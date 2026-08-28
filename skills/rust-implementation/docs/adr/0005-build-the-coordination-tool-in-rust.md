# Build the coordination tool in Rust

The Coordination Tool is a Rust library with a thin command-line interface.
Rust provides typed state transitions and testable database and filesystem
behavior, and building the tool under the same standards it enforces exposes
weaknesses in those standards early. This costs more build time and dependency
management than a standard-library Python script, but keeps the implementation
system centered on one language.
