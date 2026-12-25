"""Grade archive tasks against their keys, and compare the methods."""

import argparse
import json
from pathlib import Path
import random
import re


NOTHING = (None, "", "unknown", "null")
#: What each score counts.
OUT_OF = {**dict.fromkeys(("solid", "value", "state", "evidence"), "findings"), "audit": "questions"}


def same(given, expected):
    if isinstance(expected, (int, float)):
        try:
            return abs(float(given) - expected) <= 0.06
        except (TypeError, ValueError):
            return False
    if expected is None:
        return given in NOTHING if isinstance(given, (str, type(None))) else False
    return isinstance(given, str) and given.strip().casefold().removeprefix("the ") == expected.casefold()


def revisions(given):
    """Read the cited items. A revision may come as 2, "2" or "revision 2"."""
    cited = {}
    for name, revision in (given.items() if isinstance(given, dict) else ()):
        found = re.search(r"\d+", str(revision))
        cited[name] = int(found.group()) if found else None
    return cited


def behind(name, task):
    """Every item that the catalogue lists for a question and the questions under it."""
    question = task["questions"][name]
    return set(question["items"]).union(*(behind(other, task) for other in question["on"]))


def grade_finding(given, name, task, fresh=False, cut=False):
    """A finding is solid when its value, its state and its evidence are right.

    `cut` says that the session for this question ended without warning. Its first
    answer may be lost. A later agent then calls its own first answer unchanged.
    """
    key, items = task["key"][name], task["items"]
    given = given if isinstance(given, dict) else {}
    value, state = given.get("value"), str(given.get("state")).strip().casefold()
    cited = {item: revision for item, revision in revisions(given.get("evidence")).items()
             if item not in task["notices"]}
    withdrawn = {item for item in cited if item in items and items[item]["fate"] == "withdrawn"}
    complete = all(cited.get(item) == revision for item, revision in key["evidence"].items())
    if key["value"] is None:
        right = same(value, None) and state == "unknown"
        evidence = complete and set(cited) <= behind(name, task)
        false = not same(value, None)
    else:
        right = same(value, key["value"])
        # Naming most of the archive is not evidence, so half of the items must be about the question.
        about = len(behind(name, task) & set(cited))
        evidence = complete and not withdrawn and about * 2 >= len(cited)
        false = not same(value, None) and (not right or bool(withdrawn))
    state_right = (state in key["states"] or (fresh and state == "new" and key["value"] is not None)
                   or (cut and state == "unchanged" and "changed" in key["states"]))
    return {"value": right, "state": state_right, "evidence": evidence,
            "solid": right and state_right and evidence, "false_claim": false}


def grade_audit(given, asked, notices=()):
    if asked["form"] == "value":
        return same(given, asked["answer"])
    if not isinstance(given, list) or not all(isinstance(name, str) for name in given):
        return False
    named = {name.strip() for name in given} - set(notices)
    return set(asked["answer"]) <= named <= set(asked["answer"]) | set(asked["optional"])


def fetched_again(sessions):
    """Count items that a later session had to get again at the same revision."""
    seen, again = set(), 0
    for result in sessions.values():
        got = {(row["item"], row["revision"]) for row in result["desk"] if row["outcome"] == "given"}
        again += len(got & seen)
        seen |= got
    return again


def grade(result, task):
    fresh = result["method"] == "cold"
    report = result["answers"].get("report")
    report = report if isinstance(report, dict) else {}
    audit = result["answers"].get("audit")
    audit = audit if isinstance(audit, dict) else {}
    cut = {session for session, one in result["sessions"].items() if one["outcome"] == "cut"}
    findings = {name: grade_finding(report.get(name), name, task, fresh, question["session"] in cut)
                for name, question in task["questions"].items()}
    answers = {name: grade_audit(audit.get(name), asked, task["notices"])
               for name, asked in task["audit"].items()}
    return {
        "task": task["id"], "family": task["family"], "method": result["method"],
        **{part: sum(one[part] for one in findings.values())
           for part in ("solid", "value", "state", "evidence", "false_claim")},
        "findings": len(findings), "questions": len(answers),
        "audit": sum(answers.values()), "fetched_again": fetched_again(result["sessions"]),
        "outcomes": {name: one["outcome"] for name, one in result["sessions"].items()},
        "not_solid": {name: [part for part in ("value", "state", "evidence") if not one[part]]
                      for name, one in findings.items() if not one["solid"]},
        "audit_wrong": [name for name, right in answers.items() if not right],
    }


def share(rows, part):
    return round(100 * sum(row[part] for row in rows) / sum(row[OUT_OF[part]] for row in rows), 1)


def totals(rows):
    return {"tasks": len(rows),
            **{part: share(rows, part) for part in OUT_OF},
            "false_claims": sum(row["false_claim"] for row in rows),
            "fetched_again": sum(row["fetched_again"] for row in rows)}


def compare(rows, method, against, part="solid", samples=10_000, seed=4818):
    """Points gained over another method, with a paired bootstrap of the tasks in each family."""
    counted = {(row["task"], row["method"]): row for row in rows}
    gains = {}
    for (task, name), row in counted.items():
        if name == method:
            other = counted[(task, against)]
            gains.setdefault(row["family"], []).append(100 * (row[part] - other[part]) / row[OUT_OF[part]])
    count = sum(map(len, gains.values()))
    rng = random.Random(seed)
    drawn = sorted(sum(sum(rng.choices(family, k=len(family))) for family in gains.values()) / count
                   for _ in range(samples))
    return {"method": method, "against": against, "part": part,
            "gain": round(sum(map(sum, gains.values())) / count, 1),
            "interval": [round(drawn[int(samples * 0.025)], 1), round(drawn[int(samples * 0.975) - 1], 1)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+", help="output directories of archive_run.py")
    args = parser.parse_args()
    tasks = {task["id"]: task for task in json.loads(args.tasks.read_text(encoding="utf-8"))}
    results = [result for run in args.runs
               for result in json.loads((run / "results.json").read_text(encoding="utf-8")) if result["valid"]]
    rows = [grade(result, tasks[result["task"]]) for result in results]
    methods = list(dict.fromkeys(row["method"] for row in rows))
    pairs = [(one, other) for one, other in (("ledger", "notes"), ("ledger", "saved"), ("ledger", "table"),
                                          ("saved", "notes"), ("table", "notes"))
             if one in methods and other in methods]
    print(json.dumps({
        "methods": {name: totals([row for row in rows if row["method"] == name]) for name in methods},
        "comparisons": [compare(rows, *pair, part) for pair in pairs for part in ("solid", "audit")],
        "rows": rows,
    }, indent=1))


if __name__ == "__main__":
    main()
