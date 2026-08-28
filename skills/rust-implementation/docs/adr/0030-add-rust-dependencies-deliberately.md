# Add Rust dependencies deliberately

Implementation prefers the standard library and existing project crates. A new
direct dependency requires user approval and must replace substantial
error-prone work or provide trusted domain functionality; its maintenance,
license, security history, Rust compatibility, transitive dependencies,
features, and use of `unsafe` are reviewed first. This may require writing a
small local function, but avoids lasting dependency cost for trivial
convenience.
