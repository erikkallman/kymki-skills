# beacon implementation plan

A skill that constrains sentence-level form in technical documentation, built as
a mode machine over document structure.

ASD-STE100 is one source for the rule set rather than the specification being
implemented. Rules live in a data file, so a rule drawn from another source
enters the same way and carries the same fields.

## Architecture

One rule source, three projections, two independent mode assignments.

- `references/rules.json` is the single source: rule IDs, their class
  (`steerable` or `post-hoc`), thresholds per mode, repair instructions, and
  shared lexicons.
- `SKILL.md` renders the steerable projection as the mode table. It is generated
  from the rule source and checked against it, never hand-maintained.
- `scripts/lint.py` enforces the full projection.
- The repair pass consumes rule IDs and looks up their instructions.

The model declares a mode inline as a markdown comment before each span. The
linter derives mode independently from document structure and never reads the
declaration when scoring. Comparing the two makes the declaration falsifiable;
stripping the comments keeps them out of the delivered document.

## Stage 1: Rule source and structural segmentation

**Goal**: `rules.json` plus a linter that segments markdown into mode-tagged
spans and merges nested modes.
**Success criteria**: mode inferred from structure alone; nested spans carry a
mode stack; code fences and headings excluded from scoring.
**Tests**: ordered item to procedural; unordered to list item; marked blockquote
to warning; plain paragraph to descriptive; warning nested in a step yields a
two-mode stack at depth 2; fenced code excluded; mode comments captured without
being scored; nested thresholds take the minimum.
**Status**: Complete — 20 tests passing.

## Stage 2: Steerable rules

**Goal**: the rules the model can act on before writing a span.
**Success criteria**: `sentence-length`, `passive-voice`, `ing-form`,
`verb-form`, `warning-order` report rule-tagged violations with correct line and
column; heuristic rules carry the `approximate` flag.
**Tests**: per-rule positive and negative cases; sentence splitting across
abbreviations, decimals, and inline code; thresholds honoured per mode.
**Status**: Complete — 46 tests passing.

Known gap carried into stage 4: reported columns are relative to the span's
stripped content, so they sit left of the true column by the width of the list
or quote marker. Line numbers are correct. Closing it needs the per-line prefix
width recorded during segmentation.

## Stage 3: Post-hoc rules

**Goal**: the rules that can only be checked once text exists.
**Success criteria**: `paragraph-length`, `one-instruction`, `noun-cluster`,
`list-parallel`, `filler`, `nesting-depth` report correctly and appear nowhere in
the steerable projection.
**Tests**: per-rule positive and negative cases; sibling grouping for
`list-parallel`; depth cap for `nesting-depth`.
**Status**: Complete — 66 tests passing. Draft runbook scores 13.6 violations
per 100 words; the repaired version scores 0.0.

## Stage 4: Declaration channel and reporting

**Goal**: close the loop between declared and derived mode.
**Success criteria**: `strip` removes mode comments deterministically; declared
and derived modes are compared and mismatches reported as their own finding;
`check` emits violations per hundred words.
**Tests**: mismatch detected; strip is idempotent and leaves no residue; density
arithmetic; residual approximate findings reported as advisory.
**Status**: Complete — 81 tests passing. The column gap carried from stage 2 is
closed: segmentation records the width stripped from each line, so a violation
names its true source column.

## Stage 5: Project vocabulary register

**Goal**: the one project-scoped input, and the part of the approved-word rule
that can actually be enforced.
**Success criteria**: a project declares its own terms and the variants they
replace; `term-variant` reports a variant and names the approved term; declared
terms exempt their own `-ing` words; a register named on the command line must
exist, an absent default is silently empty but never silently ignored.
**Tests**: register validation rejects a self-referencing variant, a variant
claimed by two terms, and an entry with no term; variants match across a line
wrap; the shipped example parses.
**Status**: Complete — 103 tests passing.

## Stage 6: Skill body and repository wiring

