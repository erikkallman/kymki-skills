## Save one finding

Three calls save one finding. Run them from your project folder.

First add the question. Do this once, and keep the ID it returns:

```bash
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  hypothesis --statement "every reading stays within the limit" \
  --falsifier "one reading above the limit"
```

Then search for the finding, and keep the token:

```bash
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  search "the highest reading is 9"
```

If a candidate already says it, add your proof to that claim. If not, save the
claim and run its proof in one call:

```bash
cat > saved/claim.json <<'EOF'
{"hypothesis": "h_4d5e6f", "direction": "supports", "token": "t_1a2b3c",
 "form": "prose", "body": "the highest reading is 9",
 "falsifier": "a reading above 9", "names": ["readings"],
 "proof_kind": "execution", "proof_body": {
  "command": ["python3", "-c",
   "import json, sys; print(max(json.load(open(sys.argv[1]))['values']))",
   "data/readings.json"],
  "expect": {"value": 9, "tolerance": 0}}}
EOF
python3 -m ledger --db saved/research.db --agent "$AGENT" --session "$SESSION" \
  observe --from saved/claim.json --trusted-local --cwd .
```

- Use `--trusted-local` only for a command you wrote, and only when your caller
  allows local execution. Otherwise follow
  [local execution review](#review-local-execution).
- A proof runs in the ledger's folder unless you pass `--cwd`. Pass it again
  when you `run` the proof later.
- Read each source file where it is, and name it as an argument, as above. The
  store hashes it, and the run goes stale when the file changes. Do not copy it.
- `expect` also takes `stdout_contains`, `at_least`, `at_most` and `exit_code`.
- One line of code proves most findings. Write a script only when you need one.
- To save several findings, put their searches in one shell command. Put their
  saves in the next.
- Ranking, status, readback and artifacts help with long work. One finding does
  not need them.
