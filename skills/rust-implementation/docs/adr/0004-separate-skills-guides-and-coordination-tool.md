# Separate skills, guides, and the coordination tool

One Entry Skill coordinates implementation through small Focused Skills, which
load detailed Reference Guides only when needed. A separate deterministic
Coordination Tool manages SQLite state, Worker Copies, hashes, and writes to the
Main Working Directory. Keeping judgment in skills and shared-state enforcement
in code adds a small tool to maintain, but it makes each skill easier to reuse
and prevents prose instructions from being mistaken for race protection.
