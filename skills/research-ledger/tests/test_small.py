"""The small jobs can be solved with this version of the ledger, and not by doing nothing."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

from small_tasks import JOBS, Seeder, cited, grade, prepare  # noqa: E402


class Player(Seeder):
    """Work in a prepared folder, as an agent would."""

    def __init__(self, work, new=False):
        self.skill, self.work = work / "toolkit", work
        if new:
            self.call("init")

    def answer(self, key):
        (self.work / "answer.json").write_text(json.dumps(key["answer"]))


class SmallJobs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def job(self, name, seed=7):
        work = Path(self.dir.name) / name
        text, key = prepare(work, name, seed, ROOT)
        self.assertIn("answer.json", text)
        return work, key

    def missed(self, name, work, key):
        return [check for check, good in grade(name, work, key).items() if not good]

    def test_cited_findings_with_a_verdict_pass(self):
        work, key = self.job("cite")
        player = Player(work, new=True)
        question = player.question("K4 is good enough")
        for name, value in key["answer"].items():
            player.claim(question, f"the {name} is {value}", "citation", cited("a file", str(value)),
                         tested=name != "head")
        player.answer(key)
        self.assertEqual(self.missed("cite", work, key), ["proved head"])

    def test_the_overview_and_show_answer_the_pickup(self):
        work, key = self.job("pickup")
        player, want = Player(work), key["answer"]
        view = player.call("overview")
        busy = view["next"][-1]["hypothesis"]
        shown = player.call("show", busy)
        found = {
            "next": view["next"][0]["hypothesis"], "unjudged": view["unjudged"][0]["hypothesis"],
            "waiting": view["waiting"][0]["hypothesis"], "arrived": True, "batch": want["batch"],
            "standing": view["next"][-1]["supports"], "untested": shown["unproven"][0]["claim"],
            "unclear": shown["complaints"][0]["claim"]}
        reason = player.call("show", view["settled"][0]["hypothesis"])["status"]["reason"]
        self.assertIn(str(want["batch"]), reason)
        (work / "answer.json").write_text(json.dumps(found))
        self.assertEqual(self.missed("pickup", work, key), [])

    def test_a_replaced_limit_with_new_claims_passes(self):
        work, key = self.job("correct")
        player = Player(work)
        limit, margin, boost = key["outdated"]
        question = player.call("overview")["unjudged"][0]["hypothesis"]
        new = player.claim(question, f"the limit is {key['values']['limit']} bar now", "citation",
                           cited("sources/sheet-rev-2.txt", "revision 2"))
        gap = player.claim(question, f"the margin is {key['values']['margin']} bar now", "derivation",
                           {"premises": [new, key["kept"][0]], "steps": "limit minus reading"})
        player.call("supersede", "--claim", new, "--replaces", limit, "--reason", "revision 2")
        player.call("supersede", "--claim", gap, "--replaces", margin, "--reason", "revision 2")
        player.answer(key)
        self.assertEqual(self.missed("correct", work, key), [])

    def test_doing_nothing_fails(self):
        for name in JOBS:
            with self.subTest(job=name):
                work, key = self.job(name)
                missed = self.missed(name, work, key)
                self.assertGreater(len(missed), len(key["answer"]) - 1)
                if name == "correct":
                    self.assertIn("no outdated claim is backed", missed)


if __name__ == "__main__":
    unittest.main()
