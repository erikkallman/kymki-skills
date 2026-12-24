"""Compare complete task blocks using the frozen Research Ledger protocol."""

import argparse
import json
from pathlib import Path
import random
from statistics import mean, median, quantiles

from pilot_run import DEFAULT_ARMS, STAGES
from pilot_summary import summarize, total


FAMILIES = ("solver", "pipeline", "reports")
TASKS = tuple(f"{family}-scored-{number:02d}" for family in FAMILIES for number in range(1, 5))


def interval(values):
    """Resample whole task pairs within each consecutive family of four."""
    rng = random.Random(4818)
    groups = [values[i:i + 4] for i in range(0, len(values), 4)]
    samples = [median(rng.choice(group) for group in groups for _ in group)
               for _ in range(10000)]
    cuts = quantiles(samples, n=40, method="inclusive")
    return [cuts[0], cuts[-1]]


def aggregate(stages):
    inputs = total(stages, "input_tokens")
    outputs = total(stages, "output_tokens")
    return {
        "seconds": sum(s["seconds"] for s in stages),
        "tokens": None if None in (inputs, outputs) else inputs + outputs,
        "tool_calls": total(stages, "tool_calls"),
    }


def compare(trials):
    blocks = {task: {} for task in TASKS}
    for trial in trials:
        task, arm = trial["fixture"], trial["arm"]
        if task not in blocks or arm not in DEFAULT_ARMS or arm in blocks[task]:
            raise ValueError(f"unexpected or duplicate pair: {task} {arm}")
        row = summarize(trial)
        if (row["block_outcome"] != "completed" or row["score"] is None
                or set(trial["stages"]) != set(STAGES)):
            raise ValueError(f"incomplete trial: {task} {arm}")
        stages = trial["stages"]
        row.update(aggregate(list(stages.values())))
        row["build"] = aggregate([stages["build"]])
        row["followup_and_resume"] = aggregate([stages["interrupt"], stages["resume"]])
        blocks[task][arm] = row
    if any(block.keys() != set(DEFAULT_ARMS) for block in blocks.values()):
        raise ValueError("expected all three methods on each of the 12 tasks")

    scores = {arm: [block[arm]["score"] for block in blocks.values()] for arm in DEFAULT_ARMS}
    comparisons = {}
    for other in ("cold", "notes"):
        pairs = [(block["ledger"], block[other]) for block in blocks.values()]
        matches = sum(a["score"] >= b["score"] for a, b in pairs)
        quality = matches >= 10 and mean(scores["ledger"]) >= mean(scores[other])
        timing = median(a["seconds"] / b["seconds"] for a, b in pairs)
        result = {"matches_or_wins": matches, "quality_pass": quality,
                  "median_time_ratio": timing, "median_token_reduction": None,
                  "interval": None, "cost_pass": None}
        if all(a["tokens"] is not None and b["tokens"] for a, b in pairs):
            savings = [1 - a["tokens"] / b["tokens"] for a, b in pairs]
            low, high = interval(savings)
            result.update(median_token_reduction=median(savings), interval=[low, high],
                          cost_pass=median(savings) >= .15 and low > 0 and timing <= 1.10)
        comparisons[other] = result
    return {"mean_scores": {arm: mean(values) for arm, values in scores.items()},
            "ledger_vs": comparisons, "tasks": blocks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        report = compare(row for path in args.results for row in json.loads(path.read_text()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
