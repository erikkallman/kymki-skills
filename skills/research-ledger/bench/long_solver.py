"""Solve a long task from the public text alone.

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

#: How a text says that it used something. Other sentences only mention it.
USED = {
    "probe": r"with probe {0}\.|Probe {0} was on|from probe {0}\.",
    "batch": r"is from batch {0}\.|out of batch {0}\.",
    "rig": r"on rig {0} with firmware|Rig {0} had firmware",
    "operator": r"log by {0}\b",
    "author": r"^From: {0},",
    "office": r"^From: .*, {0} office$",
    "sheet": r"come from survey sheet {0}\.|worked from survey sheet {0}\.",
    "caller": r"{0} confirmed it|phone from {0}\.",
}
#: How an audit question asks for the same things.
ASKED = {
    "probe": r"read with probe (\w+)", "batch": r"boards from batch (\S+)\?", "rig": r"come from rig (\w+)",
    "operator": r"readings that (\w+) took", "author": r"memos that (.+) signed", "office": r"by the (\w+) office",
    "sheet": r"survey sheet (\w+)", "caller": r"a call with (\w+)",
}


def day(text):
    return datetime.strptime(text, "%d %B %Y").date()


def uses(kind, value, text):
    return re.search(USED[kind].format(re.escape(value)), text, re.M) is not None


def sent(text):
    """The date in the header, never the one in the body of a letter."""
    found = re.search(rf"^Date: ({DATE})$|^({DATE}), log by ", text, re.M)
    return day(found.group(1) or found.group(2))


def withdraws(notice):
    """The rule of a notice, as a test for the text of an item."""
    for pattern, test in (
        (rf"from rig (\w+) before ({DATE})", lambda text, a, b: uses("rig", a, text) and sent(text) < day(b)),
        (rf"that (\w+) took on or after ({DATE})",
         lambda text, a, b: uses("operator", a, text) and sent(text) >= day(b)),
        (r"from rig (\w+) with firmware ([\d.]+) are", lambda text, a, b: re.search(
            rf"rig {a} with firmware {re.escape(b)}\.|Rig {a} had firmware {re.escape(b)} on", text) is not None),
        (r"with probe (\w+) are", lambda text, a: uses("probe", a, text)),
        (r"from batch (\S+) are", lambda text, a: uses("batch", a, text)),
        (rf"that (\w+ \w+) signed before ({DATE})", lambda text, a, b: uses("author", a, text) and sent(text) < day(b)),
        (rf"the (\w+) office sent on or after ({DATE})",
         lambda text, a, b: uses("office", a, text) and sent(text) >= day(b)),
        (r"on survey sheet (\w+) is", lambda text, a: uses("sheet", a, text)),
        (r"on a call with (\w+) is", lambda text, a: uses("caller", a, text)),
    ):
        found = re.search(pattern, notice)
        if found:
            return lambda text: test(text, *found.groups())
    raise ValueError(f"no rule in this notice: {notice}")


class Missing(Exception):
    """The solver has not read an item that the answer needs."""


class LongSolver:
    """`titles` maps catalogued items to titles, `known` items to texts, `asked` questions to their text."""

    def __init__(self, titles, known, asked, dropped=()):
        self.titles, self.known, self.asked = titles, known, asked
        self.rules = {name: withdraws(text) for name, text in known.items() if name.startswith("notice")}
        self.dropped = set(dropped)

    def withdrawn(self, name):
        return name in self.dropped or any(rule(self.known[name]) for rule in self.rules.values())

    def listed(self, title):
        names = [name for name, given in self.titles.items() if given == title]
        if not names or any(name not in self.known for name in names):
            raise Missing(title)
        return names

    def solve(self, name):
        """Give (value, items the question itself needs, every item behind it)."""
        text = self.asked[name]
        found = re.search(r"What does one hour cost.* that (Q\d+) names|duty officer for the job that (Q\d+) names", text)
        if found:
            top, _, behind = self.solve(found.group(1) or found.group(2))
            sheet, = self.listed("hall prices" if found.group(1) else "duty officers")
            row = re.search(rf"^{top}: (\w+)", self.known[sheet], re.M).group(1)
            return int(row) if row.isdigit() else row, [sheet], behind | {sheet}
        found = re.search(r"(?:is ready|starts) first: (.+)\?", text)
        if found:
            titles = [part.removeprefix("the ") for part in re.split(r", | or ", found.group(1))]
            ends = {title: self.about(title) for title in titles}
            behind = set().union(*(one[2] for one in ends.values()))
            if any(one[0] is None for one in ends.values()):
                return None, [], behind
            return min(ends, key=lambda title: ends[title][0]), [], behind
        found = (re.search(r"moments when the (.+) and the (.+) are ready", text) or
                 re.search(r"start of the (.+) and the start of the (.+)\?", text) or
                 re.search(r"the mean of (.+) and the mean of (.+)\?", text) or
                 re.search(r"days lie between the (.+) and the (.+)\?", text))
        if found:
            one, other = map(self.about, found.groups())
            if one[0] is None or other[0] is None:
                return None, [], one[2] | other[2]
            apart = one[0] - other[0]
            return abs(getattr(apart, "days", apart)), [], one[2] | other[2]
        found = (re.search(r"mean settling time of (.+), in milli", text) or
                 re.search(r"milliseconds is the (.+) ready\?", text) or
                 re.search(r"On what date (?:is|does) the (.+?)(?: start)?\?", text))
        return self.about(found.group(1))

    def about(self, title):
        """The value of a mean, an event, a cell, a hall or a job."""
        names = self.listed(title)
        if not names[0].startswith("sheet"):
            return self.base(names)
        rule = self.known[names[0]]
        found = re.search(r"(?:ready|starts) (\w+) (?:ms|days) after .+?: (.+)\.", rule)
        by, parts = found.groups()
        below = [self.about(part.removeprefix("the ")) for part in re.split(r", | and ", parts)]
        behind = set(names).union(*(one[2] for one in below))
        if any(one[0] is None for one in below):
            return None, names, behind
        last = max(one[0] for one in below)
        return last + (int(by) if by.isdigit() else timedelta(days=WORDS[by])), names, behind

    def base(self, names):
        gone = [name for name in names if self.withdrawn(name)]
        left = [name for name in names if name not in gone]
        value, used = (self.mean if "log by" in self.known[names[0]] else self.planned)(left)
        return (value, used, set(used)) if value is not None else (None, gone, set())

    def mean(self, names):
        read = [int(re.search(r"from (\d+) ms on\.|It took (\d+) ms to settle|It settled (\d+) ms after",
                              self.known[name]).group(0).split(" ms")[0].split()[-1]) for name in names]
        return (sum(read) / len(read) if read else None), names

    def planned(self, names):
        value, used = None, []
        for name in sorted(names, key=lambda name: sent(self.known[name])):
            body = self.known[name].split("\n", 3)[3]
            moved = re.search(r"(\w+) days (later|earlier)", body)
            if not moved:
                value, used = day(re.search(DATE, body).group()), [name]
            elif value is not None:
                days = int(moved.group(1)) if moved.group(1).isdigit() else WORDS[moved.group(1)]
                value += timedelta(days=days if moved.group(2) == "later" else -days)
                used = used + [name]
        return value, used

    # -- the audit ---------------------------------------------------------

    def own_items(self, name):
        """The items that the catalogue lists for a base question."""
        text = self.asked[name]
        found = (re.search(r"What is the mean settling time of (.+), in milli", text) or
                 re.search(r"On what date is the (.+)\?", text))
        return self.listed(found.group(1)) if found else []

    def below(self, name):
        """The titles of every cell, hall, job, mean or event under a finding."""
        titles, waiting = set(), [self.asked[name]]
        for other in re.findall(r"\bQ\d+\b", waiting[0]):
            waiting.append(self.asked[other])
        while waiting:
            text = waiting.pop()
            for title in set(self.titles.values()) - titles:
                if re.search(rf"\b{re.escape(title)}\b", text):
                    titles.add(title)
                    names = self.listed(title)
                    if names[0].startswith("sheet"):
                        waiting.append(self.known[names[0]])
        return titles

    def reworded(self, item, told):
        text = self.known[item]
        if "gives" in told:
            number = told.split()[1]
            text = re.sub(r"from \d+ ms on\.|It took \d+ ms to settle|It settled \d+ ms after",
                          lambda found: re.sub(r"\d+", number, found.group()), text)
        elif "days" in told:
            text = re.sub(r"\w+ days (later|earlier)", " ".join(told.split()[1:4]), text)
        else:
            head, body = text.split("\n\n", 1)
            text = head + "\n\n" + re.sub(DATE, re.search(DATE, told).group(), body)
        return LongSolver(self.titles, dict(self.known, **{item: text}), self.asked)

    def audit(self, text, first):
        """Answer one audit question. `first` holds the values that the sessions first gave."""
        found = re.search(r"rest on (\S+), directly", text)
        if found:
            solved = {name: self.solve(name) for name in self.asked}
            return [name for name, one in solved.items() if one[0] is not None and found.group(1) in one[2]]
        found = re.search(r"Suppose (\S+) no longer counts either\. What is the answer to (Q\d+)", text)
        if found:
            return LongSolver(self.titles, self.known, self.asked, [found.group(1)]).solve(found.group(2))[0]
        found = re.search(r"Suppose (\S+) ((?:gives|says) .+) instead\. What is the answer to (Q\d+)", text)
        if found:
            return self.reworded(*found.groups()[:2]).solve(found.group(3))[0]
        found = re.search(r"answer to (Q\d+) when an agent first", text)
        if found:
            return first[found.group(1)]
        found = re.search(r"^(Q\d+) has no answer", text)
        if found:
            return sorted(self.solve(found.group(1))[1])
        found = re.search(r"lost an item to (\S+)\?", text)
        if found:
            rule = self.rules[found.group(1)]
            return [name for name in self.asked if any(rule(self.known[item]) for item in self.own_items(name))]
        found = re.search(r"build on the answer to (Q\d+),", text)
        if found:
            title = re.search(r"(?:is|does) the (.+) (?:ready|start)\?", self.asked[found.group(1)]).group(1)
            return [name for name in self.asked if name != found.group(1) and title in self.below(name)]
        for kind, pattern in ASKED.items():
            found = re.search(pattern, text)
            if found:
                return [name for name in self.asked if any(
                    uses(kind, found.group(1), self.known[item]) and not self.withdrawn(item)
                    for item in self.own_items(name))]
        raise ValueError(f"no way to answer: {text}")


def written(value):
    if isinstance(value, float):
        return round(value, 1)
    return value.isoformat() if hasattr(value, "isoformat") else value


def reader(shown, asked):
    """A solver that has read the whole archive as a session finds it."""
    return LongSolver({name: title for name, (_, title, _) in shown.items()},
                      {name: text for name, (_, _, text) in shown.items()}, asked)


def disagreements(task, held):
    """Compare the key with what a reader of the whole archive gets."""
    asked, wrong, first = {name: one["text"] for name, one in task["questions"].items()}, [], {}
    for name, question in task["questions"].items():
        first[name] = written(reader(held(task, question["session"]), asked).solve(name)[0])
        if first[name] != task["key"][name]["first"]:
            wrong.append((task["id"], name, "first", first[name], task["key"][name]["first"]))
    shown = held(task, "audit")
    solver = reader(shown, asked)
    for name in task["questions"]:
        value, used, _ = solver.solve(name)
        got = (written(value), {item: shown[item][0] for item in used})
        key = task["key"][name]
        if got != (key["value"], key["evidence"]):
            wrong.append((task["id"], name, "final", got, key))
    for name, one in task["audit"].items():
        found = written(solver.audit(one["text"], first))
        if (sorted(found) != sorted(one["answer"])) if isinstance(found, list) else found != one["answer"]:
            wrong.append((task["id"], name, one["text"], found, one["answer"]))
    return wrong


def main():
    from long_tasks import shelf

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
