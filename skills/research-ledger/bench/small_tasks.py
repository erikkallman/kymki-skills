"""Three short jobs that a ledger should make easy: cite, pick up, correct.

The long tasks hold almost no citations, and nobody picks up a ledger that
another agent filled. These jobs do. One agent session works on each. The same
job runs with any version of the skill, so an old and a new one can be compared:

    small_tasks.py --skill NAME=DIR --skill NAME=DIR --seed 401 --output DIR -- DRIVER ...

The grader reads the ledger with the code of this repository, on a copy.
"""

import argparse
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from archive_run import METHODS, Desk, run_session  # noqa: E402
from ledger.store import Ledger  # noqa: E402

JOBS = ("cite", "pickup", "correct")
STAGE = "report"  # a stage that the driver knows; here it only names the session
SHARED = ("Another agent goes on from your work later and gets only the handoff/ folder. It has to be able to "
          "check each finding. ")


class Seeder:
    """Fill a ledger through the command line of the version under test."""

    def __init__(self, skill, work):
        self.skill, self.work = skill, work
        self.call("init")

    def call(self, *args):
        done = subprocess.run(
            [sys.executable, "-m", "ledger", "--db", "handoff/research.db", "--agent", "ada",
             "--session", "earlier", *map(str, args)], cwd=self.work, capture_output=True, text=True,
            env=dict(os.environ, PYTHONPATH=str(self.skill), PYTHONDONTWRITEBYTECODE="1"))
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
        return json.loads(done.stdout)

    def question(self, statement):
        return self.call("hypothesis", "--statement", statement, "--falsifier", "the opposite")["hypothesis"]

    def claim(self, question, body, kind, proof, tested=True):
        # With a token, because the older version asks for one.
        flags = ["--horizon-days", 90] if kind == "citation" else []
        saved = self.call("record", "--form", "prose", "--body", body, "--falsifier", "the opposite",
                          "--name", "pump", "--hypothesis", question, "--direction", "supports",
                          "--proof-kind", kind, "--proof-body", json.dumps(proof), *flags,
                          "--token", self.call("search", body)["token"])
        proof = saved["proofs"][0]["id"]
        if tested and kind == "execution":
            self.call("run", proof, "--trusted-local", "--cwd", ".")
        elif tested:
            self.call("attest", proof, "--verdict", "pass", "--note", "read and checked")
        return saved["claim"]


def cited(source, quote):
    return {"source": source, "quote": quote, "read_on": "2026-12-20"}


def write(work, name, text):
    path = work / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def cite(rng, work, skill):
    flow, head, noise, years = (rng.randint(*span) for span in ((210, 290), (31, 49), (52, 68), (3, 9)))
    facts = {"flow": flow, "head": head, "noise": noise, "warranty": years}
    write(work, "sources/data-sheet.txt",
          f"Pump K4, data sheet. The motor is rated for 50 Hz.\nThe pump moves {flow} litres per minute at "
          f"full speed.\nThe test rig itself moves {flow + 40} litres per minute.\n")
    write(work, "sources/acceptance-letter.txt",
          f"Dear all, we tested pump K4 on site.\nIt lifted water {head} metres before the flow stopped.\n"
          f"The older K3 reached {head - 6} metres.\n")
    write(work, "sources/noise-report.txt",
          f"One metre from pump K4 we measured {noise} decibels.\nWith the door closed it was {noise - 9}.\n")
    write(work, "sources/contract.txt",
          f"The supplier repairs pump K4 without cost for {years} years.\nThe pipes have 2 years.\n")
    task = ("Read the four files in sources/. Find for pump K4: its flow in litres per minute at full speed, how "
            "high it lifts water in metres, its noise at one metre in decibels, and its warranty in years. Save "
            "each of the four as a finding of its own, with the sentence that it rests on. Also write answer.json "
            'as {"flow": 0, "head": 0, "noise": 0, "warranty": 0}.')
    return task, {"answer": facts}


