# Let staleness answer for the Run, not the reader

A real store of 210 Runs read 176 of them Stale, every one saying "the
environment moved since this run". Measured across the 179 executed Runs holding
a record: the commit differed on all 179, the reading interpreter on all 179, and
the interpreter's architecture on 43. Stale is how this store asks for a
recheck, and at 176 of 210 it asked for nothing in particular.

So the environment record and the digest that drives staleness are now two
things. The record keeps `python`, `machine` and `commit`, because a Run without
a fingerprint is a rumour with a timestamp (ADR 0007) and all three help diagnose
a Run that passed in August and fails in March. The digest covers the platform,
the tools, the input Artifacts, the code and the watched paths.

`python` is the interpreter of whichever process opens the store, and a command
runs as a subprocess with its own. `machine` is that interpreter's architecture,
so one laptop reports arm64 or x86_64 depending on which build reads the file.
Neither says whether the command would still pass.

## This narrows ADR 0014

That ADR skips the first element of a command as the interpreter. The rule breaks
on the commonest shape there is, `./checks/no_reported_state_spread.sh`, where the
script is the whole command: four Proofs in the real store had their script pinned
by nothing. Every element naming an existing file is hashed now, the first
included, which took coverage from 94 of 98 Proofs to 98 of 98.

A bare `python3` names no file and is skipped by that alone. An interpreter
written out in full is hashed, so a toolchain upgrade marks those Runs Stale.
That is the cost of the simpler rule, and `tools` is how a Proof records a
version it cares about without paying it.

## `watch`, and why dropping the commit needed it first

Ten Proofs in that store run `cargo run --manifest-path x/Cargo.toml`, which
compiles Rust the command never names. The commit was the only thing catching a
change to that source. Removing it alone would have turned a false Stale into a
false fresh, which is worse, so a Proof can now name paths to `watch`: a file is
hashed, a directory is hashed whole with its names, dot-entries are skipped, and
a path holding more than 500 files is refused rather than silently watching a
build tree.

A watched path has to exist. Until 2026-12-24 a path that was not there went in
as `missing`, the Run passed, and it stayed fresh whatever the source did,
because missing still matched missing. This happened to anyone who ran a Proof
with `--cwd` and wrote the path from that folder: watched paths start from the
ledger's folder. The store now refuses the Run before it writes anything. Runs
already saved that way keep their state.

On 2026-12-25 we moved the starting folder. In four practice tasks, agents wrote
watched paths from the folder in `--cwd` every time, because their command starts
there. The ledger refused eight of those Runs. Watched paths now start where the
command runs. The Run stores them as the ledger's folder names them, so a later
check still finds them, and older Runs keep their state.

## Consequences

- Every Run written under the old digest shape reads Stale once. The real store's
  Runs were already Stale, so it loses nothing.
- Staleness is a comparison and not a flag, so putting a changed file back makes
  its Runs fresh again.
- A Proof whose command compiles or imports source it does not name, and which
  names no `watch` path, has nothing pinning that source. The store cannot guess
  where it is. `SKILL.md` says so.
