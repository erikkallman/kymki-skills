# Scientific code guide

## Contents

- [Start with the claim](#start-with-the-claim)
- [Concrete numeric types](#prefer-concrete-numeric-types)
- [Interpretable comparisons](#make-comparisons-interpretable)
- [Independent expected results](#keep-expected-results-independent)
- [Reproducible randomness](#make-randomness-reproducible)
- [Rejection paths](#test-rejection-paths-when-rejection-is-the-behavior)
- [Document interpretation](#document-interpretation)
- [Review questions](#review-questions)

## Start with the claim

Every mathematical or scientific Work Slice has an Evidence Plan. It states:

1. the claim the change makes;
2. the assumptions and valid domain;
3. the kind of evidence that can support the claim; and
4. what that evidence does not establish.

Choose evidence that matches the claim:

- exact checks for exactly representable results;
- exhaustive checks for a genuinely finite domain;
- a hand-worked reference example;
- a mathematical invariant or property;
- comparison with an independent trusted result; or
- a statistical test with a stated sampling model and acceptance rule.

Do not describe sampled or floating-point evidence as universal proof.

## Prefer concrete numeric types

Use the concrete representation required by the Approved Task, normally `f64`
for real values and the project's approved concrete complex type for complex
values. That type is often `num_complex::Complex64`, but `num-complex` is not
part of the standard library and adding it still requires dependency approval.
Add a generic scalar trait only when a second real representation or an
existing public contract requires it.

Speculative numeric generality makes algorithms, errors, and compiler messages
harder to understand. Introduce it only with a demonstrated use.

## Make comparisons interpretable

Use exact floating-point equality only when exact representation is part of the
behavior. Otherwise:

- name the error measure;
- state and justify absolute or relative tolerances;
- define behavior near zero;
- define how `NaN` and infinity are handled; and
- include diagnostic values in a failure where practical.

Do not hide these decisions behind one unexplained shared epsilon.

## Keep expected results independent

Expected test results must not repeat the implementation's algorithm. Prefer:

- a hand-worked case;
- a trusted external calculation;
- a small brute-force model;
- an alternative formulation; or
- properties and relationships the result must obey.

An optimized implementation may be checked against a retained simple
reference implementation. The two should differ enough that the same mistake
is unlikely to appear in both.

See the [testing guide](testing.md) for runnable failing tests and stable Test
Boundaries.

## Make randomness reproducible

Pass randomness into scientific code as a seed, generator, or generated input.
Required tests use fixed seeds and report the seed on failure. They must not
depend on the clock or implicit thread-local randomness.

Keep unseeded exploration, fuzzing, and long statistical studies separate from
required checks. For a statistical test, document the population or generator,
sample count, statistic, acceptance rule, and expected false-rejection risk.

## Test rejection paths when rejection is the behavior

A validator, law checker, or similar operation must include one Negative
Example with a single clear defect. This shows that its rejection path notices
the problem it claims to detect. It does not prove the checker correct for all
inputs, and ordinary functions do not need an artificial invalid example.

This follows the emphasis on nominal and off-nominal cases in
[NASA software test procedures](https://swehb.nasa.gov/spaces/7150/pages/16449688/SWE-114%2B-%2BSoftware%2BTest%2BProcedures).
Research on [mutation testing and real fault detection](https://homes.cs.washington.edu/~mernst/pubs/mutation-effectiveness-fse2014-abstract.html)
also supports testing whether a suite detects meaningful defects rather than
only executing code.

## Document interpretation

A public scientific function or type documents every item that affects correct
use:

- mathematical meaning and limits of the claim;
- units and dimensions;
- array shapes, indexing, ordering, or basis conventions;
- valid input domain and typed errors;
- approximations, tolerances, and known stability limits;
- randomness and reproducibility;
- a small example when behavior is not immediately clear; and
- a source when implementing a published algorithm or equation.

Private helpers need the same detail only when surrounding code does not make
their assumptions clear.

## Review questions

- Is the claim precise, and does the evidence match it?
- Are conventions, units, domains, shapes, and bases explicit?
- Are expected values independent from the implementation?
- Are tolerances connected to an error measure and scale?
- Are zero, `NaN`, infinity, and invalid inputs handled deliberately?
- Can a failed random or statistical case be reproduced?
- Does documentation avoid claiming more than the evidence supports?
