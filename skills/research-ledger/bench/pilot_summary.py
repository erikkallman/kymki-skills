"""Summarize live pilot results without treating partial usage as a total."""

import argparse
import json
from pathlib import Path


def total(stages, key):
    values = [(stage.get("telemetry") or {}).get(key) for stage in stages]
    return sum(values) if all(type(value) is int for value in values) else None


def summarize(trial):
    stages = trial["stages"]
    grade = trial["grade"] or {}
    return {
        "fixture": trial["fixture"],
        "arm": trial["arm"],
        "score": grade.get("score"),
        "critical_failures": grade.get("critical"),
        "block_outcome": trial.get("block_outcome", "completed"),
        "seconds": round(sum(stage["seconds"] for stage in stages.values()), 1),
        "tool_calls": total(stages.values(), "tool_calls"),
        "input_tokens": total(stages.values(), "input_tokens"),
        "output_tokens": total(stages.values(), "output_tokens"),
        "outcomes": {name: stage["outcome"] for name, stage in stages.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="+")
    parser.add_argument("--require-complete-usage", action="store_true")
    args = parser.parse_args()
    rows = [summarize(trial) for path in args.results for trial in json.loads(path.read_text())]
    print(json.dumps(rows, indent=2))
    if args.require_complete_usage and any(
        row["input_tokens"] is None or row["output_tokens"] is None for row in rows
    ):
        parser.exit(1, "token usage is missing from one or more sessions\n")


if __name__ == "__main__":
    main()
