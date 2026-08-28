---
name: metaline
description: Create and maintain Metaline (metaline.el) line-anchored .metalines sidecar notes for source files. Use when the user invokes $metaline, asks to put explanations, review comments, rationale, or LLM context into Metaline, or asks to read, create, update, repair, re-anchor, or validate .metalines files. Do not trigger for generic code review or ordinary inline comments without a Metaline or .metalines reference.
---

# Metaline

Use Metaline as a source-adjacent output channel. Read and write its plain-text
storage files; do not try to automate Emacs or edit the generated read-only
Metalines buffer.

Let a more specific skill govern the analysis when one applies. Use this skill
to govern where that analysis is stored, how it is anchored, and how it is
validated.

## Preserve the storage contract

Map `<root>/<relative-source>` to
`<root>/.metalines/<relative-source>.metalines`.

Choose `<root>` in this order:

1. The nearest ancestor of the source that already contains `.metalines/`.
2. The target repository or project root.
3. The source file's directory when no project root exists.

Write canonical entries:

```markdown
# Metaline notes

Add entries as `## Line 42` or `## Lines 16,20`. Text below an entry can span multiple lines.

## Line 17
State the useful summary first. Add detail on later lines when it earns its space.

## Lines 24-27,31
Use one shared note only when the same idea belongs to every listed line.
```

Treat anchors as 1-based logical source lines. Accept old header forms when
reading, but write `## Line N` or `## Lines SPEC`. Never create an empty entry or
let two entries claim the same source line; Metaline silently drops empty bodies
and lets the later overlapping entry win. Do not use a header-looking line such
as `## Line 8` as prose inside a note; Metaline will parse it as a new entry.

## Work from the final source

1. Resolve the target repository and source files to absolute paths.
2. Read the request, the relevant source, the current diff when it matters, and
   every existing sidecar you will touch.
3. Finish any separately requested source edits before assigning anchors.
   External edits do not receive Metaline's in-Emacs line-shift bookkeeping.
4. Re-read the final on-disk source with numbered lines. Do not reuse stale
   editor positions or old diff line numbers.
5. Patch only the required sidecar sections. Preserve human notes, formatting,
   and still-valid anchors. If the file changes after you read it, re-read it
   before patching.
6. Run the bundled checker against every affected source file. Resolve this
   skill's directory from its loaded path, then run:

   ```sh
   python3 <skill-dir>/scripts/check_metalines.py --root <root> <source>...
   ```

7. Report the sidecars changed, the anchors added or moved, validation results,
   and any note whose placement remains uncertain. Tell the user to use
   `C-c m r` if the running Metaline view does not reload the saved file.

Do not change a source file merely to create a convenient anchor. Do not replace
an entire sidecar when a focused patch preserves existing prose more safely.
If the user reports unsaved Metaline changes, ask them to save before you write;
Metaline defers external reload while its in-memory sidecar state is dirty.

## Choose notes and anchors

Keep notes sparse. Record information that is hard to recover from the syntax:
rationale, invariants, coupling, non-obvious behavior, review findings, and
consequences. Skip narration of obvious code.

Make the first sentence a useful collapsed summary. Put the consequence before
supporting detail. For a review finding, state what can fail and what change
would address it.

Anchor a note to the smallest stable line that owns the idea. Use a comma list
for one idea shared by distinct lines. Use a range only when the note should
expand on every line in that range. Prefer a defining statement, branch, call,
or return over a blank line or delimiter.

For findings about deleted code, anchor to the nearest surviving line that owns
the behavior and say what was deleted. If no surviving line is honest, keep the
finding in the user-facing response instead of manufacturing an anchor.

## Repair stale sidecars

Match each existing note to the final source by meaning, not by its old number.
Move a note only when its new owner is clear. Preserve its body exactly unless
the user also asked for an edit. Leave ambiguous notes in place and report them;
do not silently delete or guess.

When a source file moved, inspect both the old and new sidecar paths. Migrate the
sidecar only when the file identity is clear, and preserve history with a file
move rather than a copy when the available tools support it.

## Read-only requests

For a request to read or summarize Metalines, do not edit anything. Resolve the
sidecars, run the checker, then distinguish stored note text from your own
interpretation and call out stale or invalid anchors.