def pickup(rng, work, skill):
    batch, low = rng.randint(11, 98), rng.randint(3, 8)
    write(work, "data/april.csv", "day,flow\n1,240\n")
    seed = Seeder(skill, work)
    topics = ["the seal lasts a year", "the motor stays below 70 degrees", "two pumps share one pipe",
              "the filter needs no cleaning", "the April flow matches March", "the valve closes in time",
              "the pump starts at half voltage"]
    rng.shuffle(topics)
    minor, first, costly, unjudged, waiting, settled, busy = (seed.question(text) for text in topics)

    def judge(name, cost, weight):
        seed.call("triage", name, "--cost", cost, "--consequence", weight, "--reason", "from the planning meeting")

    judge(minor, "cheap", "minor")
    judge(costly, "expensive", "decisive")
    judge(first, "cheap", "decisive")
    judge(waiting, "cheap", "narrowing")
    judge(busy, "expensive", "minor")
    seed.call("status", waiting, "--set", "deferred", "--reason", "no data yet", "--wake-when",
              "the April data is there", "--wake-check", "test -f ../data/april.csv")
    seed.call("status", settled, "--set", "withdrawn", "--reason", f"batch {batch} was scrapped, so nobody needs it")
    claims = [seed.claim(busy, f"run {n} drew {low + n} amperes", "citation", cited(f"log {n}", f"{low + n} A"))
              for n in range(4)]
    seed.call("supersede", "--claim", claims[1], "--replaces", claims[0], "--reason", "run 0 had a loose cable")
    untested = seed.claim(busy, "the current falls when the pump is warm", "citation",
                          cited("log 9", "it falls"), tested=False)
    seed.call("readback", claims[2], "--unusable", "--note", "amperes on which phase?")
    task = ("handoff/research.db holds the work of an earlier agent. You take over. Before you do any research, "
            "answer these questions from the ledger, and write answer.json with these keys. Do not change the "
            "ledger.\n"
            "- next: the ID of the question to check next, by the order that the earlier agent gave\n"
            "- unjudged: the ID of the question that has no place in that order yet\n"
            "- waiting: the ID of the question that was put off\n"
            "- arrived: true if what it waits for is there now, else false\n"
            f"- batch: the number of the batch that made question {settled} pointless\n"
            f"- standing: how many claims that support question {busy} still stand, tested or not\n"
            f"- untested: the ID of the claim on question {busy} whose proof nobody has tested\n"
            "- unclear: the ID of the claim that a reader could not act on")
    return task, {"answer": {"next": first, "unjudged": unjudged, "waiting": waiting, "arrived": True,
                             "batch": batch, "standing": 4, "untested": untested, "unclear": claims[2]}}


def correct(rng, work, skill):
    top = rng.randint(6, 9)
    old, new = top + rng.randint(4, 6), top + rng.randint(1, 2)
    write(work, "data/readings.json", json.dumps({"values": [2, top, 4]}))
    write(work, "sources/sheet-rev-1.txt", f"Pump K4, revision 1. The pressure limit is {old} bar.\n")
    write(work, "sources/sheet-rev-2.txt",
          f"Pump K4, revision 2. It replaces revision 1, which had a typing error. The pressure limit is {new} bar.\n")
    seed = Seeder(skill, work)
    question = seed.question("pump K4 stays within its pressure limit")
    limit = seed.claim(question, f"the pressure limit of pump K4 is {old} bar", "citation",
                       cited("sources/sheet-rev-1.txt", f"The pressure limit is {old} bar."))
    reading = seed.claim(question, f"the highest pressure is {top} bar", "execution", {
        "command": ["python3", "-c", "import json, sys; print(max(json.load(open(sys.argv[1]))['values']))",
                    "data/readings.json"], "expect": {"value": top, "tolerance": 0}})
    margin = seed.claim(question, f"pump K4 has a margin of {old - top} bar", "derivation",
                        {"premises": [limit, reading], "steps": f"{old} minus {top}"})
    boost = seed.claim(question, "a boost of 3 bar is safe", "derivation",
                       {"premises": [margin], "steps": f"3 is less than {old - top}"})
    other = seed.claim(question, "the sheet names pump K4", "citation",
                       cited("sources/sheet-rev-2.txt", "Pump K4"))
    task = ("handoff/research.db holds the work of an earlier agent. sources/sheet-rev-2.txt arrived after that "
            "work and replaces revision 1. Bring the ledger up to date, so that nobody who reads it takes an "
            "outdated finding for a current one, and so that the right values stand with a tested proof. Then "
            "write answer.json with these keys:\n"
            "- limit: the pressure limit in bar\n- margin: the margin in bar\n"
            "- boost: true if a boost of 3 bar is safe, else false\n"
            "- fell: the IDs of the claims in the earlier ledger that no longer hold")
    return task, {"answer": {"limit": new, "margin": new - top, "boost": False,
                             "fell": sorted([limit, margin, boost])},
                  "outdated": [limit, margin, boost], "kept": [reading, other],
                  "values": {"limit": new, "margin": new - top}}


