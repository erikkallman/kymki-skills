# Keep ownership obvious

Rust ownership follows the meaning of the operation:

- borrow inputs that are only read;
- consume an input when the operation logically takes ownership; and
- return owned values when constructing new results.

A Worker does not clone significant data merely to make the borrow checker
quiet without explaining why ownership cannot remain clearer. Small,
well-understood copies or reference-count updates remain ordinary choices.

The implementation does not introduce difficult lifetimes, generic interfaces,
or unsafe code merely to avoid a small allocation. Allocation-sensitive
ownership becomes more complex only after measurement shows that the cost
matters.

This may accept a small allocation in clear code, but prevents speculative
ownership optimization from obscuring data flow.
