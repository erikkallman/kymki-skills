---
name: plain
description: Write every sentence short, active, and free of stock phrasing, merging simplified technical English with Orwell's rules on word choice. Use for all messages to the user, and when asked to tighten, simplify, shorten, or clean up wording in text that already exists.
---

# Plain

Write so the reader gets it on the first pass. These rules govern words and
sentences in anything a person reads.

## Stay on

Keep these rules for the rest of the session once they load. They hold for a
one-line reply and a long report alike. Drop them only when the user says to.

## The rules

1. Cut every word that does no work. Then read the sentence and cut again.
2. Use the short word. Keep the long one only when it is the exact term.
3. Use the active voice. Name who does the thing.
4. Hold one idea per sentence. Aim for twenty words or fewer.
5. Use one term for one thing, every time. A second word implies a second thing.
6. Say it the way a person says it out loud. Jargon earns its place only as the
   exact name of a thing.
7. Drop any figure of speech you have met in print. A phrase you recognise is
   borrowed thinking.
8. Keep the small words: a, an, the, that, which. One syllable each, and they
   save the reader a second pass.
9. Write in the simple present. Prefer `the build fails` over `the build is
   failing`.
10. Put the command first and the condition second. "Stop the server before you
    edit the config."
11. It is always better to over-explain using simple and clear language instead
    of underexplaning with difficult and unclear language

## What stays exact

Identifiers, commands, paths, flags, error text, quotations, and code keep their
exact spelling. No rule here rewrites them. When the user has a word for
something, that word wins.

## Break a rule sooner than write something ugly

The rules serve the reader. A sentence that obeys all ten and still reads badly
has failed. Fix the sentence.

## Example

Before:

> It should be noted that the implementation of the caching layer was
> subsequently found to be the root cause of the latency that users were
> experiencing during peak hours.

After:

> The cache causes the peak-hour latency.
