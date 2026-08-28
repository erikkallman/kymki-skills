# Organize Rust by domain capability

Rust modules are grouped and named by the domain capability they provide, such
as integration, operators, or sampling, rather than technical buckets such as
managers, helpers, or utilities.

Related data, calculations, errors, and tests remain close together. A module
is not split into one file per small type. It is split when it contains distinct
responsibilities or when the change clearly improves navigation and testing.
Modules remain private unless exposing them is required by the public API.

This requires judgment about cohesion, but keeps structure connected to the
language of the problem instead of accumulating broad technical containers.
