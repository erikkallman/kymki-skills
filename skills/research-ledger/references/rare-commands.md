# Rare commands

The examples write `ledger` as the guide does.

## Link a claim to a second question

A claim gets one question when you save it. The same fact often supports one question
and refutes another. Do not write it twice:

```bash
ledger bears --claim c_1a2b3c --hypothesis h_4d5e6f --direction neutral
```

## Reword a claim

The claim, its ID and its proofs stay. The earlier wording stays readable. Use this
only for clearer words. If the meaning changes, save a new claim and `supersede`:

```bash
ledger rephrase --claim c_1a2b3c --body "the highest of the May readings is 9" \
  --reason "it did not say which readings"
```

## Declare that two claims cannot both hold

`show` on a question suggests such pairs under `contradictions.candidates`. A pair is a
fact only when somebody declares it:

```bash
ledger contradict --claim c_1a2b3c --with c_9f8e7d --reason "one file, two maxima"
```

To withdraw one of them for this, use
`retract c_1a2b3c --because contradicting_claim --other c_9f8e7d --reason "..."`.

## Remove the bytes of a stored file

For a secret or personal data that somebody stored by mistake. The record stays, and
says that the bytes are gone. This cannot be undone:

```bash
ledger purge sha256:DIGEST --reason "it held a password"
```
