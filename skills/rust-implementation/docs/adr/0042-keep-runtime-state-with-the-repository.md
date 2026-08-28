# Keep runtime state with the repository

The Coordination Tool stores repository-specific runtime state under:

```text
<repository>/.implementation-skills/
```

This Runtime Directory contains the SQLite database, Writer Lock, recovery
files, and saved originals. It is separate from the reusable source currently
being developed under `implementation-skills/`.

The Runtime Directory is excluded from Worker Copies. The tool documents that
it should not be committed, but it never runs Git or changes `.gitignore` or
other version control settings.

Keeping state beside the repository makes its ownership and protected root
unambiguous and lets local agents find the same lock. It adds one hidden
directory to the repository and requires the repository owner to configure any
desired version control exclusion.
