# Repository instructions

This repository contains LLM skills built to be composable and small. Sometimes
they use additional libraries and modules to achieve their goals.

## Structure

- Put each skill in `skills/<skill-name>/`. Move it to
  `skills/<group>/<skill-name>/` once it belongs to a group of related skills,
  and give that group a `README.md` index.
- Name skills with lowercase letters, digits, and hyphens. Keep the directory name
  identical to the `name` in `SKILL.md`.
- Include only a required `SKILL.md`, recommended `agents/openai.yaml`, and
  resources the skill actually uses. A skill owns everything it needs, including
  its `scripts/`, `references/`, `tests/`, and `docs/`.
- Do not put a `README.md` inside an individual skill.
- Give every `write2` skill a `references/vocabulary.json` registry.

## Authoring

- Make the frontmatter description state both the capability and concrete trigger
  contexts.
- Keep `SKILL.md` concise and imperative. Assume the model already knows general
  facts and include only reusable, non-obvious guidance.
- Put detailed optional guidance in a one-level-deep `references/` directory.
- Add scripts only for repeated or deterministic work, and execute every added
  script during validation.
- Define how a broad skill composes with more specific skills when their scopes
  can overlap.
- Keep blocked literals out of `SKILL.md`, `agents/openai.yaml`, and loaded
  reference instructions. Store their exact spelling only in
  `references/vocabulary.json`.
- Use `alter-write2` for vocabulary changes so registries and instructions stay
  aligned.

## Publishing

For every published skill:

1. Add a linked one-line entry to the family `README.md`.
2. Add a linked entry to the root `README.md`.
3. Add the skill directory to `.claude-plugin/plugin.json`.
4. Keep `agents/openai.yaml` aligned with the skill name and purpose.
5. Run `python3 scripts/validate_skills.py`.
6. Forward-test meaningful behavior changes with realistic prompts.
