# Edge tools by tier

Read this when you reach step 4 of the skill. Find the highest tier the repo
supports, run that command, record the tier in the map.

Every command here returns a forward graph unless marked otherwise. Invert it
yourself, except where a reverse query exists — those are marked **reverse**.

## T1 — build-system query

The build already computes this graph, and the build is right or nothing
compiles. Prefer these over everything else.

| build system | command |
| --- | --- |
| Bazel | `bazel query 'rdeps(//..., //path/to:target)'` **reverse** |
| Buck2 | `buck2 uquery 'rdeps(//..., //path:target)'` **reverse** |
| Nx | `nx show projects --affected --base=HEAD~1` **reverse** |
| Turborepo | `turbo run build --filter=...<pkg>` **reverse** |
| Pants | `pants dependents path/to/file.py` **reverse** |
| Gradle | `gradle :module:dependencies` |
| Cargo | `cargo tree -i <crate>` **reverse**, `cargo tree` forward |
| Go | `go list -deps ./...`, and `go mod graph` for modules |

If a T1 reverse query exists, use it and skip the rest of this file. It is the
only tier that gives a complete dependent set without a caveat.

## T2 — module graph tools

Complete for static imports. Blind to dynamic loading: reflection, plugin
registries, `importlib`, dependency injection containers, string-keyed factories.
Note that blindness in the map.

| ecosystem | command |
| --- | --- |
| JS/TS | `npx madge --json src/` |
| JS/TS | `npx depcruise --output-type json src/` |
| JS/TS unused | `npx knip` — finds what nothing depends on |
| Python | `pydeps <pkg> --show-deps --no-output` |
| Python layers | `lint-imports` (import-linter), checks declared boundaries |
| Java | `jdeps -verbose:class -R <jar-or-classes>` |
| Rust | `cargo modules structure --package <pkg>` |
| Ruby | `bundle exec rubocop --only Layout` is not this; use `packwerk` if present |

`knip` and `import-linter` deserve special mention. `knip` names code nothing
imports, which belongs in the map as dead-or-dynamic. `import-linter` reads a
contract file the team already wrote, which is a boundary with an owner.

## T3 — language server references

Exact per symbol. Slower to set up, and it answers a narrower question: this
symbol, not this file. Use it when a file-level edge is too coarse, which is
usual in a large module.

- Serena MCP: `find_referencing_symbols` gives every real call site from the
  language server index.
- Any LSP client: textDocument/references.
- `ctags` is not this. Tags find definitions, not references. Useful, weaker.

## T4 — structural search

Fast, always available, never complete. Use it to fill gaps the higher tier
cannot see, and label the result as found by search.

```sh
ast-grep --pattern 'import $A from "$MODULE"' --lang ts
rg -n "from\s+myapp\.config\s+import" --type py
```

`ast-grep` beats `rg` here because it matches syntax, not text, so it does not
trip on comments and strings. Reach for `rg` when no grammar exists.

## T5 — git co-change

Weak evidence, unique reach. It finds coupling that exists in the team's habits
rather than in the syntax.

Files that changed together in the last 200 commits:

```sh
git log --format=$'\x1e' --name-only -n 200 \
  | awk 'BEGIN{RS="\x1e"} {delete f; n=0; for(i=2;i<=NF;i++) f[++n]=$i; \
      for(i=1;i<=n;i++) for(j=i+1;j<=n;j++) print (f[i]<f[j] ? f[i]" "f[j] : f[j]" "f[i])}' \
  | sort | uniq -c | sort -rn | head -30
```

Read the output as a question, never an answer. A high-count pair with no static
edge is worth one minute of looking. It is often a config key and its reader, or
a serialized shape and the three places that assume it.

`code-maat` does this properly if the repo is large enough to justify it.

## Cross-language

When the repo spans languages and no build system unifies them, no single tool
gives one graph. Options, in order:

1. SCIP or LSIF indexes, if the repo already publishes them for code search.
2. CodeQL, if a database already exists in CI. Write the reverse-reachability
   query directly.
3. Otherwise: build one graph per language at its best tier, then join them by
   hand at the process edges — HTTP routes, queue topics, schema files, generated
   clients. Record those joins as boundaries, because that is what they are.

Do not pretend the joined graph is one graph. Say where the seam is.
