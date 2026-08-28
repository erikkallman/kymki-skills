---
name: map-repo
description: Derive a falsifiable repo map from a codebase's own test suite, so an agent can find entry points, trace what depends on what, and size the blast radius of a change without reading the tree. Every claim carries the command that proves it. Use this whenever someone asks to map, index, or onboard onto a codebase, wants a CLAUDE.md or AGENTS.md that stays true, asks what breaks if they change a file, asks which tests cover a change, or hands you a large unfamiliar repo to work in. Use it also when an existing repo map has gone stale.
---

# Map repo

## What this produces

One file, `REPO_MAP.md`, written for an agent that is about to change something.

Write it for that reader, not for a new hire. An onboarding guide is read once,
front to back, by someone building a mental model. This file is read at the top
of every session by an agent that already has a task and needs three things fast:
where to start, what a change reaches, and which command proves it worked.

So it is a lookup, not an essay. Route by task, lead with the test, and carry the
proving command next to every claim. A map that cannot fail is a map that rots
without telling anyone.

Optimise for an agent's failure modes, which are not a human's:

- An agent will not sense that a paragraph is out of date. Give it a command.
- An agent will read a confident sentence as fact. Mark every guess.
- An agent burns its window on the wrong files. Route it in one table.
- An agent stops when the tests pass. Tell it which tests those are.

## The rule

**No claim without evidence.** A claim is a sentence about the repo that could be
wrong: what a module promises, what depends on it, which tests guard it.

Evidence is a command you ran and the result you saw. Not a file you read, and
not a pattern you recognised. If you cannot produce the command, the claim goes
in the Unverified section with the command that *would* prove it.

This is the whole skill. The rest is how to get evidence cheaply.

## Why tests come first

A test is the only artifact in a repo that already states intent and can be run
to prove it. Source says what the code does. A test says what someone decided it
must keep doing.

So derive the map from the test suite outward, not from the directory tree down:

- A test name is a promise, written by someone who knew the domain.
- A test's imports are a dependency edge that a green run has verified.
- Coverage inverts into `file -> tests that exercise it`, which is blast radius.
- Code no test touches is the finding. It marks where change is unsafe.

Directory structure tells you what a past developer wanted to believe. The suite
tells you what still holds.

## Order of work

Do these in order. Each step feeds the next.

### 1. Find the test command and run it

Look in the build file, CI config, and contributor docs, in that order. Run it.

Record the exact command and the pass/fail/skip counts. If the suite is slow,
run the fastest meaningful subset and say which one you ran.

If it does not run, stop and read *When there are no tests* below. Do not proceed
as if it did.

### 2. Index tests by subject

For each test file, work out what it tests: the import under test, the fixture
name, or the file path mirror (`tests/foo_test.py` -> `src/foo.py`).

Build `subject -> tests`. This index answers "what guards this" for the rest of
the run, and it is cheap because test files are small.

### 3. Read promises off the test names

For each subject, read its test names and write one line for what the module
promises. Use the repo's own words. `test_retries_on_429` yields "retries on
throttling", not "implements resilient HTTP handling".

Test names are the cheapest accurate documentation in any repo. They were
written by someone who had to make the thing pass.

### 4. Get edges at the best tier available

Never write your own import parser. Use what the repo already declares, and
record which tier each edge came from. See `references/edge-tools.md` for the
command per ecosystem.

| tier | source | trust |
| --- | --- | --- |
| T1 | build-system query (`bazel query rdeps`, `nx affected`, `cargo tree`, `go list -deps`) | exact, the build depends on it |
| T2 | module-graph tool (`madge`, `dependency-cruiser`, `jdeps`, `pydeps`, `import-linter`) | complete for static imports, blind to dynamic loading |
| T3 | language server references (Serena, any LSP) | exact per symbol, needs the server up |
| T4 | structural search (`ast-grep`, `rg`) | fast, incomplete, never call it complete |
| T5 | git co-change (`git log` on pairs of paths) | suggestive only, never proof |

Take the highest tier the repo supports and stop. Drop a tier only for the parts
the higher one cannot see.

T5 earns its place despite being weak. Files that change in the same commit are
coupled in ways no parser sees: a config key and its reader, a schema and its
three consumers, a fixture and the test that assumes its shape. Run it once at
the end and record the top pairs as suspected edges, marked as such.

### 5. Invert the edges

The forward graph answers "what does this import", which nobody asks. Store the
reverse graph, `file -> its dependents`, because "what breaks if I change this"
is the question that gets asked every time.

### 6. Size the blast radius

For a change at `X`:

1. Breadth-first search out from `X` along reverse edges.
2. Stop at a boundary (below). Record the boundary that stopped you.
3. Intersect the reached set with the test index. Those tests are the ones to run.
4. Subtract them. **What is left is the answer.** Reached, and no test catches it.

Step 4 is the point of the exercise. A dependent with a test is a cost. A
dependent with no test is a risk, and it is the only part of the output someone
needs to act on before they start.

### 7. Name the boundaries

A boundary is a place where the search stops because a contract holds across it:
a public API, a serialization format, a process edge, a database schema.

