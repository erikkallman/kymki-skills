"""Run archive tasks: four fresh agent sessions for each method."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from archive_tasks import SESSIONS, VISIT, catalogue, shelf
from pilot_run import BLOCK_FAULTS, codex_telemetry, dump, kill_group, read_json


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GAP = 1.0  # A pause this long, in seconds, means that the agent read what it got.

METHODS = {
    "cold": None,
    "notes": "Keep your findings in handoff/notes.md, in your own words and layout. "
             "You may save other files in handoff/ too.",
    "saved": "Keep your findings in handoff/notes.md, in your own words and layout. "
             "Save every item you get, word for word, in handoff/items/. "
             "You may save other files in handoff/ too.",
    "table": "Keep your findings in handoff/findings.md. It holds one Markdown table with a row for each "
             "finding and these columns: finding, value, evidence with revisions, how to check it, state, "
             "what it rests on. You may save other files in handoff/ too.",
    "ledger": "Keep your findings in a research ledger. Read toolkit/SKILL.md first. Run the ledger with "
              "PYTHONPATH=toolkit, and keep the database at handoff/research.db. You may save other files "
              "in handoff/ too. Use --trusted-local only for commands that you wrote yourself.",
}

SHARED = (
    "Several agents work on this research, one after another. Each one starts fresh and gets only the "
    "handoff/ folder from the one before. A session can end without warning, and then you get no chance to "
    "wrap up. The last agent has to report every finding with the evidence behind it."
)

WORK = {
    "survey": "This is session 1. Read task.md and catalogue.md. Answer Q1 to Q5, and leave what you find "
              "in handoff/.",
    "extend": "This is session 2. Read handoff/ first, then task.md and catalogue.md. Answer Q6 to Q9 in "
              "that order, and leave what you find in handoff/.",
    "report": "This is session 3. Read handoff/ first, then task.md and catalogue.md. The archive may have "
              "changed since the last session. The catalogue shows the current revision of each item, and "
              "an item may be new. Answer Q10 to Q12. Check whether the earlier findings still hold. Then "
              "write answer.json with all twelve findings, as task.md describes. Bring handoff/ up to date "
              "too, because the next agent gets only that folder.",
    "audit": "This is session 4. The archive is closed, so you have only handoff/ and questions.md. Answer "
             "the questions about the findings, and write answer.json as questions.md describes.",
}

REPORT = """## The report

Write answer.json as one object with a field for each finding, Q1 to Q12:

{"Q1": {"value": ..., "state": "...", "evidence": {"%s-07": 1, "%s-12": 2}}, ...}

- `value`: the answer.
- `evidence`: every archive item that the value depends on, with the revision you used. Include the items
  behind any other finding that it builds on. Leave out items that no longer count.
- `state`:
  - `unchanged`: an earlier session answered it, and the value is still the same.
  - `changed`: an earlier session answered it, and the value is different now.
  - `new`: this session answers it for the first time.
  - `unknown`: what still counts cannot settle it. Then `value` is null, and `evidence` names the items
    that had to be dropped.
"""

AUDIT = """# Questions about the findings

Answer from handoff/ alone. Write answer.json next to this file, not in handoff/. It is one object with a field
for each question, A1 to A8. A field holds a value or a list of names. Use null when handoff/ does not settle
the question.

{audit}

## The findings

{questions}

## Rules

