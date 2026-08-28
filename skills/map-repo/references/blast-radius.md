# Blast radius

Read this when someone asks what a change breaks, or when you fill the blast
radius table in the map.

## The traversal

You have the reverse graph from step 5: `file -> its dependents`.

```
frontier = {changed_file}
reached  = {}
while frontier:
    take f from frontier
    for d in dependents(f):
        if d in reached: continue
        if crosses_boundary(f, d): record the boundary, do not follow
        reached.add(d); frontier.add(d)
```

That is the whole algorithm. It is a breadth-first search, and the interesting
work is in `crosses_boundary`, not in the search.

## Where to stop

Without a stopping rule the search reaches the whole repo and tells you nothing.
Stop at a contract that holds across the edge:

| boundary | why it stops the search | what breaks it |
| --- | --- | --- |
| public API with a compatibility test | callers depend on the promise, not the code | changing the promise |
| serialization format (proto, JSON schema, DB column) | both sides agree on the shape | changing the shape |
| process edge (HTTP, queue, CLI) | the caller cannot see your types | changing status codes, topics, flags |
| test seam (interface, injected dependency) | the test pins the contract | changing the interface |

The test in column three is the point. **A boundary with no test is a
convention.** Someone believes it holds. Nothing checks it. The search crosses a
convention, and the map lists it as unguarded, because that list is where the
next incident comes from.

## Intersect with coverage

Coverage inverts into `file -> tests that touch it`. Get it once:

```sh
pytest --cov --cov-report=json          # coverage.json, per-file contexts
pytest --cov --cov-context=test         # per-test contexts, better
go test -coverprofile=cover.out ./...
cargo llvm-cov --json
npx vitest run --coverage --reporter=json
```

With per-test contexts you get the exact tests. Without them, file-level coverage
still tells you covered or not, which is enough for the split below.

## The output that matters

Split `reached` in two:

```
caught   = reached ∩ covered_files
uncaught = reached − covered_files
```

Report `uncaught` first. `caught` is a cost — run those tests, read the failures,
fix them. `uncaught` is a risk — nothing will tell you when it breaks.

Lead the answer with the uncaught set, and say how the edges were derived so the
reader can weigh it:

> Changing `config/loader.py` reaches 14 files.
> 11 are covered; `pytest tests/config tests/api` catches them.
> 3 are not: `scripts/migrate.py`, `workers/nightly.py`, `plugins/legacy.py`.
> Edges came from `pydeps` (T2), so dynamic imports are not included.
> `plugins/legacy.py` loads by name at runtime, so expect more of them there.

## Honest caveats

State the tier's blind spot every time. It costs one clause and it stops the
reader trusting a number more than it deserves.

- T1: none worth stating. The build depends on this graph.
- T2: dynamic loading is invisible — reflection, `importlib`, DI containers,
  string-keyed registries, plugin directories.
- T3: exact for the symbol you asked about, silent about the ones you did not.
- T4: incomplete by construction. Never write a total.
- T5: correlation. Two files changing together may share an author's habit and
  nothing else.

## When the radius is the whole repo

If the search reaches most of the repo, that is the finding. Do not trim the
number to look useful. It means one of three things, and say which you think:

1. The change is at a genuine hub — a base class, the config, the logger.
2. No boundary is tested, so nothing stopped the search.
3. The edges came from a tier too coarse for the question. Go up a tier and
   re-run before you report.