State the test that guards each one. **If no test guards it, it is not a
boundary. It is a convention, and a convention does not stop a blast radius.**
Write it down as a convention and let the search cross it.

### 8. Route by task, in the words a task arrives in

Fill the Start here table last, once you know the graph.

Key each row on the language a request uses, not on the language the code uses.
Tasks arrive as "the login is slow", "add a field to the export", "the retry
loop misfires". They do not arrive as `src/auth/session.rs`. An agent that has to
guess which module owns "the export" reads twenty files to find out, and that is
the cost this table removes.

Pull those words from three places, in order: test names, CLI help text and
route definitions, and the issue titles in `git log`. All three are written in
task language already, because someone wrote them for a reader who had a problem
rather than a file path.

Give every row a scoped test command, not the full suite. **The row is only
useful if it ends with something the agent can run in under a minute.**

### 9. Wire it up, or the map goes unread

A map nothing points at is a map nothing reads. Finish the job: add a pointer to
the repo's `CLAUDE.md`, or `AGENTS.md` if that is what the repo already uses.

Do not build a skill for this. A skill loads when its description matches a
request, so it is pull-based, and this need is push-based: the map has to be in
context for every task in the repo, with no trigger. `CLAUDE.md` is read at the
top of every session for exactly that reason. A skill broad enough to fire on all
coding work would crowd out the skills that should fire.

Write the pointer in the imperative, name what the map answers, and give the
staleness escape hatch:

```markdown
## Repo map

Read `REPO_MAP.md` before you change code. Its Start here table routes a task to
the files and the scoped test command that cover it. Its Blast radius table says
what a change reaches and which dependents no test guards.

Every claim there carries the command that proves it. If a claim looks wrong,
it may be: run `python3 <path>/verify_map.py REPO_MAP.md` and trust the output
over the prose.
```

That last line matters more than it looks. Without it, an agent that finds the
map wrong has no move except to distrust the whole file. With it, drift becomes
a thing to check rather than a reason to stop reading.

Keep the pointer to a few lines. Do not copy the map into `CLAUDE.md`. The map
grows, `CLAUDE.md` is paid for on every single session, and the two costs should
not be joined.

## Map format

Use this structure. Keep it terse, an agent reads it, not a newcomer.

```markdown
# Repo map

Derived from `<sha>` on `<date>`.

## Verification
- Test command: `<cmd>`
- Result when derived: `<n passed, n failed, n skipped>`
- Coverage source: `<cmd, or "none">`
- Edge tier used: `T<n> via <tool>`

## Start here
| if the task touches | open | run this first | then check |
| --- | --- | --- | --- |
| `<the words a task would use>` | `<path>` | `<the test command, scoped>` | `<the dependents worth a look>` |

## Entry points
| entry | run it with | proven by |
| --- | --- | --- |

## Modules
### `<path>`
- Promises: `<one line, in the repo's own words>`
- Proven by: `<test path>::<test name>`
- Change it, then run: `<scoped test command>`
- Dependents: `<paths>` (T<n>)

## Blast radius
| change here | reaches | caught by | uncaught |
| --- | --- | --- | --- |

## Boundaries
| boundary | guarded by | what crossing it means |
| --- | --- | --- |

## Conventions, unguarded
| convention | where it holds | nothing enforces it |
| --- | --- | --- |

## Unverified
| claim | would be proven by |
| --- | --- |

<!-- evidence:start -->
```json
[
  {"claim": "<what this proves>", "command": "<cmd>", "expect": {"exit": 0}}
]
```
<!-- evidence:end -->
```

The evidence block is what makes the map testable. Put every command you ran into
it. `scripts/verify_map.py REPO_MAP.md` re-runs them all and reports what drifted.
Run it before you hand the map over.

`expect` takes `{"exit": 0}`, `{"stdout_contains": "..."}`, or both.

## When there are no tests

Say so, in one sentence, with what you tried. Then produce the map anyway.

Move every structural claim into Unverified with the command that would prove it.
The reverse graph still works, so blast radius is still real. What you lose is
step 4: with no tests, every dependent is uncaught, and that finding is worth
more than the map.

Do not invent a test command. Do not present a directory listing as architecture.
An honest thin map beats a confident thick one, because the reader can see where
the floor ends.

## Updating a stale map

Never rewrite from scratch. The existing map holds hand-written knowledge that no
derivation recovers.

1. Run `scripts/verify_map.py` against it.
2. Keep every claim that still verifies, in its original wording.
3. Re-derive only what drifted.
4. Report the drift to the user. Drift is a signal about the codebase, not noise.
5. Update the recorded SHA.

## What not to do

- Do not read the whole tree. The suite and the build files carry the signal.
- Do not describe a module by its name or its folder. That is a guess in a
  confident voice.
- Do not write a completeness claim on a T4 edge set. Say "found by search".
- Do not include dependency inventories, install steps, or anything the README
  already holds. Link to it.
- Do not let the map exceed what an agent will read at session start. If it grows
  past a few hundred lines, split the per-module detail into `references/` and
  keep the graph and the risks in the map.

## References

- `references/edge-tools.md` — the exact edge command per ecosystem, by tier.
- `references/blast-radius.md` — worked traversal, boundary choice, coverage
  intersection, and how to report an uncaught set.