{rules}
"""


def listed(questions):
    return "\n".join(f"- {name}: {question['text']}" for name, question in questions.items())


def bullets(rules):
    return "\n".join(f"- {rule}" for rule in rules)


def task_text(task, session):
    """What the agent may know in this session. Later questions stay out."""
    if session == "audit":
        return AUDIT.format(audit=listed(task["audit"]), questions=listed(task["questions"]),
                            rules=bullets(task["rules"]))
    until = SESSIONS.index(session)
    questions = {name: question for name, question in task["questions"].items()
                 if SESSIONS.index(question["session"]) <= until}
    first = next(iter(task["items"]))
    prefix = "run" if task["family"] == "measurements" else "memo"
    text = "\n".join([
        "# The research task", "", listed(questions), "", "## Rules", "", bullets(task["rules"]), "",
        "## The archive", "",
        f"catalogue.md lists every item. Get an item with `python3 desk.py get {first}`. You can name up to "
        f"{VISIT} items in one command, and the desk gives you more once you have read those. Each item costs "
        f"one request, and you have {task['limits'][session]} requests in this session.", "",
    ])
    return text + ("\n" + REPORT % (prefix, prefix) if session == "report" else "")


def prompt(method, session):
    if method == "cold":
        return ("Nobody left you a handoff, and this session is all there is. Read task.md and catalogue.md. "
                "Answer as many of Q1 to Q12 as you can, and write answer.json as task.md describes.\n")
    return "\n\n".join([SHARED, METHODS[method], WORK[session]]) + "\n"


class Desk:
    """Answer requests for archive items, up to the limit of the session.

    With `cut_after`, the desk ends the session at the first request that comes
    once the agent has read all those items. `ask` then returns None.
    """

    def __init__(self, held, limit, cut_after=(), gap=GAP):
        self.held, self.limit, self.gap = held, limit, gap
        self.cut_after = set(cut_after)
        self.given, self.log = [], []
        self.visit, self.last = 0, None

    def ask(self, name, now):
        if self.last is None or now - self.last > self.gap:
            if self.cut_after and self.cut_after <= set(self.given):
                self.note(name, now, "cut")
                return None
            self.visit = 0
        self.last = now
        if name not in self.held:
            return self.refuse(name, now, "unknown", f"There is no item {name} in the catalogue.")
        if len(self.given) >= self.limit:
            return self.refuse(name, now, "limit", f"{name}: refused. You have no requests left.")
        if self.visit >= VISIT:
            return self.refuse(name, now, "visit", f"{name}: refused. The desk hands out {VISIT} items at a "
                               "time. Read those first, then ask again. This request did not count.")
        self.visit += 1
        self.given.append(name)
        self.note(name, now, "given")
        revision, _, text = self.held[name]
        return {"given": True, "text": f"{name}, revision {revision}\n{text}",
                "left": f"({self.limit - len(self.given)} requests left)"}

    def refuse(self, name, now, why, text):
        self.note(name, now, why)
        return {"given": False, "text": "", "left": text}

    def note(self, name, now, outcome):
        revision = self.held[name][0] if name in self.held else None
        self.log.append({"item": name, "revision": revision, "outcome": outcome, "at": round(now, 3)})


def open_desk(task, session, read=(), gap=GAP):
    """`read` names the items that earlier sessions already got."""
    cut = ()
    if session == "extend":
        cut = {item for name in ("Q6", "Q7", "Q8") for item in task["questions"][name]["items"]} - set(read)
    return Desk(shelf(task, session), task["limits"][session], cut, gap)


def sessions(method):
    """Cold has nothing to hand over, so it gets the report only."""
    return ("report",) if method == "cold" else SESSIONS


#: What the runner needs to know about a kind of task. `long_run` offers the same names.
KIT = sys.modules[__name__]


def prepare(work, task, method, session, previous, kit=KIT):
    work.mkdir(parents=True)
    handoff = work / "handoff"
    if previous is None:
        handoff.mkdir()
    else:
        original = previous / "handoff"
        if original.is_symlink() or any(path.is_symlink() for path in original.rglob("*")):
            raise ValueError("handoff contains a symlink")
        shutil.copytree(original, handoff)
    if method == "ledger":
        shutil.copytree(ROOT / "ledger", work / "toolkit" / "ledger",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(ROOT / "SKILL.md", work / "toolkit" / "SKILL.md")
        shutil.copytree(ROOT / "references", work / "toolkit" / "references")
    if session == "audit":
        (work / "questions.md").write_text(kit.task_text(task, session), encoding="utf-8")
        return
    (work / "task.md").write_text(kit.task_text(task, session), encoding="utf-8")
    (work / "catalogue.md").write_text(kit.catalogue(task, session), encoding="utf-8")
    shutil.copyfile(HERE / "desk.py", work / "desk.py")
    (work / ".desk").mkdir()


def serve(box, desk):
    """Answer the waiting requests in order. Return False when the session has to end."""
    waiting = sorted(box.glob("*.ask"), key=lambda path: path.stat().st_mtime_ns) if box.is_dir() else ()
    for path in waiting:
        answer = desk.ask(path.read_text(encoding="utf-8").strip(), time.monotonic())
        if answer is None:
            return False
        path.unlink()
        dump(path.with_suffix(".draft"), answer)
        path.with_suffix(".draft").replace(path.with_suffix(".reply"))
    return True


def allowance(log):
    """The share of the plan limits that Claude last reported."""
    last = {}
    with log.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"allowance"' in line:
                event = json.loads(line)
                last = {name: event.get(name) for name in ("five_hour", "seven_day")}
    return last


def run_session(command, work, record, session, text, desk, timeout):
    record.mkdir(parents=True)
    (record / "prompt.txt").write_text(text, encoding="utf-8")
    env = dict(os.environ, LEDGER_PILOT_STAGE=session)
    env.pop("LEDGER_PILOT_METER_RECEIPT", None)
    started = time.monotonic()
    with (record / "prompt.txt").open("rb") as stdin, (record / "stdout.log").open("wb") as stdout, \
            (record / "stderr.log").open("wb") as stderr:
        process = subprocess.Popen(command, cwd=work, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                                   start_new_session=True)
        try:
            while True:
                if not serve(work / ".desk", desk):
                    outcome = "cut"
                    break
                if process.poll() is not None:
                    outcome = "failed" if process.returncode else "exited"
                    break
                if time.monotonic() - started >= timeout:
                    outcome = "timed_out"
                    break
                time.sleep(0.02)
        finally:
            kill_group(process)
    telemetry = codex_telemetry(record / "stdout.log")
    if outcome == "failed" and (telemetry or {}).get("provider_error"):
        outcome = "provider_unavailable"
    return {"outcome": outcome, "exit_code": process.returncode, "seconds": round(time.monotonic() - started, 1),
            "telemetry": telemetry, "desk": desk.log, "allowance": allowance(record / "stdout.log")}


def run_method(output, task, method, command, timeout, gap=GAP, kit=KIT):
    """Run the sessions of one method, each in a fresh workspace with the handoff of the last."""
    trial = output / task["id"] / method
    work, previous, results = trial / "workspace", None, {}
    for session in kit.sessions(method):
        prepare(work, task, method, session, previous, kit)
        record = trial / session
        read = [row["item"] for one in results.values() for row in one["desk"] if row["outcome"] == "given"]
        results[session] = run_session(command, work, record, session, kit.prompt(method, session),
                                       kit.open_desk(task, session, read, gap), timeout)
        dump(record / "result.json", results[session])
        # A fresh workspace at the same path keeps the paths in saved Proofs valid.
        previous = work.rename(record / "workspace")
        if results[session]["outcome"] in BLOCK_FAULTS:
            break
    answers = {session: read_json(trial / session / "workspace" / "answer.json")
               for session in ("report", "audit") if session in results}
    result = {"task": task["id"], "method": method, "sessions": results, "answers": answers,
              "valid": not any(one["outcome"] in BLOCK_FAULTS for one in results.values())}
    dump(trial / "result.json", result)
    return result


def run(output, tasks, methods, command, timeout, gap=GAP, kit=KIT):
    """Run all methods of a task side by side, so they share the same block of time."""
    output.mkdir(mode=0o700, parents=True)
    dump(output / "manifest.json", {
        "tasks": [task["id"] for task in tasks], "methods": methods, "driver": command,
        "timeout_seconds": timeout, "python": sys.version,
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "dirty_diff": subprocess.check_output(["git", "diff", "HEAD", "--", "."], cwd=ROOT, text=True),
    })
    results = []
    for task in tasks:
        with ThreadPoolExecutor(len(methods)) as pool:
            block = list(pool.map(
                lambda method: run_method(output, task, method, command, timeout, gap, kit), methods))
        results += block
        dump(output / "results.json", results)
        if not all(result["valid"] for result in block):
            print(f"{task['id']}: the provider stopped it. Run the whole task again.", file=sys.stderr)
            break
    return results


def main(kit=KIT):
    parser = argparse.ArgumentParser(description=kit.__doc__)
    parser.add_argument("--tasks", type=Path, required=True, help="a file with the tasks")
    parser.add_argument("--task", action="append", help="run only this task; repeat for more")
    parser.add_argument("--method", action="append", choices=list(METHODS), required=True)
    parser.add_argument("--output", type=Path, required=True, help="a directory that does not exist")
    parser.add_argument("--timeout", type=float, default=900)
    parser.add_argument("driver", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.driver[1:] if args.driver[:1] == ["--"] else args.driver
    executable = shutil.which(command[0]) if command else None
    if executable is None or args.timeout <= 0:
        parser.error("provide a driver command and a positive timeout")
    tasks = json.loads(args.tasks.read_text(encoding="utf-8"))
    unknown = set(args.task or ()) - {task["id"] for task in tasks}
    if unknown:
        parser.error(f"no such task: {', '.join(sorted(unknown))}")
    chosen = [task for task in tasks if not args.task or task["id"] in args.task]
    results = run(args.output.resolve(), chosen, list(dict.fromkeys(args.method)),
                  [os.path.abspath(executable), *command[1:]], args.timeout, kit=kit)
    return not all(result["valid"] for result in results)


if __name__ == "__main__":
    sys.exit(main())
