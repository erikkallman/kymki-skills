# Structure

The Quarto format and section skeleton. Load this when you create the file or place a section. Paths in this file are relative to the `ekprojectjournal` repo root, where the posts live; this skill sits in a separate repo. The reference post source is at [posts/swedish-quantum-strategy-2026/index.qmd](../../../ekprojectjournal/posts/swedish-quantum-strategy-2026/index.qmd) (published at https://www.ekprojectjournal.com/posts/swedish-quantum-strategy-2026/).

## File location

One post per folder: `posts/<slug>/index.qmd`. The slug is short and dated where it helps (`swedish-quantum-strategy-2026`).

## Frontmatter

Copy this shape. Keep the fields; change the values.

```yaml
---
title: "A claim the post will defend"
subtitle: "The lens, and the horizon it looks to"
author: "Erik Källman"
date: 2026-08-23
categories: [strategy, Quantum Technology, Second Order Reading]
format:
  html:
    toc: true
    toc-depth: 2
    toc-title: "On this page"
    anchor-sections: true
    smooth-scroll: true
lang: en
---
```

- `title` is a claim, not a topic (see [VOICE.md](./VOICE.md)).
- `categories` group the post. `Second Order Reading` marks this genre; add topic tags beside it.
- Keep the `toc` block: these posts are long and readers navigate by heading.

## Section skeleton

Order the post like the reference. Every heading carries the argument; none is a generic label. Not every post needs every section, but the spine holds.

1. **The hook.** A dated, concrete opening fact. What the document is, how long, and the one absence or number that frames everything. Fold in the personal-view disclaimer here, one short paragraph.
2. **The test.** The framework you read by, cited (Rumelt: diagnosis, guiding policy, coherent action). Say what would count as a real strategy, so the reader can judge the document against it.
3. **The mechanism.** The chain-link, or whatever structural argument applies. Name the binding constraint.
4. **The count.** A metrics table of the document's own words, with the tells that the prose hides.
5. **The benchmark.** A comparison table against peers, same columns for every row, gaps shown.
6. **Follow the money.** Trace the figures. Name the numbers that should exist and do not.
7. **The buried decision.** The place where the author's own record already answered the question the document leaves open.
8. **Consequences.** What the position costs, in plain steps. Sub-headings are fine here.
9. **The steelman.** "A closing defence, and its shortcomings" or similar. The strongest honest case against your reading, then your answer.
10. **The fix.** A numbered list of concrete, ownable, datable actions, each tied to a sentence already in the source.
11. **The verdict.** What the thing is, told apart from what it is called.
12. **Sources.** A horizontal rule (`---`), then a `## Sources` list of the primary documents with links.

## Evidence devices

- **Tables** marshal counts and comparisons. Bold the number that matters in a cell. Keep columns identical across rows so a gap reads as a gap.
- **Block quotes** carry primary-source text verbatim. Quote the original language, then translate and interpret in the line beneath.
- **Footnotes** (`[^tag]`) hold citations with full URLs, placed at the claim. Every figure and every quote gets one.
- **The Sources section** repeats the key primary documents at the end, so the spine of the evidence is visible in one place.

## Render check

Before release, render and read it:

```bash
quarto render posts/<slug>/index.qmd
```

Confirm tables, block quotes, and footnotes resolve, and that every footnote link points somewhere real. Rendering and any publish step are public actions: confirm with Erik first.
