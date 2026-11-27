"""Measure search and Dossier reads over stores with attested Runs."""

import argparse
import json
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger.store import Ledger


AGENT = "bench"
SESSION = "read-cost"
PROGRESS_INTERVAL = 100


def populate(ledger, size):
    observed_at = datetime.now(timezone.utc).isoformat()
    hypotheses = [
        ledger.add_hypothesis(
            f"Station {station} stays within calibration limits",
            f"A reference reading at station {station} exceeds the limit",
            AGENT, SESSION,
        )
        for station in range(4)
    ]
    claims = []
    for index in range(size):
        body = f"Batch {index} held pressure within the calibration limit"
        name = f"station-{index % 4}"
        if index == 0:
            body = "Intake regulator drift stayed within the calibration limit"
            name = "intake-regulator"
        elif index == 1:
            body = "Intake filter pressure stayed within the calibration limit"
        proof = {
            "kind": "citation",
            "body": {"source": f"bench://reference-gauge/trace/{index}",
                     "quote": "Reference pressure within tolerance", "read_on": observed_at[:10]},
            "horizon_days": 30,
        }
        if index % 12 == 4:
            proof = {
                "kind": "measurement",
                "body": {"procedure": f"Compare reference gauge trace {index} to limit",
                         "observed_at": observed_at},
            }
        claims.append({
            "form": "prose",
            "body": body,
            "falsifier": "The pressure exceeded the calibration limit",
            "names": [name],
            "proof": proof,
            "relevance": {"hypothesis": hypotheses[index % 4], "direction": "supports"},
            "token": ledger.search(body, AGENT, SESSION, names=[name])["token"],
        })
    written = ledger.record_many(claims, AGENT, SESSION)
    for index, claim in enumerate(written):
        proof = ledger.proofs_of(claim)[0]["id"]
        ledger.attest(proof, "pass", AGENT, SESSION, "Reference trace within tolerance",
                      observed_at=observed_at)
        if index and index % 8 == 0:
            ledger.attest(proof, "fail", AGENT, SESSION, "Repeat trace exceeded tolerance",
                          observed_at=observed_at)
    return hypotheses[0], written[0]


def measure(ledger, operation, repeats):
    operation()
    elapsed = []
    for _ in range(repeats):
        start = time.perf_counter()
        operation()
        elapsed.append(time.perf_counter() - start)

    statements = 0
    progress = 0

    def trace(_statement):
        nonlocal statements
        statements += 1

    def count_progress():
        nonlocal progress
        progress += PROGRESS_INTERVAL
        return 0

    connection = ledger.connection
    connection.set_trace_callback(trace)
    connection.set_progress_handler(count_progress, PROGRESS_INTERVAL)
    try:
        operation()
    finally:
        connection.set_progress_handler(None, 0)
        connection.set_trace_callback(None)
    return {"median_ms": round(statistics.median(elapsed) * 1000, 3),
            "sql_statements": statements, "approximate_sqlite_steps": progress}


def benchmark(ledger, size, repeats):
    hypothesis, expected = populate(ledger, size)

    def search(query, names=()):
        candidates = ledger.search(query, AGENT, SESSION, names=names)["candidates"]
        if [item["claim"] for item in candidates] != [expected]:
            raise RuntimeError(f"search candidates changed for {query!r}, names={names!r}")

    def dossier():
        result = ledger.dossier(hypothesis, agent=AGENT)
        if result["counts"]["supports"] != (size + 3) // 4:
            raise RuntimeError("Dossier omitted a Claim")
        count = sum(index % 12 != 4 and (not index or index % 8 != 0)
                    for index in range(0, size, 4))
        if result["evidence"]["supports"] != count:
            raise RuntimeError("Dossier changed passing evidence")

    return {
        "claims": size,
        "runs": ledger.count("runs"),
        "search_words": measure(ledger, lambda: search("intake regulator drift"), repeats),
        "search_names": measure(
            ledger, lambda: search("inlet control valve", names=("intake-regulator",)), repeats,
        ),
        "dossier": measure(ledger, dossier, repeats),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, action="append", help="Claim count, repeatable")
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    sizes = args.size or [128, 1024]
    if args.repeats < 1 or min(sizes) < 1:
        parser.error("sizes and repeats must be positive")
    results = []
    for size in sizes:
        with tempfile.TemporaryDirectory() as work:
            ledger = Ledger.create(Path(work) / "bench.db")
            try:
                results.append(benchmark(ledger, size, args.repeats))
            finally:
                ledger.close()
    print(json.dumps({"sqlite": sqlite3.sqlite_version, "repeats": args.repeats,
                      "stores": results}, indent=2))


if __name__ == "__main__":
    main()
