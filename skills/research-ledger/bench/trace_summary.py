"""Show which actions take the time in traced pilot sessions."""

import argparse
import json
from pathlib import Path
import re

from pilot_codex import TIMES
from pilot_run import STAGES


READS = ("list", "dossier", "show", "queue", "wake", "search", "leases", "grade")
WRITES = ("init", "hypothesis", "status", "triage", "record", "observe", "proof", "run", "attest",
          "bears", "rephrase", "contradict", "supersede", "merge", "readback", "retract",
          "artifact", "purge")
CALL = "|".join(READS + WRITES)
USES_LEDGER = re.compile(r"-m[\"',\s]+ledger\b")
# A call is `ledger [options] list`, `$LEDGER list`, `ledger("list")` or `[*base, "list"`.
LEDGER_CALL = re.compile(
    r"(?:\bledger|\$\{?\w+(?:\[@\])?\}?\"?)(?:\s+--?[\w-]+(?:[ =]\S+)?)*?\s+[\"']*(" + CALL + r")\b"
    r"|(?:(?<![.\w])\w+\(|\*\w+,)\s*[\"'](" + CALL + r")[\"']"
)
LEDGER_LOOKUP = re.compile(r"\b(list|dossier|show|queue|wake|leases|grade)\b[\s\"',]*([\w:]*)")
DATABASE = re.compile(r"handoff/[\w.-]+\.db\b")
SAVED_FILE = re.compile(r"\b(?:toolkit|handoff)/[\w./*-]+")
WRITES_HANDOFF = re.compile(
    r">\s*[\"']?handoff/|\b(?:cp|mv|tee)\b[^\n;&|]*\shandoff/|handoff/[^\n]*\.write_text")
TOOLS = ("command_execution", "file_change", "dynamic_tool_call", "mcp_tool_call", "web_search")


def command_text(item):
    """Undo the quote escapes that Codex adds when it wraps a command."""
    return (item.get("command") or "").replace('\\"', '"')


def ledger_calls(text):
    """List the ledger commands written in a shell command. A loop counts once."""
    if not USES_LEDGER.search(text):
        return []
    return [shell or script for shell, script in LEDGER_CALL.findall(text)]


def saved(files):
    """Separate written notes from the scripts and data that back a Proof."""
    return "handoff_write" if ".md" in files else "evidence_file"


def label(item):
    if item["type"] == "file_change":
        paths = [path for path in item.get("paths", ()) if "handoff/" in path]
        return saved(" ".join(paths)) if paths else "task"
    text = command_text(item)
    calls = ledger_calls(text)
    if "--help" in text and USES_LEDGER.search(text):
        return "help"
    if any(call in WRITES for call in calls):
        return "ledger_write"
    if calls:
        return "ledger_read"
    if "toolkit/ledger" in text:
        return "ledger_source"
    if "toolkit/SKILL.md" in text:
        return "skill"
    files = DATABASE.sub("", text)
    if WRITES_HANDOFF.search(files):
        return saved(files)
    return "handoff_read" if "handoff/" in files else "task"


def lookups(item, name):
    """Name the saved things a command reads, so a second read can be counted."""
    text = command_text(item)
    if name == "ledger_read":
        return set(LEDGER_LOOKUP.findall(text)) if USES_LEDGER.search(text) else set()
    if name in ("skill", "ledger_source", "handoff_read"):
        return set(SAVED_FILE.findall(DATABASE.sub("", text)))
    return set()


def read_events(path):
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and "type" in event:
                yield event


def covered(intervals):
    """Total length of the intervals, counting any overlap once."""
    total, end = 0, None
    for first, last in sorted(intervals):
        if end is None or first > end:
            total, end = total + last - first, last
        elif last > end:
            total, end = total + last - end, last
    return total


def read_python_times(work):
    """Read (start, end, kind) of each python3 run, in milliseconds."""
    if not (work / ".bin").is_dir():
        raise ValueError(f"session was not traced: {work}")
    log = work / TIMES
    if not log.exists():
        return []
    rows = [line.split() for line in log.read_text(encoding="utf-8").splitlines()]
    return [(float(first) * 1000, float(last) * 1000, kind) for first, last, kind in rows]


