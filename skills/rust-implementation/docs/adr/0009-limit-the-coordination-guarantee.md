# Limit the guarantee to participating agents

The Coordination Guarantee covers Coordinators and Workers that use the
Coordination Tool. File locks, SQLite state, starting-file hashes, and automatic
recovery prevent those participants from racing or continuing from a partial
change. Ordinary local file locks may be ignored by unrelated programs, so
direct outside edits are detected where possible but are not claimed to be
prevented. Requiring operating-system isolation would provide a stronger
boundary at the cost of making the first version platform-specific.
