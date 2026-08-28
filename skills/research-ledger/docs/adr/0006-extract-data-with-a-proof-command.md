# Extract data with a Proof command, not a selector

Most Claims are about a column, a final row, or one number, not a whole
Artifact. The extraction is written as the command of an `execution` Proof, and
the claimed value is what that command must produce. The store has no selector
concept and no per-format parser.

## Considered Options

A Selector field naming a column or a cell. Rejected because it needs a parser
for every file format, fails outright on formats the store cannot read, and
duplicates what a Proof already does. The fallback for unreadable formats would
be a Proof command anyway, leaving two mechanisms where one works.

## Consequences

An Agent cannot read a number off a CSV and type it in. It has to write the
extraction as a command. That friction is the whole reason the number still
means something in six months, when nobody remembers which column was which.
