# Support Rust projects only in version one

The first version's skills, Reference Guides, checks, and verification commands
support Rust projects only. The Coordination Tool avoids unnecessary
language-specific coupling where that costs nothing, but there is no adapter
layer or promise of another language. This gives up immediate reuse elsewhere
to keep the rules precise and the first implementation small.
