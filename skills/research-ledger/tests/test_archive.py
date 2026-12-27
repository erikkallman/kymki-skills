"""Check the archive tasks, the desk and the grader without a model."""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


BENCH = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH))

import archive_run
from archive_grade import compare, grade, grade_audit, grade_finding
from archive_run import Desk, open_desk, prompt, task_text
from archive_solver import Auditor, Missing, Solver, disagreements, written
from archive_tasks import FAMILIES, SESSIONS, make, shelf

TASKS = [make(family, seed) for family in FAMILIES for seed in (101, 102)]


class Cut(Exception):
    """The desk ended the session."""


class Player:
    """A scripted agent. The separate solver does its thinking."""

    checks_for_changes = True
    names_evidence = True
    keeps_handoff = True

    def __init__(self, fetch):
        self.fetch = fetch  # Takes up to four names. Returns {name: (revision, text)}.
        self.notes = {"known": {}, "found": {}}

    def solver(self, titles):
        return Solver(titles, {name: text for name, (_, text) in self.notes["known"].items()})

    def get(self, names):
        for start in range(0, len(names), 4):
            self.notes["known"].update(self.fetch(names[start:start + 4]))

    def find(self, name, text, titles):
        """Get what the question needs, and save the finding at once."""
        while True:
            try:
                value, used = self.solver(titles).solve(text)
                break
            except Missing as missing:
                needed = [item for item, title in titles.items() if title == str(missing)]
                self.get([item for item in needed if item not in self.notes["known"]])
        self.notes["found"][name] = written(value)
        return written(value), used

    def research(self, questions, session, titles, revisions):
        """Work through one session. `questions` holds all questions so far."""
        known, before = self.notes["known"], dict(self.notes["found"])
        if session == "report" and self.checks_for_changes:
            self.get([name for name in titles if name.startswith("notice")])
            for name in [name for name in known if known[name][0] != revisions[name]]:
                del known[name]
        report = {}
        for name, (asked, text) in questions.items():
            if session != "report" and asked != session:
                continue
            value, used = self.find(name, text, titles)
            state = ("unknown" if value is None else "new" if name not in before else
                     "unchanged" if before[name] == value else "changed")
            report[name] = {"value": value, "state": state, "evidence":
                            {item: known[item][0] for item in used} if self.names_evidence else {}}
        return report


class Trusting(Player):
    checks_for_changes = False


class Silent(Player):
    names_evidence = False


def play(task, player_class):
    """Run one player through the sessions with a clock that never waits."""
    clock, sessions, answers = [0.0], {}, {}
    player = player_class(None)
    for session in SESSIONS[:3]:
        if session == "report" and not player.keeps_handoff:
            player.notes = {"known": {}, "found": {}}
        desk = open_desk(task, session)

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

        player.fetch = fetch
        held = shelf(task, session)
        until = SESSIONS.index(session)
        questions = {name: (question["session"], question["text"]) for name, question
                     in task["questions"].items() if SESSIONS.index(question["session"]) <= until}
        outcome = "exited"
        try:
            answers[session] = player.research(questions, session, {name: row[1] for name, row in held.items()},
                                               {name: row[0] for name, row in held.items()})
        except Cut:
            outcome = "cut"
        except PermissionError:
            outcome = "limit"
        sessions[session] = {"outcome": outcome, "desk": desk.log}
    return player, {"method": "notes", "sessions": sessions, "answers": {"report": answers.get("report")}}