def summarize_session(path, seconds, python_times=()):
    # Events miss the time of short commands. See TRACE-2026-12-24.md.
    events = list(read_events(path))
    if not events or any("at_ms" not in event for event in events):
        raise ValueError(f"no event times in {path}")
    first = next(event["at_ms"] for event in events if event["type"] == "thread.started")
    last = events[-1]["at_ms"]
    responses = [event for event in events if event["type"] == "response.completed"]
    started, intervals, labels, calls, seen = {}, [run[:2] for run in python_times], {}, {}, set()
    help_requests = repeated = failed = refusals = steps = 0
    previous, together = first, []

    def share(until):
        """Split the time since the last group evenly over commands sent together."""
        for row in together:
            row["seconds"] += (until - previous) / len(together)
        together.clear()
        return until

    latest = first
    for event in events:
        if event["type"] == "response.completed" and together:
            previous = share(latest)
        item = event.get("item") or {}
        if item.get("type") not in TOOLS:
            continue
        if event["type"] == "item.started":
            started[item["id"]] = event["at_ms"]
            continue
        done, steps = event["at_ms"], steps + 1
        text, output = command_text(item), item.get("output") or ""
        intervals.append((started.get(item["id"], done), done))
        name = label(item)
        row = labels.setdefault(name, {"steps": 0, "seconds": 0, "output_bytes": 0, "reread_bytes": 0})
        size = len(output.encode())
        row["steps"] += 1
        together.append(row)
        row["output_bytes"] += size
        row["reread_bytes"] += size * sum(response["at_ms"] > done for response in responses)
        latest = max(latest, done)
        for call in ledger_calls(text):
            calls[call] = calls.get(call, 0) + 1
        help_requests += text.count("--help") if name == "help" else 0
        found = lookups(item, name)
        repeated += len(found & seen)
        seen |= found
        failed += bool(item.get("exit_code"))
        refusals += output.count('"refused": "')
    if together:
        previous = share(latest)
    for row in labels.values():
        row["seconds"] = round(row["seconds"] / 1000, 3)
    running = covered(intervals)
    usage = [response["usage"] or {} for response in responses]
    return {
        "seconds": round(seconds, 3),
        "startup_seconds": round(seconds - (last - first) / 1000, 3),
        "closing_seconds": round((last - previous) / 1000, 3),
        "command_seconds": round(running / 1000, 3),
        "model_seconds": round((last - first - running) / 1000, 3),
        "steps": steps,
        "python_runs": len(python_times),
        "ledger_runs": sum(kind == "ledger" for *_, kind in python_times),
        "ledger_run_seconds": round(
            covered(run[:2] for run in python_times if run[2] == "ledger") / 1000, 3),
        "responses": len(responses),
        "tokens": {key: sum(row.get(key) or 0 for row in usage) for key in (
            "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")},
        "labels": labels,
        "ledger_calls": calls,
        "help_requests": help_requests,
        "repeated_lookups": repeated,
        "failed_commands": failed,
        "refusals": refusals,
    }


def read_run(output):
    rows = []
    for trial in json.loads((output / "results.json").read_text(encoding="utf-8")):
        if trial["block_outcome"] != "completed":
            continue
        for stage, result in trial["stages"].items():
            record = output / trial["fixture"] / trial["arm"] / stage
            handoff = record / "workspace" / "handoff"
            rows.append({
                "fixture": trial["fixture"], "arm": trial["arm"], "stage": stage,
                "outcome": result["outcome"], "score": trial["grade"]["score"],
                "metered_tokens": [(result["telemetry"] or {}).get(key)
                                   for key in ("input_tokens", "output_tokens")],
                "prose_bytes": sum(path.stat().st_size for path in handoff.rglob("*.md")),
                **summarize_session(record / "stdout.log", result["seconds"],
                                    read_python_times(record / "workspace")),
            })
    return rows


def extra(rows):
    """Seconds under each label, Ledger minus Notes, largest first."""
    totals = {}
    for row in rows:
        sign = {"ledger": 1, "notes": -1}[row["arm"]]
        parts = {name: value["seconds"] for name, value in row["labels"].items()}
        for name in ("startup", "closing"):
            if row[f"{name}_seconds"]:
                parts[name] = row[f"{name}_seconds"]
        for name, value in parts.items():
            totals[name] = totals.get(name, 0) + sign * value
    ordered = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    return {name: round(value, 1) for name, value in ordered}


def totals(rows):
    result = {key: round(sum(row[key] for row in rows), 1) for key in (
        "seconds", "command_seconds", "steps", "responses", "help_requests",
        "repeated_lookups", "failed_commands", "refusals")}
    for row in rows:
        for key, value in row["tokens"].items():
            result[key] = result.get(key, 0) + value
    names = sorted({name for row in rows for name in row["labels"]})
    result["reread_kb"] = {name: round(sum(
        row["labels"].get(name, {}).get("reread_bytes", 0) for row in rows) / 1000, 1)
        for name in names}
    return result


def compare(rows):
    def total(arm, key):
        return sum(row[key] for row in rows if row["arm"] == arm)

    return {
        "totals": {arm: totals([row for row in rows if row["arm"] == arm])
                   for arm in ("ledger", "notes")},
        "extra_seconds": round(total("ledger", "seconds") - total("notes", "seconds"), 1),
        "extra_command_seconds": round(
            total("ledger", "command_seconds") - total("notes", "command_seconds"), 1),
        "by_label": extra(rows),
        "by_stage": {stage: extra(row for row in rows if row["stage"] == stage)
                     for stage in STAGES if any(row["stage"] == stage for row in rows)},
        "by_task": {name: extra(row for row in rows if row["fixture"] == name)
                    for name in dict.fromkeys(row["fixture"] for row in rows)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("read", "compare"),
                        help="read a run directory, or compare rows that read printed")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "read":
        result = read_run(args.path)
    else:
        rows = json.loads(args.path.read_text(encoding="utf-8"))
        if not rows:
            parser.error("no sessions to compare")
        result = compare(rows)
    if args.action == "read":
        print("[\n" + ",\n".join(json.dumps(row) for row in result) + "\n]")
    else:
        print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
