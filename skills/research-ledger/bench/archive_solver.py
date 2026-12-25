"""Solve an archive task from the public text alone.

This shares no code with the generator, so an error in the answer key shows up
as a disagreement. The scripted players in the tests use it as their brain.
"""

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re


WORDS = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split())}
DATE = r"\d{1,2} [A-Z][a-z]+ \d{4}"


def day(text):
    return datetime.strptime(text, "%d %B %Y").date()


def split_names(text):
    return [name.removeprefix("the ") for name in re.split(r", | or ", text)]


class Missing(Exception):
    """The solver has not read an item that the answer needs."""


class Solver:
    """`titles` maps every catalogued item to its title, `known` maps items to texts."""

    def __init__(self, titles, known):
        self.titles, self.known = titles, known
        rules = [self.read_notice(text) for name, text in known.items() if name.startswith("notice")]
        self.withdrawn = lambda item: any(rule(item) for rule in rules)

    def read_notice(self, text):
        for pattern, test in (
            (rf"from rig (\w+) before ({DATE})", lambda item, a, b: self.has(item, a) and self.sent(item) < day(b)),
            (rf"that (\w+) took on or after ({DATE})",
             lambda item, a, b: f"log by {a}\n" in item and self.sent(item) >= day(b)),
            (r"from rig (\w+) with firmware ([\d.]+) are",
             lambda item, a, b: f"rig {a} with firmware {b}." in item),
            (r"with probe (\w+) are", lambda item, a: f"Probe {a} on" in item),
            (r"from batch (\S+) are", lambda item, a: f"batch {a}." in item),
            (rf"that (\w+ \w+) signed before ({DATE})",
             lambda item, a, b: f"From: {a}," in item and self.sent(item) < day(b)),
            (rf"the (\w+) office sent on or after ({DATE})",
             lambda item, a, b: f", {a} office" in item and self.sent(item) >= day(b)),
            (r"on survey sheet (\w+) is", lambda item, a: f"survey sheet {a}." in item),
            (r"on a call with (\w+) is", lambda item, a: self.has(item, a)),
        ):
            found = re.search(pattern, text)
            if found:
                return lambda item: test(item, *found.groups())
        raise ValueError(f"no rule in this notice: {text}")

    @staticmethod
    def has(text, word):
        return re.search(rf"\b{word}\b", text) is not None

    @staticmethod
    def sent(text):
        """The date in the header, never the one in the body of a memo."""
        found = re.search(rf"^Date: ({DATE})$|^({DATE}), log by ", text, re.MULTILINE)
        return day(found.group(1) or found.group(2))

    def behind(self, title):
        names = [name for name, given in self.titles.items() if given == title]
        absent = [name for name in names if name not in self.known]
        if absent or not names:
            raise Missing(title)
        return names

    def base(self, title):
        names = self.behind(title)
        gone = [name for name in names if self.withdrawn(self.known[name])]
        left = [name for name in names if name not in gone]
        value, used = self.mean(left) if " on " in title else self.planned(left)
        return (value, used) if value is not None else (None, gone)

    def mean(self, names):
        read = [int(re.search(r"Settling time: (\d+) ms", self.known[name]).group(1)) for name in names]
        return (sum(read) / len(read) if read else None), names

    def planned(self, names):
        value, used = None, []
        for name in sorted(names, key=lambda name: self.sent(self.known[name])):
            body = self.known[name].split("\n", 3)[3]
            moved = re.search(r"(\w+) days (later|earlier)", body)
            if moved:
                if value is not None:
                    days = WORDS[moved.group(1)] * (1 if moved.group(2) == "later" else -1)
                    value, used = value + timedelta(days=days), used + [name]
            else:
                value, used = day(re.search(DATE, body).group()), [name]
        return value, used

    def least(self, titles):
        found = [(self.base(title), title) for title in titles]
        used = [name for (_, names), _ in found for name in names]
        return min(found, key=lambda one: one[0][0])[1], used

    def sheet(self, title):
        name, = self.behind(title)
        return name, self.known[name]

    def solve(self, text):
        """Answer one question with (value, items used). An unsettled one has no value."""
        found = (re.search(r"What is the mean settling time of (.+), in milliseconds", text) or
                 re.search(r"On what date is the (.+)\?", text))
        if found:
            return self.base(found.group(1))

        found = re.search(r"lowest mean settling time on ([\w-]+): (.+)\?", text)
        if found:
            title, used = self.least([f"{name} on {found.group(1)}" for name in split_names(found.group(2))])
            return title.split(" on ")[0], used
        found = re.search(r"Which comes first: (.+)\?", text)
        if found:
            return self.least(split_names(found.group(1)))

        found = re.search(r"lowest mean on ([\w-]+) among (.+)\?", text)
        if found:
            title, used = self.least([f"{name} on {found.group(1)}" for name in split_names(found.group(2))])
            name, prices = self.sheet("unit prices")
            return int(re.search(rf"^{title.split(' on ')[0]}: (\d+)", prices, re.M).group(1)), used + [name]
        found = re.search(r"duty officer for whichever comes first: (.+)\?", text)
        if found:
            title, used = self.least(split_names(found.group(1)))
            name, officers = self.sheet("duty officers")
            return re.search(rf"^{title}: (\w+)", officers, re.M).group(1), used + [name]

        found = re.search(r"two means for (.+) and (.+)\. How", text)
        if found:
            first, second = map(self.base, found.groups())
            name, limit = self.sheet("joint limit")
            bound = int(re.search(r"below (\d+) ms", limit).group(1))
            return bound - max(first[0], second[0]), first[1] + second[1] + [name]
        found = re.search(r"does the (.+ start)\?", text)
        if found:
            name, rule = self.sheet(found.group(1))
            days, one, other = re.search(r"starts (\w+) days after the (.+) or the (.+), whichever", rule).groups()
            first, second = self.base(one), self.base(other)
            return max(first[0], second[0]) + timedelta(days=WORDS[days]), first[1] + second[1] + [name]

        found = (re.search(r"between the mean of (.+) and the mean of (.+)\?", text) or
                 re.search(r"between the (.+) and the (.+)\?", text))
        first, second = map(self.base, found.groups())
        apart = first[0] - second[0]
        return abs(getattr(apart, "days", apart)), first[1] + second[1]


