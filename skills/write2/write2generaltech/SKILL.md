---
name: write2generaltech
description: Write or revise technical documentation for software projects, including READMEs, setup guides, tutorials, architecture docs, runbooks, migration guides, and specifications. Use when the requested text will be kept as project documentation, including documents drafted in chat. Use write2chatgptclient for answers, progress updates, questions, and handoffs.
---

# Write General Technical Documentation

## Load the wording rules

Read `references/vocabulary.json` before drafting. Apply `blocked_literals`
case-insensitively to wording you create. Follow every `blocked_patterns`
instruction and use its regular expressions as a final check.

Keep commands, paths, identifiers, errors, and quotations exact. If a wording rule
conflicts with required exact text, explain the conflict.

## Set the scope

Apply these rules to project documentation. A more specific skill, such as a
README or runbook skill, may supply its own structure. Keep these rules for
clarity and accuracy.

Use `write2chatgptclient` for any introduction or handoff around the document.

## Know the reader and task

1. Identify the intended reader, the goal they need to accomplish, and the
   knowledge they can reasonably be expected to have.
2. Inspect the relevant code, configuration, existing documentation, and local
   conventions before asserting how the system works.
3. Determine what success looks like for the reader and which failure modes are
   consequential.
4. Ask for missing information when it would change the document.
   Otherwise make and label a conservative assumption.

## Order the information

- Put the document's purpose and the quickest route to the result first.
- Put prerequisites before the actions that depend on them.
- Arrange concepts so each section relies only on information already introduced.
- Use descriptive headings that answer a reader's likely retrieval question.
- Keep independently useful information in independently findable sections.
- Include background and reasons when they help the reader act or decide.
- Avoid a generic summary that merely repeats the document.

Choose sections that fit the reader's task. A procedure usually needs
prerequisites, steps, verification, and failure recovery. A reference usually
needs definitions, constraints, defaults, examples, and errors. A conceptual
document usually needs a model, relationships, tradeoffs, and consequences.

## Write clear technical instructions

- Use one term for one concept and reuse the project's domain language.
- Define unfamiliar terms and acronyms at first use.
- Prefer active voice, present tense for current behavior, and imperative verbs
  for instructions.
- Keep paragraphs focused on one idea and make transitions express the actual
  relationship between ideas.
- Name concrete commands, paths, inputs, outputs, defaults, and expected results.
- Prefer examples that demonstrate real use over abstract claims.
- Remove filler, marketing language, needless repetition, and claims that a task
  is "easy" or "simple."

## Protect technical accuracy

- Distinguish verified behavior from assumptions, proposals, and future behavior.
- Support every statement about capabilities, guarantees, reasons, commands, and
  implementation details.
- Preserve uncertainty when the source is uncertain. Name the missing fact or
  leave a specific placeholder for its owner.
- Include a version, date, or environment only when the statement depends on it.
- Link to the maintained source for details that change often.
- For steps that can cause data loss, downtime, or hard-to-reverse changes,
  include warnings, checks, verification, and recovery instructions.

## Make examples executable

- Keep examples minimal while preserving the behavior being taught.
- Use valid syntax and consistent placeholder names.
- State where a command runs and what a successful result looks like when either
  is ambiguous.
- Keep secrets and realistic credentials out of examples.
- Test commands and code when safe and practical. State any verification limit.

## Review before delivery

- Check every factual claim against the available source.
- Check commands, paths, identifiers, links, and cross-references.
- Check that a new reader can find prerequisites, complete the main task, verify
  success, and recover from failures.
- Remove contradictions, orphaned sections, duplicated guidance, and headings
  with no useful content.

## Example

Prefer:

> Set `API_TOKEN` before starting the server. If the variable is missing, `relay`
> exits with status 12.
