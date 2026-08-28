# Restore interrupted changes before continuing

Before applying a Proposed Change, the Coordinator saves the affected originals
and writes a Recovery Record to SQLite. It updates that record as files are
replaced and removes it only after the complete change has been verified. If the
process stops midway, the next Coordinator restores the saved originals before
starting new work. This adds staging and backup files, but prevents an
interrupted multi-file change from becoming the next Run's starting state.
