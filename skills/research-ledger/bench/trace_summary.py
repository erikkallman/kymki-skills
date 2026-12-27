"""Show which actions take the time in traced pilot sessions."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
from statistics import median
import tempfile

from pilot_codex import TIMES
from pilot_run import STAGES


READS = ("overview", "list", "dossier", "show", "queue", "wake", "search", "leases", "grade")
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
LEDGER_LOOKUP = re.compile(r"\b(overview|list|dossier|show|queue|wake|leases|grade)\b[\s\"',]*([\w:]*)")
DATABASE = re.compile(r"handoff/[\w.-]+\.db\b")
SAVED_FILE = re.compile(r"\b(?:toolkit|handoff)/[\w./*-]+")
WRITES_HANDOFF = re.compile(
    r">\s*[\"']?handoff/|\b(?:cp|mv|tee)\b[^\n;&|]*\shandoff/|handoff/[^\n]*\.write_text")
JSON_NAME = re.compile(r"[\w-][\w.-]*\.json\b")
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
    if "toolkit/SKILL.md" in text or "toolkit/references" in text:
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


def read_python_times(work, provider="codex"):
    """Read (start, end, kind) of each python3 run, in milliseconds."""
    if not (work / ".bin").is_dir():
        if provider == "claude":  # Its events arrive as commands run, so they carry the times.
            return []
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
        "unmetered_responses": max(0, sum(
            event["type"] == "response.started" for event in events) - len(responses)),
        "tokens": {key: sum(row.get(key) or 0 for row in usage) for key in (
            "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")},
        "labels": labels,
        "ledger_calls": calls,
        "help_requests": help_requests,
        "repeated_lookups": repeated,
        "failed_commands": failed,
        "refusals": refusals,
    }


def unpinned_names(command, environment, inputs, folders):
    """Name the JSON files a run read whose contents the ledger did not hash."""
    kept = {**environment.get("code", {}), **environment.get("watch", {})}
    pinned = {Path(name).name for name, digest in kept.items() if digest != "missing"}
    text = command if isinstance(command, str) else " ".join(map(str, command))
    local = {}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file():
                local.setdefault(path.name, []).append(path)
    for name in pinned:
        for path in local.get(name, ()):
            if path.suffix != ".json":
                text += "\n" + path.read_text(encoding="utf-8", errors="replace")
    return {
        name for name in set(JSON_NAME.findall(text)) - pinned
        if name in local and not any(
            "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() in inputs
            for path in local[name])
    }


def read_evidence(handoff):
    """Count what the saved ledger can prove. A handoff without a ledger has no counts."""
    found = sorted(handoff.rglob("*.db"))
    if not found:
        return None
    result = {"claims": 0, "proved": 0, "runs": 0, "missing_watch": 0, "passed": 0,
              "passed_on_source": 0}
    unpinned = set()
    for path in found:
        with tempfile.TemporaryDirectory() as tmp:
            # Work on a copy, because opening a database can change its files.
            for part in path.parent.glob(path.name + "*"):
                if not part.name.endswith("-shm"):
                    shutil.copy(part, tmp)
            connection = sqlite3.connect(str(Path(tmp) / path.name))
            try:
                result["claims"] += connection.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
                result["proved"] += connection.execute(
                    "SELECT COUNT(DISTINCT p.claim_id) FROM runs r JOIN proofs p ON p.id = r.proof_id "
                    "WHERE r.how = 'executed' AND r.verdict = 'pass'").fetchone()[0]
                runs = connection.execute(
                    "SELECT r.environment, r.inputs, r.verdict, p.body FROM runs r "
                    "JOIN proofs p ON p.id = r.proof_id WHERE r.how = 'executed'").fetchall()
            finally:
                connection.close()
        for environment, inputs, verdict, body in runs:
            environment = json.loads(environment or "{}")
            result["runs"] += 1
            result["missing_watch"] += "missing" in environment.get("watch", {}).values()
            if verdict == "pass":
                kept = [*environment.get("code", {}), *environment.get("watch", {})]
                result["passed"] += 1
                result["passed_on_source"] += any("sources" in Path(name).parts for name in kept)
                unpinned |= unpinned_names(json.loads(body)["command"], environment,
                                           json.loads(inputs or "[]"),
                                           (handoff, handoff.parent / "sources", handoff.parent))
    return {**result, "unpinned": sorted(unpinned)}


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
                "evidence": read_evidence(handoff),
                "prose_bytes": sum(path.stat().st_size for path in handoff.rglob("*.md")),
                **summarize_session(record / "stdout.log", result["seconds"],
                                    read_python_times(record / "workspace",
                                                      (result["telemetry"] or {}).get("provider"))),
            })
    return rows


def extra(rows, arm, against):
    """Seconds under each label, one method minus the other, largest first."""
    totals = {}
    for row in rows:
        sign = {arm: 1, against: -1}[row["arm"]]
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
    # The counts in a handoff include the earlier stages, so take the last one.
    saved = {row["fixture"]: row["evidence"]["claims"] for row in rows if row.get("evidence")}
    if any(saved.values()):
        result["claims"] = sum(saved.values())
        result["save_seconds_per_claim"] = round(sum(
            row["labels"].get(name, {}).get("seconds", 0)
            for row in rows for name in ("ledger_write", "evidence_file")) / result["claims"], 1)
    return result


def cost_ratios(rows, arm, against):
    """Divide one method's cost by the other's, for each task over its sessions."""
    def cost(fixture, name, key):
        return sum(row["seconds"] if key == "seconds" else
                   row["tokens"]["input_tokens"] + row["tokens"]["output_tokens"]
                   for row in rows if row["fixture"] == fixture and row["arm"] == name)

    exact = {fixture: {key: cost(fixture, arm, key) / cost(fixture, against, key)
                       for key in ("seconds", "tokens")}
             for fixture in dict.fromkeys(row["fixture"] for row in rows)}
    return {
        "by_task": {fixture: {key: round(value, 3) for key, value in ratio.items()}
                    for fixture, ratio in exact.items()},
        "median": {key: round(median(ratio[key] for ratio in exact.values()), 3)
                   for key in ("seconds", "tokens")},
    }


def compare(rows, arm="ledger", against="notes"):
    rows = [row for row in rows if row["arm"] in (arm, against)]

    def total(name, key):
        return sum(row[key] for row in rows if row["arm"] == name)

    return {
        "totals": {name: totals([row for row in rows if row["arm"] == name])
                   for name in (arm, against)},
        "ratios": cost_ratios(rows, arm, against),
        "extra_seconds": round(total(arm, "seconds") - total(against, "seconds"), 1),
        "extra_command_seconds": round(
            total(arm, "command_seconds") - total(against, "command_seconds"), 1),
        "by_label": extra(rows, arm, against),
        "by_stage": {stage: extra((row for row in rows if row["stage"] == stage), arm, against)
                     for stage in STAGES if any(row["stage"] == stage for row in rows)},
        "by_task": {name: extra((row for row in rows if row["fixture"] == name), arm, against)
                    for name in dict.fromkeys(row["fixture"] for row in rows)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("read", "compare"),
                        help="read a run directory, or compare rows that read printed")
    parser.add_argument("path", type=Path)
    parser.add_argument("--arm", default="ledger", help="the method to compare (default: ledger)")
    parser.add_argument("--against", default="notes", help="the method it is set against (default: notes)")
    args = parser.parse_args()
    if args.action == "read":
        result = read_run(args.path)
    else:
        rows = json.loads(args.path.read_text(encoding="utf-8"))
        if not rows:
            parser.error("no sessions to compare")
        for name in (args.arm, args.against):
            if not any(row["arm"] == name for row in rows):
                parser.error(f"no {name} sessions in {args.path}")
        result = compare(rows, args.arm, args.against)
    if args.action == "read":
        print("[\n" + ",\n".join(json.dumps(row) for row in result) + "\n]")
    else:
        print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