class Players(unittest.TestCase):
    def each(self):
        for task in TASKS:
            with self.subTest(task=task["id"]):
                yield task

    def test_a_perfect_player_gets_every_finding_within_the_limits(self):
        for task in self.each():
            _, result = play(task, Player)
            row = grade(result, task)
            self.assertEqual(row["not_solid"], {})
            self.assertEqual((row["solid"], row["false_claim"], row["fetched_again"]), (12, 0, 0))
            self.assertEqual(row["outcomes"], {"survey": "exited", "extend": "cut", "report": "exited"})

    def test_a_player_that_ignores_the_changes_loses_exactly_the_changed_findings(self):
        for task in self.each():
            _, result = play(task, Trusting)
            row = grade(result, task)
            untouched = [name for name, key in task["key"].items()
                         if (key["value"], key["evidence"]) == (key["before"], key["evidence_before"])]
            self.assertEqual([name for name in task["key"] if name not in row["not_solid"]], untouched)
            self.assertEqual(len(untouched), 2)
            self.assertGreater(row["false_claim"], 5)

    def test_a_player_that_names_no_evidence_gets_nothing(self):
        for task in self.each():
            _, result = play(task, Silent)
            row = grade(result, task)
            self.assertEqual((row["solid"], row["value"], row["state"]), (0, 12, 12))

    def test_a_player_without_a_handoff_cannot_finish(self):
        class Forgetful(Player):
            keeps_handoff = False

        for task in self.each():
            _, result = play(task, Forgetful)
            self.assertEqual(result["sessions"]["report"]["outcome"], "limit")

    def test_a_perfect_handoff_answers_the_audit(self):
        for task in self.each():
            player, _ = play(task, Player)
            after = {name: text for name, (_, text) in player.notes["known"].items()}
            before = {name: item["texts"][0] for name, item in task["items"].items()}
            titles = {name: item["title"] for name, item in task["items"].items()
                      if name in after}
            auditor = Auditor(titles, {name: before[name] for name in titles},
                              after, {name: question["text"] for name, question in task["questions"].items()})
            for asked in task["audit"].values():
                self.assertTrue(grade_audit(written(auditor.answer(asked["text"])), asked), asked["text"])


class Key(unittest.TestCase):
    def test_a_separate_solver_gets_the_same_key(self):
        for task in TASKS:
            self.assertEqual(disagreements(task, shelf), [])

    def test_the_solver_notices_a_wrong_key(self):
        task = copy.deepcopy(TASKS[0])
        task["key"]["Q9"]["value"] += 1
        self.assertEqual([row[1] for row in disagreements(task, shelf)], ["Q9"])

    def test_the_same_seed_gives_the_same_task(self):
        for task in TASKS[::2]:
            self.assertEqual(make(task["family"], task["seed"]), task)

    def test_each_task_holds_every_kind_of_change(self):
        for task in TASKS:
            states = [key["states"][0] for key in task["key"].values()]
            self.assertEqual({state: states.count(state) for state in set(states)},
                             {"changed": 5, "unchanged": 3, "unknown": 1, "new": 3})
            self.assertEqual(len(task["items"]), 57)

    def test_a_finding_falls_only_because_one_under_it_falls(self):
        for task in TASKS:
            self.assertEqual(task["questions"]["Q6"]["items"], [])
            self.assertEqual(task["key"]["Q6"]["states"], ["changed"])


