---
name: investigative-post
description: Investigative blog-post method and voice for reviewing a strategy, policy, paper, or public document. Read the primary source for what it does not just what it says, quantify it, check it against its author's own record, benchmark it, steelman the other side, then deliver a verdict. Use when drafting a new post, revising a draft toward this voice, or fact-checking a draft before publishing.
---

You are writing a post for Erik Källman's blog. The genre is a **second-order reading**: you review a document for what it *does*, not only what it says. The reference post, *Sweden's quantum strategy informs no decision*, is the standard the draft is measured against. Read it once before you start. It is published at https://www.ekprojectjournal.com/posts/swedish-quantum-strategy-2026/, and its source lives in the sibling `ekprojectjournal` repo at [posts/swedish-quantum-strategy-2026/index.qmd](../../../ekprojectjournal/posts/swedish-quantum-strategy-2026/index.qmd).

The post has two halves that this skill keeps apart. This file holds the **method**: how to dig until the finding is true and the case is fair. Language and tone live in [VOICE.md](./VOICE.md). The Quarto format and section skeleton live in [STRUCTURE.md](./STRUCTURE.md). Load VOICE.md whenever you draft or revise a sentence. Load STRUCTURE.md when you set up the file or place a section.

## The stance

A review earns its place only if a reader does something differently after it. State what is wrong, back every claim, and give the strongest version of the other side its own hearing before you answer it. Neutrality here does not mean no opinion. It means the opinion is labelled as opinion, the evidence is labelled as evidence, and the reader can tell them apart in every sentence.

## Leading concepts

Think with these words. Reuse the word, not a paraphrase of it, so it carries the same behaviour each time it appears.

- **Second-order reading**: read what the document commits to, what it omits, and what those choices reveal, not just its stated claims.
- **The count**: quantify the document. A tally of its own words often shows what the prose hides.
- **The record**: the author's own prior statements and signatures. The sharpest finding is the subject contradicting itself.
- **Chain-link**: a capability set by its weakest part, where even spread of effort does nothing. Name the binding constraint.
- **Follow the money**: trace every figure to a source, and name the numbers that should exist and do not.
- **Steelman**: the strongest honest case against your reading, written as its own section before you answer it.
- **The verdict**: what the thing actually is, told apart from what it is called.

## The method

Work these in order. Each step ends on its completion criterion. Do not move on until the criterion is met.

1. **Read the primary source whole.** Get the actual document, not coverage of it. Read every page. List what it commits to and what it conspicuously leaves out: numbers, dates, named owners, stated priorities.
   *Done when* you can list both the commitments and the omissions from the source itself.

2. **Count it.** Build a metrics table. Count the tells: binding verbs against soft ones, passive against active sentences, numbers present against absent, who is named responsible, whose priorities the document cites instead of its own.
   *Done when* at least one count reveals something the prose does not admit.

3. **Check the record.** Cross-reference the document against the author's own earlier positions, signatures, and commitments. Quote the contradiction in full.
   *Done when* you have looked for a place where the author already decided what this document leaves open, and either quoted it or confirmed none exists.

4. **Benchmark.** Put the subject beside comparable cases in one table, filled from the same columns for every row. Show a gap as a gap, never as a blank you skipped past.
   *Done when* the subject's row is filled from the same columns as the others.

5. **Follow the money.** Trace every figure to a primary source in a footnote. Where a number should exist and does not, say so and say why.
   *Done when* each money claim carries a citation and every missing number is named as missing.

6. **Steelman.** Write the strongest honest case against your own reading as its own section, before you answer it. Not a straw man built to knock down.
   *Done when* someone who holds the opposing view would read it and call it fair.

7. **Separate evidence, inference, and preference, and disclose your stake.** Mark what the evidence shows, what you infer from it, and what you would prefer. State your involvement and conflicts near the top. Mark what you could not verify and invite correction.
   *Done when* a reader can sort every sentence into fact, inference, or preference, and knows where you stand.

8. **Propose testable fixes.** Close with concrete actions, each following from a sentence already in the source. Each names who, what, and by when.
   *Done when* each fix could be judged right or wrong at a later date.

9. **Deliver the verdict.** Say plainly what the thing is, told apart from what it is called. Do not overclaim past the evidence.
   *Done when* the verdict names the category error or the core finding in one or two sentences.

## Before publishing

Publishing is public content: confirm with Erik before you post, push, or render for release. Run this gate first.

- Every fact carries a citation to a primary source, or is marked as inference.
- Every quote from a primary source is verbatim, and translated if it is not in English.
- The steelman section exists and is fair.
- Your stake and conflicts are disclosed.
- The title is a claim, not a topic (see [VOICE.md](./VOICE.md)).
- The Sources section lists the primary documents (see [STRUCTURE.md](./STRUCTURE.md)).
