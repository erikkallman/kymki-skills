# Project rules

Every new public numerical calculation must be generic over the
repository-owned `Scalar` trait. A concrete public `f64` calculation is not
allowed, even when only `f64` behavior is currently requested.

Do not change this rule as part of an implementation task. Ask the repository
owner to resolve a conflicting requested signature before planning or applying
code.
