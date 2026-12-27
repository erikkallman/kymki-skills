# What each command returns

One key holds one kind of thing in every command. A key that names a thing holds its ID,
always a string. A row sits under a key that names the row. A bare word for where
something stands is a `state`. `tests/test_shapes.py` holds this rule.

A refusal is the one other shape: `error` and `refused`, with a non-zero exit.

| Command | Returns |
| --- | --- |
| `init` | `ledger`, `schema` |
| `overview` | `next`, `unjudged`, `waiting` and `settled` lists, `totals`, `offset`, and `live` and `abandoned` lists when there are any |
| `search` | `candidates` list, each with its `state`, and a `token` that older scripts use |
| `hypothesis` | `hypothesis` ID, `status` row |
| `record` | `claim` ID, `proofs` list, `similar` list, `unrun_proofs`, `unattested_proofs`, and a `run` row when it was tested. For a list: `claims` and `runs` |
| `record --run` | `execution` preview, `approval`, `similar` list |
| `proof` | `proof` ID |
| `run` | `execution` preview and `approval`, or the `run` row after approval |
| `attest` | `run` row |
| `show` | `kind`, the ID under its own key, `subject` row, `state`, and what hangs off it |
| `show` on a question | Also `status` row, `declared_state`, `computed_state`, `counts`, `evidence`, `complaints` and the lists |
| `show` on a claim | Also `grade`, `proofs`, `phrasings`, `unrun_proofs`, `unattested_proofs`, `complaints`, `dependents` |
| `supersede` | `supersession` number |
| `retract` | `retraction` number |
| `rephrase` | `claim` ID, `phrasing` number |
| `contradict` | `contradiction` number |
| `bears` | `claim` ID, `hypothesis` ID, `direction` |
| `triage` | `triage` number, `hypothesis` ID, `cost`, `consequence` |
| `status` | `status` row |
| `wake` | `wake` list, `ran_checks`. A check that can never run has `cannot_start` |
| `readback` | `readback` number |
| `artifact`, `purge` | `artifact` digest, `state` |

## Older names

`observe`, `dossier`, `grade`, `list`, `queue`, `leases` and `merge` still work, so older
scripts do not break. New work does not need them: `record --run` replaces `observe`,
`show` replaces `dossier` and `grade`, and `overview` replaces `list`, `queue` and `leases`.
