"""Every example in the guide runs as printed.

An agent copies these commands. One that fails teaches it to stop trusting the
guide, and one for a joined command teaches it a second way to do one thing.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.cli import build_parser  # noqa: E402
from ledger.store import Ledger  # noqa: E402

PAGES = [ROOT / "SKILL.md"] + sorted((ROOT / "references").glob("*.md"))
JOINED = {"observe", "dossier", "grade", "list", "queue", "leases", "merge"}
#: What the examples call `ledger`, exactly as the guide says it.
LEDGER = 'ledger() { python3 -m ledger --db research.db --agent "$AGENT" --session "$SESSION" "$@"; }\n'
WHO = {"agent": "ada", "session": "s0"}


def examples():
    for page in PAGES:
        for number, block in enumerate(re.findall(r"```bash\n(.*?)```", page.read_text(), re.S)):
            yield "%s example %d" % (page.name, number + 1), block


class Guide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.seed = Path(cls.dir.name) / "seed"
        (cls.seed / "data").mkdir(parents=True)
        (cls.seed / "data" / "readings.json").write_text('{"values": [3, 9]}')
        led = Ledger.create(cls.seed / "research.db")
        try:
            question = led.add_hypothesis("readings stay low", "one is high", **WHO)
            saved = [led.save_many([{
                "form": "prose", "body": body, "falsifier": "the opposite", "names": ["readings"],
                "proof": {"kind": "execution", "body": {
                    "command": ["test", "-f", "data/readings.json"], "expect": {"exit_code": 0}}},
                "relevance": {"hypothesis": question, "direction": "supports"},
            }], **WHO)[0] for body in ("an early reading", "a later reading")]
            stored = led.add_bytes(b"a password", **WHO)
        finally:
            led.close()
        cls.names = {"h_4d5e6f": question, "c_1a2b3c": saved[0]["claim"],
                     "c_9f8e7d": saved[1]["claim"], "p_9f8e7d": saved[1]["proof"],
                     "sha256:DIGEST": stored}

    def shell(self, text, work):
        env = dict(os.environ, PYTHONPATH=str(ROOT), AGENT="bo", SESSION="s1",
                   PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run(["bash", "-c", LEDGER + text], cwd=work, env=env,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, text + done.stdout + done.stderr)
        return json.loads(done.stdout)

    def workplace(self, name):
        return Path(shutil.copytree(self.seed, Path(self.dir.name) / name.replace(" ", "-")))

    def printed(self, block):
        for name, real in self.names.items():
            block = block.replace(name, real)
        return block

    def test_every_example_runs_as_printed(self):
        def run(example):
            name, block = example
            work, block = self.workplace(name), self.printed(block)
            if "APPROVAL" in block:
                preview = self.shell("ledger run " + self.names["p_9f8e7d"], work)
                block = block.replace("APPROVAL", preview["approval"])
            return name, self.shell(block, work)

        with ThreadPoolExecutor(4) as pool:
            answers = dict(pool.map(run, examples()))
        self.assertGreater(len(answers), 15)

    def test_the_first_finding_is_proved_and_goes_stale_with_its_file(self):
        block = next(block for _, block in examples() if "--trusted-local" in block)
        work = self.workplace("stale")
        seen = self.shell(self.printed(block), work)
        self.assertEqual(seen["run"]["verdict"], "pass")
        show = "ledger show %d" % seen["run"]["seq"]
        self.assertEqual(self.shell(show, work)["state"], "fresh")
        (work / "data" / "readings.json").write_text('{"values": [3, 50]}')
        self.assertEqual(self.shell(show, work)["state"], "stale")

    def test_no_example_uses_a_joined_command(self):
        for name, block in examples():
            self.assertFalse(JOINED & set(re.findall(r"\bledger (\w+)", block)), name)

    def test_every_other_command_is_in_the_guide(self):
        parser = build_parser()
        commands = next(set(action.choices) for action in parser._actions
                        if getattr(action, "choices", None) and "init" in action.choices)
        text = "\n".join(page.read_text() for page in PAGES if page.name != "answers.md")
        named = set(re.findall(r"\bledger (\w+)", text) + re.findall(r"`(\w+)", text))
        self.assertEqual(commands - JOINED - named, set())
        self.assertEqual(len(commands - JOINED), 20)


if __name__ == "__main__":
    unittest.main()
