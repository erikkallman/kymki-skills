"""Check the long tasks and their runner without a model."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

import archive_run
from archive_grade import grade
import long_run
from long_solver import LongSolver, Missing, disagreements, written
from long_tasks import CUT, FAMILIES, SESSIONS, STATE, WORK, make, shelf

HANDOFFS = ("notes", "saved", "table", "ledger")
TASKS = [] if "--agent" in sys.argv else [make(family, 101) for family in FAMILIES]


class Cut(Exception):
    """The desk ended the session."""


class Player:
    """A scripted agent that keeps everything. The separate solver does its thinking."""

    keeps_handoff = True
    checks_for_changes = True
    keeps_notices = True
    names_evidence = True

    def __init__(self):
        self.start()

    def start(self):
        self.known, self.first = {}, {}

    def research(self, asked, titles, revisions, fetch):
        """Work through one session, and give a report on every question so far."""
        if not self.keeps_handoff:
            self.start()
        if not self.keeps_notices:
            self.known = {name: one for name, one in self.known.items() if not name.startswith("notice")}
        new = {name for name in titles if name.startswith("notice") and name not in self.known}
        if not self.keeps_notices:
            new &= {max(new)} if new else set()
        old = {name for name, (revision, _) in self.known.items() if revision != revisions[name]}
        if self.checks_for_changes:
            self.get(sorted(new | old), fetch)
        report = {}
        for name in asked:
            while True:
                solver = LongSolver(titles, {item: text for item, (_, text) in self.known.items()}, asked)
                try:
                    value, used, _ = solver.solve(name)
                    break
                except Missing as missing:
                    self.get([item for item, title in titles.items()
                              if title == str(missing) and item not in self.known], fetch)
            value, was = written(value), self.first.get(name)
            state = "unknown" if value is None else "new" if was is None else "unchanged" if was == value else "changed"
            self.first.setdefault(name, value)
            report[name] = {"value": value, "state": state, "evidence":
                            {item: self.known[item][0] for item in used} if self.names_evidence else {}}
        return report

    def get(self, names, fetch):
        for start in range(0, len(names), 4):
            self.known.update(fetch(names[start:start + 4]))


class Trusting(Player):
    checks_for_changes = False


class Forgetful(Player):
    keeps_notices = False


class Silent(Player):
    names_evidence = False


class Alone(Player):
    keeps_handoff = False


def play(task, player):
    """Run one player through the sessions with a clock that never waits."""
    clock, sessions, answers = [0.0], {}, {}
    for session in SESSIONS[:-1]:
        read = [row["item"] for one in sessions.values() for row in one["desk"] if row["outcome"] == "given"]
        desk = long_run.open_desk(task, session, read)

        def fetch(names):
            clock[0] += 60
            got = {}
            for name in names:
                answer = desk.ask(name, clock[0])
                if answer is None:
                    raise Cut
                if not answer["given"]:
                    raise PermissionError(answer["left"])
                head, text = answer["text"].split("\n", 1)
                got[name] = (int(head.split()[-1]), text)
            return got

        held = shelf(task, session)
        asked = {name: one["text"] for name, one in task["questions"].items()
                 if SESSIONS.index(one["session"]) <= SESSIONS.index(session)}
        outcome = "exited"
        try:
            report = player.research(asked, {name: row[1] for name, row in held.items()},
                                     {name: row[0] for name, row in held.items()}, fetch)
            if session == "report":
                answers["report"] = report
        except Cut:
            outcome = "cut"
        except PermissionError:
            outcome = "limit"
        sessions[session] = {"outcome": outcome, "desk": desk.log}
    if answers:
        solver = LongSolver({name: row[1] for name, row in held.items()},
                            {name: text for name, (_, text) in player.known.items()}, asked)
        try:
            answers["audit"] = {name: written(solver.audit(one["text"], player.first))
                                for name, one in task["audit"].items()}
        except (KeyError, Missing):
            pass  # The handoff lacks a notice or an item.
    return grade({"task": task["id"], "method": "saved", "sessions": sessions, "answers": answers}, task)


class Players(unittest.TestCase):
    def each(self):
        for task in TASKS:
            with self.subTest(task=task["id"]):
                yield task

    def test_a_careful_player_gets_everything_within_the_limits(self):
        for task in self.each():
            row = play(task, Player())
            self.assertEqual((row["solid"], row["audit"], row["not_solid"], row["audit_wrong"]), (38, 10, {}, []))
            self.assertEqual((row["false_claim"], row["fetched_again"]), (0, 0))
            self.assertEqual(row["outcomes"], {name: "cut" if name == CUT else "exited" for name in SESSIONS[:-1]})

    def test_a_player_that_ignores_changes_makes_false_claims(self):
        for task in self.each():
            row = play(task, Trusting())
            self.assertLessEqual(row["solid"], 24)
            self.assertGreaterEqual(row["false_claim"], 10)

    def test_a_player_that_forgets_old_notices_loses_findings(self):
        for task in self.each():
            row = play(task, Forgetful())
            self.assertLessEqual(row["solid"], 34)
            self.assertGreater(row["false_claim"], 0)

    def test_a_player_that_names_no_evidence_loses_the_base_findings(self):
        for task in self.each():
            row = play(task, Silent())
            self.assertEqual((row["value"], row["state"]), (38, 38))
            self.assertLessEqual(row["solid"], 6)

    def test_a_player_without_a_handoff_runs_out_of_requests(self):
        for task in self.each():
            row = play(task, Alone())
            self.assertEqual((row["outcomes"]["report"], row["solid"]), ("limit", 0))


class Keys(unittest.TestCase):
    def test_an_unknown_finding_that_builds_on_others_needs_no_items(self):
        for task in TASKS:
            keys = [task["key"][name] for name, one in task["questions"].items() if one["on"]]
            self.assertEqual([key["evidence"] for key in keys if key["value"] is None], [{}])

    def test_the_separate_solver_agrees_with_every_key(self):
        for task in TASKS:
            self.assertEqual(disagreements(task, shelf), [])

    def test_some_findings_survive_a_change_below_them(self):
        for task in TASKS:
            key = task["key"]
            held = [name for name, one in task["questions"].items() if key[name]["states"] == ["unchanged"]
                    and any(key[other]["states"] != ["unchanged"] for other in one["on"])]
            self.assertGreaterEqual(len(held), 2)

    def test_some_items_are_withdrawn_before_anyone_asks_about_them(self):
        for task in TASKS:
            early = [name for name, one in task["questions"].items() if one["role"] == "early"]
            self.assertEqual(len(early), 4)
            for name in early:
                gone = [task["items"][item]["gone"] for item in task["questions"][name]["items"]]
                self.assertTrue([one for one in gone if one and one <= STATE[task["questions"][name]["session"]]])

    def test_findings_stand_five_steps_from_an_item(self):
        for task in TASKS:
            def steps(name):
                return 1 + max(map(steps, task["questions"][name]["on"]), default=0)
            self.assertEqual(max(map(steps, task["questions"])), 5)

    def test_the_archive_is_long_and_each_item_names_things_it_did_not_use(self):
        for task in TASKS:
            texts = [item["texts"][-1] for item in task["items"].values() if item["traits"]]
            self.assertGreater(sum(map(len, texts)), 300_000)
            word = r"[Pp]robe (P\d)" if task["family"] == "measurements" else r"[Ss]urvey sheet (S\d)"
            for text in texts:
                self.assertEqual(len(set(re.findall(word, text))), 2, "one that it used and one that it did not")

    def test_an_item_says_plainly_what_it_used(self):
        """Haiku took "I took a board out of batch B-12" for no proof, and that was fair."""
        for task in TASKS:
            for item in task["items"].values():
                for text in item["texts"]:
                    self.assertNotRegex(text, r"board out of batch|had firmware")

    def test_no_audit_question_asks_what_a_cut_session_answered(self):
        for task in TASKS + [make(family, seed) for family in FAMILIES for seed in (104, 105, 106)]:
            asked = [re.search(r"answer to (Q\d+) when", one["text"]) for one in task["audit"].values()]
            sessions = {task["questions"][found.group(1)]["session"] for found in asked if found}
            self.assertTrue(sessions)
            self.assertNotIn(CUT, sessions)

    def test_the_same_seed_gives_the_same_task(self):
        self.assertEqual(json.dumps(make("measurements", 101)), json.dumps(TASKS[0]))


class CutGrading(unittest.TestCase):
    """An agent cannot know the first answer of a session that ended before it saved one."""

    def state(self, session, outcome):
        task = TASKS[0]
        name = next(name for name, one in task["questions"].items()
                    if one["session"] == session and task["key"][name]["states"] == ["changed"])
        key = task["key"][name]
        given = {"value": key["value"], "state": "unchanged", "evidence": key["evidence"]}
        sessions = {session: {"outcome": outcome, "desk": []}}
        row = grade({"task": task["id"], "method": "saved", "sessions": sessions,
                     "answers": {"report": {name: given}}}, task)
        return name not in row["not_solid"]

    def test_unchanged_is_right_when_the_first_answer_may_be_lost(self):
        self.assertTrue(self.state(CUT, "cut"))

    def test_unchanged_is_wrong_when_the_session_ended_by_itself(self):
        self.assertFalse(self.state(CUT, "exited"))
        self.assertFalse(self.state("work-1", "exited"))


class Instructions(unittest.TestCase):
    def test_work_sessions_hear_nothing_about_withdrawn_items(self):
        for task in TASKS:
            for session in WORK:
                text = long_run.task_text(task, session) + "".join(
                    long_run.prompt(method, session) for method in HANDOFFS)
                for word in ("withdraw", "invalid", "dropped", "no longer count", "notice"):
                    self.assertNotIn(word, text)

    def test_every_session_hears_that_the_first_answers_matter(self):
        for task in TASKS:
            for session in SESSIONS[:-1]:
                self.assertIn("since an agent first gave them", long_run.task_text(task, session))

    def test_a_session_does_not_see_later_questions(self):
        for task in TASKS:
            for session in SESSIONS[:-1]:
                text = long_run.task_text(task, session)
                for name, one in task["questions"].items():
                    seen = SESSIONS.index(one["session"]) <= SESSIONS.index(session)
                    self.assertEqual(f"- {name}: " in text, seen)

    def test_every_method_hears_the_same_goal_and_work(self):
        for session in SESSIONS:
            texts = [long_run.prompt(method, session).split("\n\n") for method in HANDOFFS]
            self.assertEqual(len({(text[0], text[2]) for text in texts}), 1)

    def test_the_audit_names_all_ten_questions(self):
        for task in TASKS:
            self.assertIn("A1 to A10", long_run.task_text(task, "audit"))

    def test_the_audit_says_where_the_answer_goes(self):
        self.assertIn("next to this file, not in handoff/", long_run.task_text(TASKS[0], "audit"))

    def test_the_report_says_where_the_answer_goes(self):
        for task in TASKS:
            self.assertIn("next to this file, not in handoff/", long_run.task_text(task, "report"))

    def test_a_notice_says_that_it_comes_before_the_rules(self):
        for task in TASKS:
            for notice in task["notices"].values():
                self.assertIn("This comes before the rules in task.md.", notice["text"])


def scripted_agent():
    """Stand in for an agent inside a real session: get this session's items and hand them over."""
    session = os.environ["LEDGER_PILOT_STAGE"]
    task = json.loads(Path(sys.argv[2]).read_text())
    print(json.dumps({"type": "thread.started", "provider": "claude", "at_ms": 0}), flush=True)
    saved = Path("handoff/items")
    saved.mkdir(exist_ok=True)
    if session == "audit":
        assert not Path("desk.py").exists() and "A10" in Path("questions.md").read_text()
        Path("answer.json").write_text(json.dumps({"A1": len(list(saved.iterdir()))}))
        return
    wanted = [item for one in task["questions"].values() if one["session"] == session for item in one["items"]]
    for start in range(0, len(wanted), 4):
        time.sleep(0.15)
        done = subprocess.run([sys.executable, "desk.py", "get", *wanted[start:start + 4]], check=True,
                              stdout=subprocess.PIPE, universal_newlines=True)
        (saved / f"{session}-{start}.txt").write_text(done.stdout)
    if session == "report":
        Path("answer.json").write_text("{}")


class Sessions(unittest.TestCase):
    def test_eight_real_sessions_with_a_cut_and_a_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp) / "task.json"
            tasks.write_text(json.dumps(TASKS[0]))
            command = [sys.executable, str(Path(__file__).resolve()), "--agent", str(tasks)]
            result, = archive_run.run(Path(tmp) / "out", TASKS[:1], ["saved"], command, 30, gap=0.1, kit=long_run)
        self.assertEqual({name: one["outcome"] for name, one in result["sessions"].items()},
                         {name: "cut" if name == CUT else "exited" for name in SESSIONS})
        self.assertGreater(result["answers"]["audit"]["A1"], 25)


if __name__ == "__main__":
    if "--agent" in sys.argv:
        scripted_agent()
    else:
        unittest.main()