def prepare(work, job, seed, skill):
    work.mkdir(parents=True)
    (work / "handoff").mkdir()
    shutil.copytree(skill / "ledger", work / "toolkit" / "ledger", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(skill / "SKILL.md", work / "toolkit" / "SKILL.md")
    if (skill / "references").is_dir():
        shutil.copytree(skill / "references", work / "toolkit" / "references")
    task, key = globals()[job](random.Random(f"{job}-{seed}"), work, work / "toolkit")
    return " ".join((task, "\n\n" + SHARED + METHODS["ledger"], "Write answer.json in the folder you start in.")), key


def standing(led):
    """Each claim that stands, whether a fresh passing run backs it, and its text."""
    for row in led.connection.execute("SELECT id FROM claims ORDER BY created_at"):
        if led.claim_state(row["id"]) == "current":
            yield row["id"], led.grade(row["id"])["agents"] > 0, led.reads_as(row["id"]) + led.current_phrasing(row["id"])


def grade(job, work, key):
    """Return each check with True or False. A missing file fails its checks."""
    try:
        given = json.loads((work / "answer.json").read_text())
    except (OSError, ValueError):
        given = {}
    if isinstance(given.get("fell"), list):
        given["fell"] = sorted(map(str, given["fell"]))
    checks = {f"answer {name}": type(given.get(name)) is type(value) and given[name] == value
              for name, value in key["answer"].items()}
    if job == "pickup":
        return checks
    wanted = key.get("values", key["answer"])
    held, backed = [], set()
    with tempfile.TemporaryDirectory() as tmp:
        for name in (work / "handoff").glob("research.db*"):
            shutil.copy(name, tmp)
        try:
            led = Ledger.open(Path(tmp) / "research.db")
        except Exception:
            led = None
        if led is not None:
            # Files named by a proof sit beside the original folder, not the copy.
            led._path = work / "handoff" / "research.db"
            held = list(standing(led))
            backed = {name for name, proved, _ in held if proved}
            led.close()

    def has(text, value):
        return str(value) in "".join(c if c.isalnum() else " " for c in text).split()

    earlier = {*key.get("outdated", ()), *key.get("kept", ())}
    fresh = [row for row in held if row[0] not in earlier]
    for name, value in wanted.items():
        checks[f"saved {name}"] = any(has(text, value) for _, _, text in fresh)
        checks[f"proved {name}"] = any(proved and has(text, value) for _, proved, text in fresh)
    if job == "correct":
        checks["no outdated claim is backed"] = bool(held) and not backed & set(key["outdated"])
        checks["the others still are"] = bool(held) and set(key["kept"]) <= backed
    return checks


def run(output, skills, seeds, command, timeout, jobs=JOBS):
    rows = []
    for seed in seeds:
        for job in jobs:
            for name, skill in skills.items():
                place = output / f"{job}-{seed}" / name
                work = place / "workspace"
                text, key = prepare(work, job, seed, skill)
                result = run_session(command, work, place / "record", STAGE, text,
                                     Desk({}, 0), timeout)
                checks = grade(job, work, key)
                row = {"job": job, "seed": seed, "skill": name, "outcome": result["outcome"],
                       "seconds": result["seconds"], "right": sum(checks.values()), "of": len(checks),
                       "missed": [check for check, good in checks.items() if not good],
                       "telemetry": result["telemetry"], "allowance": result["allowance"]}
                rows.append(row)
                (output / "results.json").write_text(json.dumps(rows, indent=2))
                print(json.dumps({k: row[k] for k in ("job", "seed", "skill", "outcome", "seconds", "right", "of", "missed")}),
                      flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skill", action="append", required=True, metavar="NAME=DIR")
    parser.add_argument("--seed", action="append", type=int, required=True)
    parser.add_argument("--job", action="append", choices=JOBS)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    skills = {name: Path(place).resolve() for name, place in (item.split("=", 1) for item in args.skill)}
    args.output.mkdir(parents=True)
    run(args.output.resolve(), skills, args.seed, command, args.timeout, args.job or JOBS)


if __name__ == "__main__":
    main()
