"""What does it cost to write one proved Claim?

The experiment in RESULT.md measured 217 ms per Claim and found nearly all of
it was python starting up. That number only appears through the shell, so this
measures through the shell too. Timing the store in-process would measure the
part that was never the problem.

Three ways to write the same proved Claim:

Proved, meaning the Proof was run:

  record + run   two processes, the way it worked before
  observe        one process

Written but not yet run, which is what a batch can do:

  record         one process per Claim
  batch          one process and one commit for the whole run

Compare inside a group, never across one. A batch writes Claims and runs
nothing, so setting it against `record + run` would count work it never did.
Each arm starts with an empty ledger and one search token per Claim.
Timings exclude search.

    python3 bench/write_cost.py --claims 10 --rounds 5
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUE = "/usr/bin/true" if Path("/usr/bin/true").exists() else "true"
PROOF = {"command": [TRUE], "expect": {"exit_code": 0}}


def ledger(db, *args):
    finished = subprocess.run(
        [sys.executable, "-m", "ledger", "--db", str(db),
         "--agent", "bench", "--session", "s1"] + [str(part) for part in args],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if finished.returncode != 0:
        raise SystemExit("%s\n%s" % (finished.stdout.decode(), finished.stderr.decode()))
    return json.loads(finished.stdout.decode())


def claim(index, hypothesis, token, subject):
    return {
        "form": "prose",
        "body": "%s observation %d holds on case C" % (subject, index),
        "falsifier": "%s observation %d fails on case C" % (subject, index),
        "names": ["solver-a"],
        "hypothesis": hypothesis,
        "direction": "supports",
        "proof_kind": "execution",
        "proof_body": PROOF,
        "token": token,
    }


def setup(db, count):
    ledger(db, "init")
    hypothesis = ledger(
        db, "hypothesis",
        "--statement", "solver A beats solver B on case C",
        "--falsifier", "solver B finishes case C in less wall time",
    )["hypothesis"]
    tokens = [ledger(db, "search", f"observation {index} on case C")["token"]
              for index in range(count)]
    return hypothesis, tokens


def old_way(db, hypothesis, tokens, work):
    start = time.perf_counter()
    for index, token in enumerate(tokens):
        path = work / "one.json"
        path.write_text(json.dumps(claim(index, hypothesis, token, "old")))
        written = ledger(db, "record", "--from", str(path))
        ledger(db, "run", "--trusted-local", written["proofs"][0]["id"])
    return (time.perf_counter() - start) / len(tokens) * 1000


def observed(db, hypothesis, tokens, work):
    start = time.perf_counter()
    for index, token in enumerate(tokens):
        path = work / "one.json"
        path.write_text(json.dumps(claim(index, hypothesis, token, "observed")))
        ledger(db, "observe", "--trusted-local", "--from", str(path))
    return (time.perf_counter() - start) / len(tokens) * 1000


def written_only(db, hypothesis, tokens, work):
    start = time.perf_counter()
    for index, token in enumerate(tokens):
        path = work / "one.json"
        path.write_text(json.dumps(claim(index, hypothesis, token, "written")))
        ledger(db, "record", "--from", str(path))
    return (time.perf_counter() - start) / len(tokens) * 1000


def batched(db, hypothesis, tokens, work):
    path = work / "many.json"
    path.write_text(
        json.dumps([claim(index, hypothesis, token, "batched") for index, token in enumerate(tokens)])
    )
    start = time.perf_counter()
    ledger(db, "record", "--from", str(path))
    return (time.perf_counter() - start) / len(tokens) * 1000


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claims", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args(argv)

    arms = {
        "proved: record+run": old_way,
        "proved: observe": observed,
        "written: record": written_only,
        "written: batch": batched,
    }
    timings = {name: [] for name in arms}
    for _ in range(args.rounds):
        for name, arm in arms.items():
            with tempfile.TemporaryDirectory() as work:
                work = Path(work)
                db = work / "bench.db"
                hypothesis, tokens = setup(db, args.claims)
                timings[name].append(arm(db, hypothesis, tokens, work))

    report = {
        "claims_per_round": args.claims,
        "rounds": args.rounds,
        "ms_per_claim": {
            name: {
                "median": round(statistics.median(values), 1),
                "min": round(min(values), 1),
                "max": round(max(values), 1),
            }
            for name, values in timings.items()
        },
    }
    medians = {name: report["ms_per_claim"][name]["median"] for name in arms}
    report["cut"] = {
        "proved: observe against record+run": round(
            medians["proved: record+run"] / medians["proved: observe"], 1
        ),
        "written: batch against record": round(
            medians["written: record"] / medians["written: batch"], 1
        ),
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