class Auditor:
    """Answer the audit questions from the public text before and after the change."""

    def __init__(self, titles, before, after, questions):
        self.titles, self.after, self.questions = titles, after, questions
        self.was = Solver(titles, before)
        self.now = Solver(titles, after)
        self.found = {name: self.now.solve(text) for name, text in questions.items()}

    def resting_on(self, test):
        return [name for name, (value, used) in self.found.items()
                if value is not None and any(test(self.after[item]) for item in used)]

    def without(self, item, name):
        solver = Solver(self.titles, self.after)
        solver.withdrawn = lambda text: self.now.withdrawn(text) or text == self.after[item]
        return solver.solve(self.questions[name])[0]

    def reworded(self, item, told, name):
        old = self.after[item]
        body = (re.sub(r"Settling time: \d+", "Settling time: " + told.split()[1], old) if "reads" in told else
                re.sub(r"\w+ days (later|earlier)", self.spell(told), old) if "days" in told else
                old[:old.index("Subject")] + re.sub(DATE, told[5:], old[old.index("Subject"):]))
        return Solver(self.titles, dict(self.after, **{item: body})).solve(self.questions[name])[0]

    @staticmethod
    def spell(told):
        count, way = re.search(r"(\d+) days (\w+)", told).groups()
        WORDS.setdefault(f"n{count}", int(count))  # The change can be longer than any spelled number.
        return f"n{count} days {way}"

    def answer(self, text):
        found = re.search(r"rest on (\S+), directly", text)
        if found:
            return self.resting_on(lambda item: item == self.after[found.group(1)])
        found = re.search(r"Suppose (\S+) no longer counts either\. What is the answer to (Q\d+)", text)
        if found:
            return self.without(*found.groups())
        found = re.search(r"Suppose (\S+) ((?:reads|says) .+) instead\. What is the answer to (Q\d+)", text)
        if found:
            return self.reworded(*found.groups())
        found = re.search(r"What was the answer to (Q\d+) before", text)
        if found:
            return self.was.solve(self.questions[found.group(1)])[0]
        found = re.search(r"does the answer to (Q\d+) rest on|^(Q\d+) has no answer", text)
        if found:
            return sorted(self.found[found.group(1) or found.group(2)][1])
        for pattern, sign in ((r"come from rig (\w+)", "rig {} with"), (r"readings that (\w+) took", "log by {}\n"),
                              (r"with probe (\w+)", "Probe {} on"), (r"from batch (\S+)\?", "batch {}."),
                              (r"memos that (.+) signed", "From: {},"), (r"by the (\w+) office", ", {} office"),
                              (r"survey sheet (\w+)", "survey sheet {}."), (r"a call with (\w+)", "{}")):
            found = re.search(pattern, text)
            if found:
                return self.resting_on(lambda item: sign.format(found.group(1)) in item)


def written(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def disagreements(task, held):
    """Compare the key with what a reader of the whole archive gets, now and before."""
    wrong = []
    for session, value_at, evidence_at in (("survey", "before", "evidence_before"), ("audit", "value", "evidence")):
        shown = held(task, session)
        solver = Solver({name: title for name, (_, title, _) in shown.items()},
                        {name: text for name, (_, _, text) in shown.items()})
        for name, question in task["questions"].items():
            value, used = solver.solve(question["text"])
            key = task["key"][name]
            evidence = {item: shown[item][0] for item in used}
            if (written(value), evidence) != (key[value_at], key[evidence_at]):
                wrong.append((task["id"], name, session, written(value), key[value_at]))
    before, after = held(task, "survey"), held(task, "audit")
    auditor = Auditor({name: title for name, (_, title, _) in after.items()},
                      {name: text for name, (_, _, text) in before.items()},
                      {name: text for name, (_, _, text) in after.items()},
                      {name: question["text"] for name, question in task["questions"].items()})
    for name, asked in task["audit"].items():
        found = written(auditor.answer(asked["text"]))
        if (sorted(found) != sorted(asked["answer"])) if isinstance(found, list) else found != asked["answer"]:
            wrong.append((task["id"], name, "audit", found, asked["answer"]))
    return wrong


def main():
    from archive_tasks import shelf

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", type=Path)
    args = parser.parse_args()
    tasks = json.loads(args.tasks.read_text(encoding="utf-8"))
    wrong = [row for task in tasks for row in disagreements(task, shelf)]
    for row in wrong:
        print(*row)
    print(f"{len(tasks)} tasks, {len(wrong)} disagreements")
    return bool(wrong)


if __name__ == "__main__":
    raise SystemExit(main())
