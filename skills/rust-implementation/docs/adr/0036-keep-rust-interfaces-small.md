# Keep Rust interfaces small

Items are private by default, and `pub` is added only for a public capability
required by the Approved Task. Public interfaces remain behavior-focused,
fields stay private when mutation could break an invariant, and broad re-exports
or prelude growth are avoided. Every public-interface change triggers an
Approval Check. This may require explicit imports and small adapters, but keeps
compatibility obligations and caller knowledge limited.
