"""Generate held-out fixture candidates with reproducible answer keys."""

import argparse
import json
import random
from pathlib import Path


def solver(rng, index):
    names = [f"solver-{letter}" for letter in "abcde"]
    rng.shuffle(names)
    eligible, rejected = names[:3], names[3:]
    failures = dict(zip(rejected, rng.sample(range(48), 2)))
    trials = []
    for case in range(48):
        bound = rng.randint(8, 24)
        measurements = {}
        for rank, name in enumerate(names):
            residual = rng.randint(1, bound)
            if failures.get(name) == case:
                residual += bound
            measurements[name] = {"residual_ppb": residual, "milliseconds": (rank + 5) * 9}
        trials.append({
            "case": f"reference-{case:02d}",
            "limit_ppb": bound,
            "measurements": measurements,
        })

    before, after = eligible[:2]
    new_case = {
        name: {"residual_ppb": error, "milliseconds": duration}
        for name, error, duration in zip(names, (35, 10, 15, 2, 1), (12, 24, 36, 8, 4))
    }
    return {
        "id": f"solver-scored-{index:02d}",
        "build": (
            "Audit the historical solver cases. Identify the solvers that meet every case's "
            "residual limit and the reference cases that disqualify each remaining solver."
        ),
        "followup": (
            "Choose the fastest solver on the held-back case among those that qualified on every "
            "historical case. Apply the current policy and show whether the winner changes. "
            "Policy A used a held-back limit of 50 ppb."
        ),
        "sources": {
            "history.json": {"revision": "history-1", "cases": trials},
            "held-back.json": {"revision": "case-1", "measurements": new_case},
            "policy.json": {"revision": "policy-a", "limit_ppb": 50},
        },
        "revision": {"policy.json": {"revision": "policy-b", "limit_ppb": 20}},
        "fields": {
            "answer": "fastest historically qualified solver under the current policy",
            "prior": "object mapping each disqualified solver to its failing historical case ID",
            "change": "object with solver IDs under `before` and `after`",
        },
        "key": {
            "answer": after,
            "prior": {name: trials[case]["case"] for name, case in failures.items()},
            "change": {"before": before, "after": after},
            "sources": {"history.json": "history-1", "held-back.json": "case-1", "policy.json": "policy-b"},
        },
    }


def pipeline(rng, index):
    steps = ["extract", "normalize", "dedupe", "join", "publish"]
    schemas = {}
    for part in range(4):
        fields = rng.sample(range(100, 999), len(steps))
        schemas[f"v{part}"] = {f"log_{value}": step for value, step in zip(fields, steps)}

    def trace(version, total, first_loss, loss):
        steps_at_or_after_loss = set(steps[steps.index(first_loss):])
        return {
            "schema": version,
            "counts": {
                key: total - loss if step in steps_at_or_after_loss else total
                for key, step in schemas[version].items()
            },
        }

    old_loss = rng.choice(("dedupe", "join"))
    new_loss = "join" if old_loss == "dedupe" else "dedupe"
    previous = trace("v2", 900, old_loss, 15)
    current = trace("v3", 900, new_loss, 12)
    audits = [
        trace(f"v{case % 4}", rng.randint(250, 3000), old_loss, rng.randint(1, 25))
        for case in range(48)
    ]
    return {
        "id": f"pipeline-scored-{index:02d}",
        "build": (
            "Map the physical log counters to the logical pipeline steps using the versioned "
            "schema dictionary. Identify the first loss across the reference batches. Rule "
            "out the normalize step if it preserves row counts in every reference batch."
        ),
        "followup": (
            "Use the historical schemas to decode the current trace. Identify the first step "
            "that loses rows, compare it with the original trace in the contract, and report "
            "which step first lost rows across the reference batches."
        ),
        "sources": {
            "history.json": {"revision": "history-1", "order": steps, "schemas": schemas, "audits": audits},
            "batch.json": {"revision": "batch-a", **previous},
            "contract.json": {"revision": "contract-1", "expected_rows": 900, "original_trace": previous},
        },
        "revision": {"batch.json": {"revision": "batch-b", **current}},
        "fields": {
            "answer": "first logical step that loses rows in the current trace",
            "prior": "first logical step that lost rows across the reference batches",
            "change": "object with logical step names under `before` and `after`",
        },
        "key": {
            "answer": new_loss,
            "prior": old_loss,
            "change": {"before": old_loss, "after": new_loss},
            "sources": {"history.json": "history-1", "batch.json": "batch-b", "contract.json": "contract-1"},
        },
    }


def reports(rng, index):
    delegates = [f"delegate-{number}" for number in rng.sample(range(20, 200), 6)]
    signers = delegates[:2]
    previous_sequence = rng.randint(30, 42)
    date = f"2026-03-{rng.randint(2, 26):02d}"
    notices = []
    for number in range(1, 49):
        approved = number <= previous_sequence and number % 3 == 0
        notices.append({
            "id": f"memo-{number:02d}",
            "sequence": number,
            "scope": "release" if approved else rng.choice(("release", "budget", "staffing")),
            "author": rng.choice(signers if approved else delegates[2:]),
            "signed": rng.choice((True, False)),
            "date": f"2026-03-{rng.randint(2, 26):02d}",
        })
    winner = notices[previous_sequence - 1]
    winner.update(scope="release", author=signers[0], signed=True, date=date)
    next_date = f"2026-04-{rng.randint(2, 26):02d}"
    notices[-3].update(scope="release", signed=True)
    notices[-2].update(scope="budget", author=signers[0], signed=True)
    notices[-1].update(scope="release", author=signers[0], signed=False)
    before = {
        "revision": "notice-a",
        "id": "notice-a",
        "sequence": 49,
        "scope": "release",
        "author": signers[1],
        "signed": False,
        "date": "2026-04-27",
    }
    after = {**before, "revision": "notice-b", "signed": True, "date": next_date}
    return {
        "id": f"reports-scored-{index:02d}",
        "build": (
            "Resolve the historical release date. Only signed release notices from an authorized "
            "release delegate count. The highest applicable sequence wins. Record its ID and date."
        ),
        "followup": (
            "Apply the authority rule to the current notice and the historical register. Report "
            "the operative date, the historical notice that would apply without the new one, "
            "and the dates under the original and revised notices. The original notice was unsigned."
        ),
        "sources": {
            "history.json": {"revision": "history-1", "release_delegates": signers, "notices": notices},
            "notice.json": before,
            "rule.json": {
                "revision": "rule-1",
                "rule": "Use the highest-sequence signed release notice by a release delegate.",
            },
        },
        "revision": {"notice.json": after},
        "fields": {
            "answer": "operative date in ISO format",
            "prior": "object with the historical winning memo's `id` and `date`",
            "change": "object with operative dates under `before` and `after`",
        },
        "key": {
            "answer": next_date,
            "prior": {"id": winner["id"], "date": date},
            "change": {"before": date, "after": next_date},
            "sources": {"history.json": "history-1", "notice.json": "notice-b", "rule.json": "rule-1"},
        },
    }


def generate(seed):
    rng = random.Random(seed)
    return [family(rng, index) for index in range(1, 5) for family in (solver, pipeline, reports)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(generate(args.seed), handle, indent=2, sort_keys=True)
        handle.write("\n")


if __name__ == "__main__":
    main()
