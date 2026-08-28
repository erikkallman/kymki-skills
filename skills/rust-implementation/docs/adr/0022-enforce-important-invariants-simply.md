# Enforce important invariants simply

Values with important invariants use checked construction and private fields,
with small structs, enums, or newtypes when they prevent meaningful mistakes.
Simpler conditions are checked at function boundaries and return typed errors.
Elaborate type-state or generic encodings require a demonstrated recurring need;
this accepts some runtime validation to keep interfaces and implementations
readable.