**Goal**: publish the skill.
**Success criteria**: `SKILL.md` under 100 lines with a generated mode table;
`agents/openai.yaml`; family README, root README, and plugin manifest entries;
`validate_skills.py` runs the linter tests.
**Tests**: generated table matches the rule source; repository validator passes.
**Status**: Complete — 111 tests passing, validator reports 4 published skills.

**The mode table is rendered, and a test holds it to the source.** `SKILL.md`
embeds the output of `lint.py table` between markers, and the suite fails if the
two drift. The rule source gained a `steer` field for this: `instruction` is the
repair phrasing a finding carries, `steer` is the pre-write phrasing the body
shows. Two projections, two fields, one source.

**Linting the skill's own body found three gaps nothing else had.** YAML
frontmatter was scored as content, so a description read as a run-on sentence.
Markdown table rows were scored as text, so a four-row table read as one
83-word sentence and produced noun-run findings from the cell delimiters. And
the `-thing` family tripped `ing-form`, which keys on the suffix alone. All
three are fixed; the body went from 32 findings to 12, and from 0.4 exact
violations per 100 words to 0.0.

Excluding tables is the minimal honest fix rather than the complete one. A table
cell is content and could earn a mode of its own. Reading a whole grid as one
sentence was the worse error, so exclusion stands until there is reason to
build more.

**Open: `ing-form` may be too broad for `descriptive`.** The twelve findings
left in the skill body are real gerunds in explanatory sentences — "routing",
"drafting", "nesting". The rule is behaving correctly and the writing is
ordinary. Whether a gerund should cost anything in descriptive text, as against
procedural text, is a question for the experiment rather than for taste. The
body was deliberately not reworded to dodge a rule that may not survive.

## Follow-on

The five-cell experiment (declaration present or absent, crossed with all rules
or mode rules only, plus a one-line baseline) needs only the linter's density
output. It sets the gate threshold and confirms whether the machine earns its
place. Provisional gate and depth values ship as data so the experiment can move
them without touching code.

## Decisions and rationale

**The linter never reads the declaration when scoring.** The obvious design has
the model declare a mode and the linter honour it. That makes a wrong label
silently mislint a whole section, and it makes the control arms of the experiment
unscoreable, since they carry no declarations. Deriving mode from structure
independently turns the declaration into something checkable.

**Post-hoc rules are absent from the skill body.** Rules that cannot be applied
before a sentence exists cannot steer anything. Listing them in the mode table
spends context to no effect. They live only in the linter and reach the model as
repair feedback.

**Modes are read off structure, never off meaning.** Headings, step numbers, list
markers, and admonition markers are visible to the model as it writes. Intent is
not. A state that cannot be determined before the span is written is not a state.

**Nested modes combine as union of rules, minimum of numeric thresholds.** This
removes any question of precedence between an outer and an inner mode and makes
leaving a nested span trivially correct.

**The declaration is a markdown comment, stripped before delivery.** Considered
and rejected: a separate planning pass emitting a mode outline up front. Its
recency advantage decays across a long document, and it costs a second pass,
which cuts against the token argument motivating the design. An inline comment
sits a few dozen tokens behind each span, and the same artifact serves as the
declaration, the agreement check, and the strip target. The strip step must
actually run, since markdown comments are visible in source.

**`SKILL.md` lands last.** The repository validator indexes any directory
containing a `SKILL.md` and then requires README links, a manifest entry, and
client metadata. Creating it in the final stage keeps the validator passing
throughout instead of failing on a half-built skill.

**A rule with no checker is inert but never silent.** Stages 2 and 3 fill the
checker registry. Until then `check` reports which referenced rules have no
implementation, so a missing checker cannot be mistaken for a clean document.

**Two rules need more than one span, so they run document-wide.**
`list-parallel` compares sibling list items and `nesting-depth` measures the
stack, neither of which a per-span checker can see. `nesting-depth` belongs to
no mode at all, so the rule source declares it under `document_rules` rather
than forcing a document property into a mode table.

**A finite verb closes a noun run.** The first realistic document produced a
false positive on "signing key authenticates requests", counting a verb as the
fourth noun. Without a tagger the only available signal is a bare `-s` ending,
so such a token is counted and then closes the run. A plural head noun is still
caught, since it ends the cluster it belongs to. The cost is silence on a
cluster whose interior contains a plural. False positives were judged the worse
failure: a rule that fires on clean text teaches the writer to ignore it.