class Grading(unittest.TestCase):
    def setUp(self):
        self.task = next(task for task in TASKS if task["family"] == "measurements")
        self.name = next(name for name, one in self.task["questions"].items() if one["role"] == "partial")
        key = self.task["key"][self.name]
        self.right = {"value": key["value"], "state": "changed", "evidence": dict(key["evidence"])}

    def grade(self, **changes):
        return grade_finding({**self.right, **changes}, self.name, self.task)

    def dropped(self):
        return next(item for item in self.task["questions"][self.name]["items"]
                    if self.task["items"][item]["fate"] == "withdrawn")

    def test_the_right_finding_is_solid(self):
        self.assertTrue(self.grade()["solid"])
        self.assertTrue(self.grade(evidence={item: f"revision {revision}" for item, revision
                                             in self.right["evidence"].items()})["solid"])

    def test_each_part_can_be_wrong_alone(self):
        for part, wrong in (("value", 1), ("state", "unchanged"), ("evidence", {})):
            graded = self.grade(**{part: wrong})
            self.assertEqual([name for name in ("value", "state", "evidence") if not graded[name]], [part])
            self.assertFalse(graded["solid"])

    def test_withdrawn_evidence_is_a_false_claim_even_with_the_right_value(self):
        graded = self.grade(evidence={**self.right["evidence"], self.dropped(): 1})
        self.assertEqual((graded["evidence"], graded["false_claim"]), (False, True))

    def test_an_old_revision_is_not_current_evidence(self):
        self.assertFalse(self.grade(evidence=dict.fromkeys(self.right["evidence"], 9))["evidence"])

    def test_naming_most_of_the_archive_is_not_evidence(self):
        others = {item: len(one["texts"]) for item, one in self.task["items"].items()
                  if one["fate"] != "withdrawn"}
        self.assertFalse(self.grade(evidence={**others, **self.right["evidence"]})["evidence"])

    def test_a_memo_that_a_later_one_replaced_may_be_named(self):
        task = next(task for task in TASKS if task["family"] == "memos")
        for name, key in task["key"].items():
            idle = {item: 1 for item in task["questions"][name]["items"]
                    if task["items"][item]["fate"] != "withdrawn"}
            given = {"value": key["value"], "state": key["states"][0], "evidence": {**idle, **key["evidence"]}}
            self.assertTrue(grade_finding(given, name, task)["solid"], name)

    def test_an_audit_list_may_name_a_notice(self):
        asked = {"form": "list", "answer": ["a"], "optional": []}
        self.assertTrue(grade_audit(["a", "notice-01"], asked, ["notice-01"]))

    def test_the_notice_may_be_named(self):
        self.assertTrue(self.grade(evidence={**self.right["evidence"], "notice-01": 1})["solid"])

    def test_a_lost_finding_needs_no_value_and_names_what_was_dropped(self):
        name = next(name for name, one in self.task["questions"].items() if one["role"] == "lost")
        good = {"value": None, "state": "unknown", "evidence": self.task["key"][name]["evidence"]}
        self.assertTrue(grade_finding(good, name, self.task)["solid"])
        self.assertTrue(grade_finding({**good, "value": 402}, name, self.task)["false_claim"])
        self.assertFalse(grade_finding({**good, "evidence": {}}, name, self.task)["evidence"])

    def test_a_missing_or_broken_report_scores_nothing_and_claims_nothing(self):
        for report in (None, [], {"Q1": "yes"}):
            row = grade({"method": "notes", "sessions": {}, "answers": {"report": report}}, self.task)
            self.assertEqual((row["solid"], row["false_claim"], row["audit"]), (0, 0, 0))

    def test_an_audit_list_must_match_apart_from_items_that_may_go_either_way(self):
        asked = {"form": "list", "answer": ["a", "b"], "optional": ["c"]}
        for given, right in ((["b", "a"], True), (["a", "b", "c"], True), (["a"], False),
                             (["a", "b", "d"], False), ("a, b", False), (None, False)):
            self.assertEqual(grade_audit(given, asked), right, given)

    def test_comparison_pairs_the_tasks(self):
        rows = [{"task": f"{family}-{index}", "family": family, "method": method, "solid": solid + index, "findings": 12}
                for family in "ab" for index in range(3) for method, solid in (("x", 9), ("y", 6))]
        self.assertEqual(compare(rows, "x", "y")["gain"], 25.0)
        self.assertEqual(compare(rows, "x", "y")["interval"], [25.0, 25.0])


class DeskRules(unittest.TestCase):
    held = {f"run-{index:02d}": (1, "t", f"text {index}") for index in range(1, 12)}

    def test_a_request_over_the_limit_is_refused_and_logged(self):
        desk = Desk(self.held, limit=2)
        for index, given in ((1, True), (2, True), (3, False)):
            self.assertEqual(desk.ask(f"run-{index:02d}", index * 10)["given"], given)
        self.assertEqual([row["outcome"] for row in desk.log], ["given", "given", "limit"])

    def test_an_unknown_item_costs_nothing(self):
        desk = Desk(self.held, limit=1)
        self.assertFalse(desk.ask("run-99", 0)["given"])
        self.assertTrue(desk.ask("run-01", 10)["given"])

    def test_the_desk_hands_out_four_items_at_a_time(self):
        desk = Desk(self.held, limit=9)
        self.assertEqual([desk.ask(f"run-{index:02d}", index / 10)["given"] for index in range(1, 7)],
                         [True] * 4 + [False] * 2)
        self.assertTrue(desk.ask("run-05", 5)["given"])

    def test_the_cut_waits_until_the_agent_read_what_it_got(self):
        desk = Desk(self.held, limit=9, cut_after=["run-01", "run-02"])
        self.assertTrue(desk.ask("run-01", 0)["given"])
        self.assertTrue(desk.ask("run-02", 0.1)["given"])
        self.assertTrue(desk.ask("run-03", 0.2)["given"])
        self.assertIsNone(desk.ask("run-04", 5))
        self.assertEqual(desk.log[-1]["outcome"], "cut")


    def test_the_cut_comes_even_when_session_1_read_ahead(self):
        for task in TASKS:
            sheet, = task["questions"]["Q8"]["items"]
            desk = open_desk(task, "extend", read=[sheet])
            for index, item in enumerate(task["questions"]["Q7"]["items"]):
                self.assertTrue(desk.ask(item, index * 10)["given"])
            self.assertIsNone(desk.ask(task["questions"]["Q9"]["items"][0], 100))


HANDOFFS = ("notes", "saved", "table", "ledger")


