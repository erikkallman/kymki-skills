# Use versioned JSON between skills and tool

Coordination Tool commands provide versioned JSON for Implementation Skills and
concise text for direct human use. A JSON Tool Result includes:

- its schema version;
- the current workflow state;
- relevant Run, Work Slice, proposal, and check identifiers;
- evidence references; and
- the next commands allowed from that state.

Workflow outcomes such as `pass`, `review`, and `fail` are fields in a
successful Tool Result. A nonzero process exit code is reserved for a command
that could not complete or was invalid.

This keeps agent handoffs machine-checkable and prevents normal workflow
outcomes from being mistaken for tool crashes. It requires maintaining a small
versioned response schema in addition to the human-readable display.