**`one-instruction` fires only on directly coordinated commands.** A determiner
after the coordinator signals a second clause rather than a second imperative,
and the passive shape that usually produces is already covered by
`passive-voice`. The walkthrough that motivated this rule predicted a finding on
a sentence the implementation leaves to `passive-voice` instead. Widening the
rule to catch it would fire on every "and" in the corpus.

**`mode-mismatch` is a machine-integrity check wearing a rule's clothes.** It
reports nothing about the writing, only that the declaration and the structure
disagree, or that a declared mode is not one the rule source defines. It is
reported through the same channel as every other finding so the repair loop
needs no second path, and it is document-scoped because it applies to any span
carrying a declaration, whatever mode that span is in.

**A bullet list holds two kinds of writing, so `list-item` gates on form.**
`warning` was missing `ing-form` outright, which made an identical warning score
differently standalone and nested. That was an oversight and is now fixed.
`list-item` was the real question: a bullet is either a command or a noun
phrase, and structure cannot tell them apart, so one mode covers both. Adding
the imperative rules unconditionally would flag "Existing key backup"; removing
the ones already there would let a two-command bullet through.

The resolution follows the precedent already set by `one-instruction`, which
checks the item's opening word and stays silent otherwise. That behaviour is now
explicit in the rule source as `imperative_only`, carried by `ing-form`,
`verb-form`, `passive-voice`, and `one-instruction` in `list-item` alone. A
command bullet is checked exactly like a step; a noun-phrase bullet is left to
`list-parallel` and the universal rules. The qualifier lives in the data so that
reading the mode table tells the whole story.

Gates therefore need union semantics of their own: a gate narrows a rule, so it
survives a mode stack only when every contributing mode asks for it. A warning
nested in a bullet is fully checked, which is what the standalone case does too.

**An opener that is both noun and verb needs its neighbour.** Gating on the
first word alone read "Access is granted" as a command, since "access" is a
verb. A finite verb immediately after the opener means the opener is a subject.
That single lookahead is now shared by every rule that asks whether a span reads
as an instruction, which also removed three separate copies of the weaker test.

**The universal exempt list absorbs general cases; the register handles the
rest.** `ing_exempt` in the rule source holds -ing words that read as technical
names rather than verbs, and it will never be complete: the first realistic
document flagged `existing` and `signing`, only one of which was anticipated. A
project's register now supplies the remainder, since every word of a declared
term is exempt by construction.

**The register ships no `senses` field.** The architecture called for terms and
their sanctioned senses, but checking that a term is used as the part of speech
it was approved for needs a tagger, which this skill does not carry. Shipping a
field the linter ignores would misrepresent what is enforced. What is checkable
without a tagger is one term per concept, so an entry declares the approved term
and the variants it replaces, and that is all it declares.

**The register is named explicitly, and its absence is announced.** Discovery by
walking parent directories was rejected as too implicit. A register named on the
command line must exist and errors if it does not; the default path is used only
when it happens to be there. Either way the run reports which register is in
force, because the dangerous failure is a term check that quietly never ran.
That note and the missing-checker note both go to stderr, so `--json` output
stays parseable for the experiment harness.

**No shipped dictionary, no POS tagger.** ASD owns the specification and the
dictionary, so every rule intent here is paraphrased in local wording and no
approved-word list is reproduced. The approved-word rule is therefore
unenforceable in general; the project vocabulary register compensates by making
it checkable for terms a project declares itself. Heuristic rules that would
otherwise want a tagger are tagged `approximate` and reported separately rather
than adding a dependency.

## Environment notes

The interpreter on this machine is Python 3.9. `lint.py` uses
`from __future__ import annotations` so the modern generic syntax stays valid
there. The test harness loads `lint.py` by path and must register it in
`sys.modules` before `exec_module`, since `dataclasses` resolves field types
through the module registry and fails on a module that is absent from it.