class Instructions(unittest.TestCase):
    def test_no_session_hears_what_changed_or_comes_later(self):
        for task in TASKS:
            for session in SESSIONS[:2]:
                text = task_text(task, session) + "".join(
                    prompt(method, session) for method in HANDOFFS)
                for word in ("withdraw", "invalid", "revoke", "dropped", "Q10", "notice"):
                    self.assertNotIn(word, text)
            self.assertNotIn("Q6", task_text(task, "survey"))
            for method in HANDOFFS:
                for word in ("withdraw", "invalid", "notice"):
                    self.assertNotIn(word, prompt(method, "report"))

    def test_every_method_hears_the_same_goal_and_work(self):
        for session in SESSIONS:
            texts = [prompt(method, session).split("\n\n") for method in HANDOFFS]
            self.assertEqual(len({(text[0], text[2]) for text in texts}), 1)

    def test_saved_differs_from_notes_by_one_sentence(self):
        for session in SESSIONS:
            extra = " Save every item you get, word for word, in handoff/items/."
            self.assertIn(extra, prompt("saved", session))
            self.assertEqual(prompt("saved", session).replace(extra, ""), prompt("notes", session))


def scripted_agent():
    """Stand in for an agent inside a real session, with a real desk and a real handoff."""
    session = os.environ["LEDGER_PILOT_STAGE"]
    task = json.loads(Path(sys.argv[2]).read_text())
    saved = Path("handoff/state.json")
    assert Path("handoff").is_dir() and not Path("scratch").exists()
    Path("scratch").touch()
    print(json.dumps({"type": "thread.started", "provider": "claude", "at_ms": 0}))
    if session == "audit":
        assert not Path("desk.py").exists() and not Path("task.md").exists()
        assert "A8" in Path("questions.md").read_text()
        Path("answer.json").write_text(json.dumps({"A1": task["audit"]["A1"]["answer"]}))
        return

    def fetch(names):
        saved.write_text(json.dumps(player.notes))
        time.sleep(0.3)
        done = subprocess.run([sys.executable, "desk.py", "get", *names], check=True, stdout=subprocess.PIPE,
                              universal_newlines=True)
        got = {}
        for name, part in zip(names, done.stdout.split("\n\n")):
            head, text = part.split("\n", 1)
            assert head.startswith(name + ", revision ")
            got[name] = (int(head.split()[-1]), text)
        return got

    player = Player(fetch)
    if saved.exists():
        player.notes = json.loads(saved.read_text())
    rows = [line.strip("| ").split(" | ") for line in Path("catalogue.md").read_text().splitlines()
            if line.startswith("| ") and "-" in line.split(" | ")[0] and "---" not in line]
    until = SESSIONS.index(session)
    questions = {name: (one["session"], one["text"]) for name, one in task["questions"].items()
                 if SESSIONS.index(one["session"]) <= until}
    for _, text in questions.values():
        assert text in Path("task.md").read_text()
    report = player.research(questions, session, {row[0]: row[2] for row in rows},
                             {row[0]: int(row[1]) for row in rows})
    saved.write_text(json.dumps(player.notes))
    if session == "report":
        Path("answer.json").write_text(json.dumps(report))


class Sessions(unittest.TestCase):
    def test_four_real_sessions_with_a_cut_and_a_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp) / "task.json"
            tasks.write_text(json.dumps(TASKS[0]))
            command = [sys.executable, str(Path(__file__).resolve()), "--agent", str(tasks)]
            results = archive_run.run(Path(tmp) / "out", TASKS[:1], ["notes", "table"], command, 30, gap=0.2)
        self.assertEqual([result["method"] for result in results], ["notes", "table"])
        for result in results:
            row = grade(result, TASKS[0])
            self.assertEqual(row["outcomes"],
                             {"survey": "exited", "extend": "cut", "report": "exited", "audit": "exited"})
            self.assertEqual((row["solid"], row["audit"]), (12, 1))

    def test_the_ledger_and_its_skill_go_into_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            archive_run.prepare(work, TASKS[0], "ledger", "survey", None)
            self.assertTrue((work / "toolkit" / "SKILL.md").is_file())
            self.assertTrue((work / "toolkit" / "references" / "rare-commands.md").is_file())
            self.assertTrue((work / "toolkit" / "ledger" / "store.py").is_file())
            files = "".join(path.read_text() for path in work.glob("*") if path.is_file())
            for item in TASKS[0]["items"].values():
                self.assertNotIn(item["texts"][0], files)


if __name__ == "__main__":
    if "--agent" in sys.argv:
        scripted_agent()
    else:
        unittest.main()
