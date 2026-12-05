"""Summarize live pilot results without treating partial usage as a total."""

import argparse
import json
from pathlib import Path

from pilot_run import STAGES


def total(stages, key):
    values = [(stage.get("telemetry") or {}).get(key) for stage in stages]
    return sum(values) if values and all(type(value) is int and value >= 0 for value in values) else None


def summarize(trial):
    stages = trial["stages"]
    grade = trial["grade"] or {}
    block_outcome = trial.get("block_outcome", "completed")
    has_all_stages = block_outcome == "completed" and stages.keys() == set(STAGES)
    return {
        "fixture": trial["fixture"],
        "arm": trial["arm"],
        "score": grade.get("score"),
        "critical_failures": grade.get("critical"),
        "block_outcome": block_outcome,
        "seconds": round(sum(stage["seconds"] for stage in stages.values()), 1),
        "tool_calls": total(stages.values(), "tool_calls"),
        "input_tokens": total(stages.values(), "input_tokens") if has_all_stages else None,
        "output_tokens": total(stages.values(), "output_tokens") if has_all_stages else None,
        "outcomes": {name: stage["outcome"] for name, stage in stages.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="+")
    parser.add_argument("--require-complete-usage", action="store_true")
    args = parser.parse_args()
    rows = [summarize(trial) for path in args.results for trial in json.loads(path.read_text())]
    print(json.dumps(rows, indent=2))
    if args.require_complete_usage and (not rows or any(
        row["input_tokens"] is None or row["output_tokens"] is None for row in rows
    )):
        parser.exit(1, "expected complete token counts for every stage of a completed block\n")


if __name__ == "__main__":
    main()
