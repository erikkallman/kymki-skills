---
name: alter-write2
description: Manage wording rules for the write2 skill family. Use when the user asks to remove, block, avoid, restore, allow, list, or check a word, phrase, or recurring sentence pattern in one or more write2 skills. Update the vocabulary registry and the target skill text so the rule governs future output and the skill's own instructions.
---

# Alter write2 Vocabulary

## Load this skill's wording rules

Read `references/vocabulary.json` before writing. Apply its literal and pattern
rules to wording you create.

## Translate the request

- Treat "remove X from the vocabulary," "block X," and "stop using X" as a
  `block-literal` operation.
- Treat "allow X," "restore X," and "use X again" as an `allow-literal`
  operation. Leave previously deleted wording deleted.
- Treat a recurring sentence shape or style habit as a named pattern with one
  plain instruction and one or more regular expressions.
- Treat "list" and "check" as read-only operations.

Apply literal rules case-insensitively. Match full words or phrases at
alphanumeric edges. Keep fixed commands, paths, identifiers, errors, and
quotations exact.

Use exact skill directory names. For an unknown name, report the closest match.
Wait for confirmation when more than one target is plausible.

## Alter the vocabulary

1. Inspect each target's `SKILL.md`, `agents/openai.yaml`, and
   `references/vocabulary.json`.
2. Run the vocabulary tool for every requested target in one command. Pass
   `--skill` more than once for a multi-skill change.
3. Rewrite every reported hit in the target instructions and metadata. Rewrite
   the full sentence when needed. Avoid mechanical synonym swaps.
4. Search the root and family README files for the same wording and clean any
   entry that describes the target.
5. Run `check` until every target passes.
6. Run the repository validator and the skill-creator validator for each changed
   skill.
7. Forward-test each changed output skill with a prompt likely to elicit the
   blocked wording or pattern.

Reject a literal that conflicts with the target's required skill name. Explain
any conflict involving other fixed text before editing it.

## Use the tool

Run `scripts/vocabulary.py` from this skill directory. Pass `--repo-root` when
the skills repository cannot be inferred from the script location.

Block one word or phrase in several skills:

```sh
python3 scripts/vocabulary.py block-literal \
  --skill write2chatgptclient \
  --skill write2generaltech \
  --literal "word or phrase"
```

Allow it again in one skill:

```sh
python3 scripts/vocabulary.py allow-literal \
  --skill write2chatgptclient \
  --literal "word or phrase"
```

Add a sentence-pattern rule:

```sh
python3 scripts/vocabulary.py block-pattern \
  --skill write2chatgptclient \
  --id "pattern-name" \
  --instruction "State the preferred form directly." \
  --regex "regular expression"
```

Remove a sentence-pattern rule:

```sh
python3 scripts/vocabulary.py allow-pattern \
  --skill write2chatgptclient \
  --id "pattern-name"
```

List or check rules:

```sh
python3 scripts/vocabulary.py list --skill write2chatgptclient
python3 scripts/vocabulary.py check --all
python3 scripts/vocabulary.py check --skill write2chatgptclient --file draft.md
```

Use `--stdin` with `check` to scan piped text. The tool validates every target
before a write, keeps mutations idempotent, and writes rule files atomically.
