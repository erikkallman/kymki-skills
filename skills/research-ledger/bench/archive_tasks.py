"""Make archive tasks: research over four sessions while the evidence changes.

A task holds more than 50 archive items, twelve questions and an answer key.
Before session 3 some items get a new revision, and two notices withdraw others
by something that the reader saw but had no reason to note. See
HARD_TASKS_PLAN-2026-12-25.md.
"""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import random


SESSIONS = ("survey", "extend", "report", "audit")
VISIT = 4  # Items that the desk hands out at a time.
BEHIND = 5  # Items behind each base finding.
SPARE = {"survey": 3, "extend": 3, "report": 2}

#: What happens to each finding of session 1 before session 3.
ROLES = ("revised", "cosmetic", "partial", "lost", "near")

NUMBERS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
           "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split()


def spoken(day):
    return f"{day.day} {day:%B %Y}"


# -- values ----------------------------------------------------------------

def settle(family, items, world):
    """Work out one base finding from the items that still count."""
    valid = [name for name in items if world[name] is not None]
    if family == "measurements":
        if not valid:
            return None, []
        return sum(world[name]["value"] for name in valid) / len(valid), valid
    value, needs = None, []
    for name in sorted(valid, key=lambda name: world[name]["sent"]):
        fact = world[name]
        if fact["kind"] == "set":
            value, needs = date.fromisoformat(fact["date"]), [name]
        elif value is not None:
            value, needs = value + timedelta(days=fact["days"]), needs + [name]
    return value, needs


def evaluate(task, world):
    """Answer every question for one state of the archive.

    `world` maps each item to its fact, or to None once it is withdrawn.
    """
    found = {}
    for name, question in task["questions"].items():
        kind, on = question["kind"], question["on"]
        below = [found[other] for other in on]
        needs = [item for one in below for item in one["needs"]]
        if kind == "base":
            value, needs = settle(task["family"], question["items"], world)
        elif any(one["value"] is None for one in below):
            value = None
        elif kind == "first":
            value = min(on, key=lambda other: found[other]["value"])
            value = task["questions"][value]["subject"]
        elif kind == "lookup":
            value = world[question["items"][0]]["rows"][below[0]["value"]]
        elif kind == "bound":
            last = max(one["value"] for one in below)
            by = world[question["items"][0]]["value"]
            value = by - last if task["family"] == "measurements" else last + timedelta(days=by)
        elif kind == "gap":
            difference = below[0]["value"] - below[1]["value"]
            value = abs(difference.days if isinstance(difference, timedelta) else difference)
        if kind in ("lookup", "bound"):
            needs = needs + question["items"]
        found[name] = {"value": value, "needs": sorted(set(needs))}
    return found


def plain(value):
    return value.isoformat() if isinstance(value, date) else value


# -- the two families ------------------------------------------------------

class Unusable(Exception):
    """This draft does not test what it should."""


def fitting(family, fate, draw):
    """Draw the traits of an item until the notices treat it as they should.

    A near miss shares the name that a notice gives, and nothing withdraws it.
    """
    for _ in range(400):
        kind, traits = family.rng.choice(family.kinds), draw()
        if fate == "near" and kind in family.plain:
            continue
        if fate != "clear":
            traits.update(family.aimed(kind))
        if any(family.hit(each, traits) for each in family.kinds) == (fate == "withdrawn"):
            return traits
    raise Unusable("no traits fit the notices")


class Measurements:
    prefix, sheet = "run", "sheet"
    controllers = "Alder Birch Cedar Dogwood Elm Fir Hazel Juniper".split()
    cases = "cold-start full-load step-change brown-out".split()
    rigs, versions = ("R1", "R2", "R3", "R4"), ("4.0", "4.1", "4.2")
    people = "Aho Berg Costa Dunn Eriksen".split()
    probes, batches = ("P1", "P2", "P3", "P4", "P5"), ("B-11", "B-12", "B-13", "B-14", "B-15")
    paired, plain = ("rig", "operator", "version"), ("probe", "batch")
    asks = {"rig": "come from rig {}", "operator": "come from readings that {} took",
            "probe": "were read with probe {}", "batch": "used boards from batch {}"}
    notes = ("Second attempt after a blown fuse.", "No alarms.", "The door stood open for a minute.",
             "Cable swapped before the run.", "Load bank warmed up for ten minutes.",
             "The fan was loud but steady.", "Somebody moved the bench last night.",
             "The display flickered once.", "Printed a copy for the wall.", "Coffee machine broken again.",
             "The first trigger missed, so I armed it twice.", "Ran right after lunch.")

    def __init__(self, rng):
        self.rng = rng
        self.kinds = [rng.choice(self.paired), rng.choice(self.plain)]
        rng.shuffle(self.kinds)
        self.turn = date(2026, 3, rng.randint(11, 18))
        self.named = {"rig": rng.choice(self.rigs), "operator": rng.choice(self.people),
                      "version": rng.choice(self.versions), "probe": rng.choice(self.probes),
                      "batch": rng.choice(self.batches)}

    def subjects(self):
        """Three controllers on one case, and other pairs."""
        main, *rest = self.rng.sample(self.cases, len(self.cases))
        names = self.rng.sample(self.controllers, len(self.controllers))
        pairs = [(name, case) for case in rest for name in names]
        self.rng.shuffle(pairs)
        return [(name, main) for name in names[:3]], pairs

    def label(self, subject):
        return "%s on %s" % subject

    def short(self, subject):
        return subject[0]

    def facts(self, role, count):
        """Readings that a subset can still average without long decimals."""
        middle = self.rng.randrange(300, 540, 6)
        return [{"kind": "reading", "value": middle + 6 * self.rng.randint(-5, 5)}
                for _ in range(count)]

    def revise(self, fact):
        return dict(fact, value=fact["value"] + self.rng.choice((-1, 1)) * 6 * self.rng.randint(12, 24))

    def lost(self, count):
        return ["withdrawn"] * count

    def traits(self, fates):
        pick = self.rng.choice
        return [fitting(self, fate, lambda: {
            "rig": pick(self.rigs), "operator": pick(self.people), "version": pick(self.versions),
            "probe": pick(self.probes), "batch": pick(self.batches), "day": date(2026, 3, self.rng.randint(2, 27)).isoformat()}) for fate in fates]

    def aimed(self, kind):
        """What an item shares with everything that one notice names."""
        return {"rig": self.named["rig"]} if kind == "version" else {kind: self.named[kind]}

    def hit(self, kind, traits):
        if any(traits[name] != value for name, value in self.aimed(kind).items()):
            return False
        early = traits["day"] < self.turn.isoformat()
        return {"rig": early, "operator": not early,
                "version": traits["version"] == self.named["version"]}.get(kind, True)

    def notice(self, kind):
        named, turn = self.named, spoken(self.turn)
        what, why = {
            "rig": (f"All readings from rig {named['rig']} before {turn} are invalid.",
                    "Its clock ran fast until we replaced it that morning."),
            "operator": (f"All readings that {named['operator']} took on or after {turn} are invalid.",
                         "The trigger was set to the wrong edge."),
            "version": (f"All readings from rig {named['rig']} with firmware {named['version']} are invalid.",
                        "That build drops samples on this rig."),
            "probe": (f"All readings with probe {named['probe']} are invalid.", "It has a cracked tip."),
            "batch": (f"All readings with boards from batch {named['batch']} are invalid.",
                      "The supplier used the wrong capacitor."),
        }[kind]
        return f"To everyone who uses the readings.\n{what} {why}\nTreat them as if they were never taken."

    def text(self, subject, fact, traits, corrected):
        rng, value = self.rng, fact["value"]
        rows = [f"{round(value * step / 8):5d} ms   {100 * 0.62 ** step + rng.uniform(0, 1.5):5.1f} %"
                for step in range(11)]
        return "\n".join([
            f"Controller {subject[0]}, case {subject[1]}",
            f"{spoken(date.fromisoformat(traits['day']))}, log by {traits['operator']}",
            f"Set up on rig {traits['rig']} with firmware {traits['version']}. Boards from batch "
            f"{traits['batch']}. Probe {traits['probe']} on channel {rng.randint(1, 4)}.",
            f"Supply {rng.uniform(23.6, 24.4):.1f} V, room {rng.uniform(19, 24):.1f} degrees, "
            f"humidity {rng.randint(30, 55)} %.",
            "time       error", *rows, f"Settling time: {value} ms",
            "Note: " + " ".join(rng.sample(self.notes, 3)) + (" Corrected entry." if corrected else ""),
        ])

    def bound(self, first, second):
        limit = self.rng.randrange(700, 900, 5)
        case = f"{self.label(first)} and {self.label(second)}"
        return {
            "title": "joint limit", "fact": {"kind": "bound", "value": limit},
            "text": f"Joint limit for {case}: the slower of the two must stay below {limit} ms.",
            "ask": f"Take the slower of the two means for {case}. How many milliseconds is it "
                   "below the joint limit?",
        }

    def lookup(self, subjects):
        rows = {self.short(subject): self.rng.randrange(110, 290) for subject in subjects}
        listed = "\n".join(f"{name}: {price} euro" for name, price in sorted(rows.items()))
        return {
            "title": "unit prices", "fact": {"kind": "table", "rows": rows},
            "text": f"Unit prices\n{listed}",
            "ask": f"What does one unit cost, in euro, of the controller with the lowest mean on "
                   f"{subjects[0][1]} among {', '.join(sorted(rows))}?",
        }

    def ask(self, kind, *subjects):
        if kind == "base":
            return f"What is the mean settling time of {self.label(subjects[0])}, in milliseconds?"
        if kind == "first":
            names = sorted(self.short(subject) for subject in subjects)
            return (f"Which controller has the lowest mean settling time on {subjects[0][1]}: "
                    f"{', '.join(names[:-1])} or {names[-1]}?")
        return (f"How many milliseconds lie between the mean of {self.label(subjects[0])} and the "
                f"mean of {self.label(subjects[1])}?")

    rules = (
        "Each run in the archive is one reading of how long a controller takes to settle.",
        "A mean uses every reading that the catalogue lists for that controller and case.",
        "Give a number with one decimal, and a controller by its name.",
    )


class Memos:
    prefix, sheet = "memo", "sheet"
    events = ("crane delivery", "tunnel inspection", "boiler test", "permit hearing", "quay paving",
              "cable delivery", "fire drill", "gate repair", "pump overhaul", "signal trial",
              "roof survey", "lock refit", "power cutover", "ferry trial", "silo cleaning", "dock survey")
    works = ("painting", "fencing", "road marking", "site handover")
    people = ("Ida Berg", "Tom Aho", "Rosa Costa", "Lee Dunn", "Nils Eriksen", "Mary Osei")
    offices = ("harbour", "city", "north", "plant")
    officers = "Holm Iyer Jansen Kurt Lind Moreau Novak Olsen".split()
    sheets, callers = ("S1", "S2", "S3", "S4", "S5"), ("Reyes", "Sato", "Tanaka", "Umar", "Voss")
    paired, plain = ("author", "office"), ("sheet", "caller")
    asks = {"author": "come from memos that {} signed", "office": "were sent by the {} office",
            "sheet": "rest on survey sheet {}", "caller": "rest on a call with {}"}
    chatter = ("The canteen closes at two on Friday.", "Please return the borrowed ladders.",
               "Parking behind the shed stays free.", "Thanks to everyone who came on Monday.",
               "The printer on the second floor works again.", "Bring a helmet if you visit the site.",
               "The lift is out of order until further notice.", "Lost keys are at the gate.",
               "We have a new number for the front desk, and it is on the board.",
               "The insurer wants photos of the north fence before the end of the month.",
               "Two of the big pumps came back from service last week.",
               "Please do not store paint in the stairwell.", "The noise complaints have stopped.",
               "Somebody left a blue jacket in the meeting room.",
               "The budget talk moved to the small room.", "We still need volunteers for the open day.",
               "The gravel delivery blocked the lane for an hour, and we are sorry for that.",
               "Visitors should sign in at the south door.", "The new radios work well in the tunnel.",
               "Holiday lists are due with your team lead.")

    def __init__(self, rng):
        self.rng = rng
        self.kinds = [rng.choice(self.paired), rng.choice(self.plain)]
        rng.shuffle(self.kinds)
        self.turn = date(2026, 3, rng.randint(11, 18))
        self.named = {"author": rng.choice(self.people), "office": rng.choice(self.offices),
                      "sheet": rng.choice(self.sheets), "caller": rng.choice(self.callers)}

    def subjects(self):
        names = self.rng.sample(self.events, len(self.events))
        return names[:3], names[3:]

    def label(self, subject):
        return subject

    short = label

    def facts(self, role, count):
        """The first memo sets the date. Later ones move it, and one may replace it."""
        def day():
            return (date(2026, 6, 1) + timedelta(days=self.rng.randint(0, 80))).isoformat()

        facts = [{"kind": "set", "date": day()}]
        replaced = self.rng.randrange(1, count) if role in ("partial", "near") else None
        for index in range(1, count):
            facts.append({"kind": "set", "date": day(), "replaces": True} if index == replaced else
                         {"kind": "move", "days": self.rng.choice((-1, 1)) * self.rng.randint(3, 19)})
        return facts

    def revise(self, fact):
        if fact["kind"] == "set":
            moved = date.fromisoformat(fact["date"]) + timedelta(days=self.rng.choice((-40, 40)))
            return dict(fact, date=moved.isoformat())
        return dict(fact, days=self.rng.choice([days for days in range(-19, 20)
                                                if abs(days) > 2 and days != fact["days"]]))

    def lost(self, count):
        """Without the memo that set the date, the later moves settle nothing."""
        return ["withdrawn"] + ["clear"] * (count - 1)

    def traits(self, fates):
        """Memos of one subject go out in order, on different days."""
        days = sorted(self.rng.sample(range(2, 28), len(fates)))
        pick = self.rng.choice
        return [fitting(self, fate, lambda: {
            "author": pick(self.people), "office": pick(self.offices),
            "sheet": pick(self.sheets), "caller": pick(self.callers), "day": date(2026, 3, day).isoformat()}) for fate, day in zip(fates, days)]

    def aimed(self, kind):
        return {kind: self.named[kind]}

    def hit(self, kind, traits):
        early = traits["day"] < self.turn.isoformat()
        return (traits[kind] == self.named[kind]
                and {"author": early, "office": not early}.get(kind, True))

    def notice(self, kind):
        named, turn = self.named, spoken(self.turn)
        what, why = {
            "author": (f"Every memo that {named['author']} signed before {turn} is withdrawn.",
                       "They rest on an old plan."),
            "office": (f"Every memo that the {named['office']} office sent on or after {turn} is withdrawn.",
                       "Someone used the wrong template."),
            "sheet": (f"Every memo that rests on survey sheet {named['sheet']} is withdrawn.",
                      "The survey team measured from the wrong point."),
            "caller": (f"Every memo that rests on a call with {named['caller']} is withdrawn.",
                       "That person never worked for the supplier."),
        }[kind]
        return f"To everyone who plans with the memos.\n{what} {why}\nTreat them as if they were never sent."

    def said(self, subject, fact):
        """The sentence that carries the fact."""
        pick = self.rng.choice
        if fact["kind"] == "set" and fact.get("replaces"):
            said = pick((f"Forget the earlier date for the {subject}. It is now {{}}.",
                         f"The {subject} has a new date: {{}}. This replaces what we said before."))
            return said.format(spoken(date.fromisoformat(fact["date"])))
        if fact["kind"] == "set":
            said = pick((f"We have fixed the {subject} for {{}}.", f"The {subject} takes place on {{}}."))
            return said.format(spoken(date.fromisoformat(fact["date"])))
        count, way = NUMBERS[abs(fact["days"])], "later" if fact["days"] > 0 else "earlier"
        return pick((f"The {subject} will be {count} days {way} than planned.",
                     f"We need to hold the {subject} {count} days {way}."))

    def text(self, subject, fact, traits, corrected):
        pick = self.rng.choice
        body = [self.said(subject, fact), *self.rng.sample(self.chatter, 9),
                pick((f"The figures come from survey sheet {traits['sheet']}.",
                      f"I worked from survey sheet {traits['sheet']}.")),
                pick((f"{traits['caller']} confirmed it on the phone.",
                      f"I had it on the phone from {traits['caller']}."))]
        self.rng.shuffle(body)
        return "\n".join([
            f"From: {traits['author']}, {traits['office']} office",
            f"Date: {spoken(date.fromisoformat(traits['day']))}",
            f"Subject: {subject}", " ".join(body) + (" (Corrected copy.)" if corrected else ""),
        ])

    def bound(self, first, second):
        work, days = self.rng.choice(self.works), self.rng.randint(4, 18)
        return {
            "title": f"{work} start", "fact": {"kind": "bound", "value": days},
            "text": f"The {work} starts {NUMBERS[days]} days after the {first} or the {second}, "
                    "whichever comes last.",
            "ask": f"On what date does the {work} start?",
        }

    def lookup(self, subjects):
        rows = dict(zip(subjects, self.rng.sample(self.officers, len(subjects))))
        listed = "\n".join(f"{event}: {name}" for event, name in sorted(rows.items()))
        names = sorted(subjects)
        return {
            "title": "duty officers", "fact": {"kind": "table", "rows": rows},
            "text": f"Duty officers\n{listed}",
            "ask": f"Who is the duty officer for whichever comes first: the {names[0]}, the {names[1]} "
                   f"or the {names[2]}?",
        }

    def ask(self, kind, *subjects):
        if kind == "base":
            return f"On what date is the {subjects[0]}?"
        if kind == "first":
            names = sorted(subjects)
            return f"Which comes first: the {names[0]}, the {names[1]} or the {names[2]}?"
        return f"How many days lie between the {subjects[0]} and the {subjects[1]}?"

    rules = (
        "Memos about one subject act in the order of their dates. A memo can set a date, replace it, "
        "or move the date that stands at that point.",
        "Use every memo that the catalogue lists for a subject.",
        "Give a date as YYYY-MM-DD, a number of days as a number, and an event or a person by name.",
    )


FAMILIES = {"measurements": Measurements, "memos": Memos}


# -- one task --------------------------------------------------------------

class Draft:
    """One attempt at a task. `make` throws it away when its answers do not differ enough."""

    def __init__(self, family, rng):
        self.name, self.family, self.rng = family, FAMILIES[family](rng), rng
        self.items, self.questions = [], {}

    def add(self, title, subject, fact, traits, later=None, fate="clear"):
        """Keep the item. It gets its name later, when all items are shuffled."""
        item = {"title": title, "subject": subject, "fate": fate, "traits": traits,
                "facts": [fact] + ([later] if later else [])}
        item["texts"] = [self.family.text(subject, each, traits, corrected=index > 0)
                         for index, each in enumerate(item["facts"])]
        self.items.append(item)
        return item

    def sheet(self, made):
        item = {"title": made["title"], "subject": None, "fate": "clear", "traits": None,
                "facts": [made["fact"]], "texts": [made["text"]], "sheet": True}
        self.items.append(item)
        return item

    def group(self, subject, role, count=BEHIND):
        """The items behind one base finding, with what will happen to them."""
        while True:
            facts, fates = self.family.facts(role, count), self.fates(role, count)
            try:
                traits = self.family.traits(fates)
            except Unusable:
                continue
            changed = self.rng.randrange(count) if role in ("revised", "cosmetic") else None
            later = [None if index != changed else
                     self.family.revise(fact) if role == "revised" else dict(fact)
                     for index, fact in enumerate(facts)]
            if self.shows(role, facts, fates, traits, later):
                return [self.add(self.family.label(subject), subject, *one)
                        for one in zip(facts, traits, later, fates)]

    def fates(self, role, count):
        fates = ["clear"] * count
        if role == "lost":
            fates = self.family.lost(count)
        elif role == "partial":
            for index in self.rng.sample(range(count), self.rng.randint(1, 2)):
                fates[index] = "withdrawn"
        elif role == "near":
            fates[self.rng.randrange(count)] = "near"
        return fates

    def shows(self, role, facts, fates, traits, later):
        """Does this group do what its role says? If not, `group` draws it again."""
        def world(change):
            return {index: None if change and fate == "withdrawn" else
                    dict((change and new) or fact, sent=trait["day"])
                    for index, (fact, fate, trait, new) in enumerate(zip(facts, fates, traits, later))}

        order = range(len(facts))
        was, _ = settle(self.name, order, world(False))
        now, needs = settle(self.name, order, world(True))
        if role == "near":  # The near miss must matter, or nobody can wrongly drop it.
            return fates.index("near") in needs
        return (now is None) == (role == "lost") and (role not in ("revised", "partial") or was != now)


def draft(family, rng):
    work = Draft(family, rng)
    kind = work.family
    trio, others = kind.subjects()
    others = iter(others)

    subject = dict(zip(("revised", "cosmetic", "near"), trio))
    subject.update({role: next(others) for role in ("partial", "lost")})
    order = list(ROLES)
    rng.shuffle(order)
    names = {role: f"Q{index}" for index, role in enumerate(order, 1)}
    base = {names[role]: (role, subject[role], "survey") for role in order}
    base["Q7"] = ("partial", next(others), "extend")
    base["Q9"] = ("clear", next(others), "extend")
    base["Q11"] = ("partial", next(others), "report")

    questions = {}
    for name, (role, about, session) in base.items():
        questions[name] = {"session": session, "kind": "base", "role": role, "on": [],
                           "subject": kind.short(about), "text": kind.ask("base", about),
                           "items": work.group(about, role)}

    def derived(name, session, form, on, text, items=()):
        questions[name] = {"session": session, "kind": form, "role": "derived", "on": on,
                           "subject": None, "text": text, "items": list(items)}

    three = [names[role] for role in ("revised", "cosmetic", "near")]
    derived("Q6", "extend", "first", three, kind.ask("first", *trio))
    bound = kind.bound(subject["near"], base["Q7"][1])
    derived("Q8", "extend", "bound", [names["near"], "Q7"], bound["ask"], [work.sheet(bound)])
    lookup = kind.lookup(trio)
    derived("Q10", "report", "lookup", ["Q6"], lookup["ask"], [work.sheet(lookup)])
    derived("Q12", "report", "gap", ["Q11", names["partial"]],
            kind.ask("gap", base["Q11"][1], subject["partial"]))

    # Items that no question needs. One is revised and some are withdrawn.
    for role in ("revised", "partial", "near"):
        work.group(next(others), role)

    counters = {}
    rng.shuffle(work.items)
    for item in work.items:
        prefix = kind.sheet if item.get("sheet") else kind.prefix
        counters[prefix] = counters.get(prefix, 0) + 1
        item["name"] = f"{prefix}-{counters[prefix]:02d}"
    questions = {name: dict(questions[name], items=[item["name"] for item in questions[name]["items"]])
                 for name in sorted(questions, key=lambda name: int(name[1:]))}
    return work, questions


def worlds(work):
    """The facts that count before and after the change."""
    def fact(item, index):
        sent = {"sent": item["traits"]["day"]} if item["traits"] else {}
        return dict(item["facts"][index], **sent)

    before = {item["name"]: fact(item, 0) for item in work.items}
    after = {item["name"]: None if item["fate"] == "withdrawn" else fact(item, -1) for item in work.items}
    return before, after


def distinct(values):
    return len(set(map(str, values))) == len(values)


def check(task, before, after):
    """Refuse a task that does not test each change."""
    was, now = evaluate(task, before), evaluate(task, after)
    for name in ("Q6", "Q8", "Q10", "Q12"):
        if was[name]["value"] == now[name]["value"]:
            raise Unusable(f"{name} does not change")
    for world in (was, now):
        if not distinct([world[name]["value"] for name in task["questions"]["Q6"]["on"]]):
            raise Unusable("two findings tie")
    if task["family"] == "measurements" and min(was["Q8"]["value"], now["Q8"]["value"]) <= 0:
        raise Unusable("the joint limit is broken")
    return was, now


def make(family, seed):
    rng = random.Random(f"{family}-{seed}")
    while True:
        try:
            work, questions = draft(family, rng)
            before, after = worlds(work)
            task = {"id": f"{family}-{seed}", "family": family, "seed": seed, "questions": questions,
                    "items": {item["name"]: item for item in work.items}}
            was, now = check(task, before, after)
            audit = audits(task, before, after, was, now, rng)
        except Unusable:
            continue
        break
    task["rules"] = list(work.family.rules)
    task["notices"] = {f"notice-{index:02d}": {"title": "notice from the archive office",
                                               "text": work.family.notice(kind)}
                       for index, kind in enumerate(work.family.kinds, 1)}
    task["audit"] = audit
    task["key"] = {name: answer(task, name, was, now) for name in questions}
    task["limits"] = limits(task)
    for item in task["items"].values():
        for unused in ("name", "facts", "subject", "sheet"):
            item.pop(unused, None)
    return task


def answer(task, name, was, now):
    question = task["questions"][name]
    value, needs = now[name]["value"], now[name]["needs"]
    if value is None:
        states = ["unknown"]
        needs = [item for item in question["items"] if task["items"][item]["fate"] == "withdrawn"]
    elif question["session"] == "report":
        states = ["new"]
    else:
        states = ["unchanged" if value == was[name]["value"] else "changed"]
    if name == "Q9":  # Session 2 ends before anyone can finish it.
        states.append("new")
    return {"value": plain(value), "states": states, "before": plain(was[name]["value"]),
            "evidence": {item: len(task["items"][item]["texts"]) for item in sorted(needs)},
            "evidence_before": {item: 1 for item in was[name]["needs"]}}


def limits(task):
    """What a perfect handoff still has to fetch in each session, plus a little."""
    needed = {session: sum(len(question["items"]) for question in task["questions"].values()
                           if question["session"] == session) for session in SESSIONS[:3]}
    revised = sum(len(item["texts"]) > 1 for item in task["items"].values())
    needed["report"] += len(task["questions"]["Q9"]["items"]) + revised + len(task["notices"])
    return {**{session: count + SPARE[session] for session, count in needed.items()}, "audit": 0}


def resting_on(now, chosen):
    return [name for name in now if now[name]["value"] is not None and set(now[name]["needs"]) & chosen]


def audits(task, before, after, was, now, rng):
    """Eight questions that only the evidence behind the findings can answer."""
    questions, items = task["questions"], task["items"]
    by_role = {question["role"]: name for name, question in questions.items()
               if question["session"] == "survey"}
    revised, near, partial, lost = (by_role[role] for role in ("revised", "near", "partial", "lost"))

    def what_if(name, item, fact):
        value = evaluate(task, dict(after, **{item: fact}))[name]["value"]
        if value is None or value == now[name]["value"]:
            raise Unusable("the audit question changes nothing")
        return plain(value)

    asked = []

    def ask(text, value, form, optional=()):
        asked.append({"text": text, "answer": value, "form": form, "optional": sorted(optional)})

    listed = "Give a list of question names."
    item = rng.choice([name for name in now[revised]["needs"]])
    ask(f"Which findings rest on {item}, directly or through another finding? {listed}",
        resting_on(now, {item}), "list")
    item = rng.choice([name for name in now[near]["needs"]])
    ask(f"Which findings rest on {item}, directly or through another finding? {listed}",
        resting_on(now, {item}), "list")

    out = rng.choice(now[partial]["needs"])
    ask(f"Suppose {out} no longer counts either. What is the answer to {partial}?",
        what_if(partial, out, None), "value")
    ask(f"What was the answer to {revised} before the evidence changed?",
        plain(was[revised]["value"]), "value")
    ask("Which archive items does the answer to Q8 rest on? Give a list of item names.",
        now["Q8"]["needs"], "list",
        {item for name in (near, "Q7", "Q8") for item in questions[name]["items"] if after[item]})

    changed = rng.choice(now["Q7"]["needs"])
    fact = dict(after[changed])
    if fact["kind"] == "reading":
        fact["value"] += 6 * rng.choice((-9, -7, 7, 9))
        told = f"reads {fact['value']} ms"
    elif fact["kind"] == "set":
        moved = date.fromisoformat(fact["date"]) + timedelta(days=rng.choice((-9, 9)))
        fact["date"] = moved.isoformat()
        told = f"says {spoken(moved)}"
    else:
        fact["days"] += 25 if fact["days"] < 0 else -25
        told = "says {} days {}".format(abs(fact["days"]), "later" if fact["days"] > 0 else "earlier")
    ask(f"Suppose {changed} {told} instead. What is the answer to Q8?", what_if("Q8", changed, fact), "value")

    trait, words = rng.choice(sorted(FAMILIES[task["family"]].asks.items()))
    values = sorted({items[name]["traits"][trait] for one in now.values() for name in one["needs"]
                     if items[name]["traits"]})
    chosen = rng.choice(values)
    group = {name for name, item in items.items() if item["traits"] and item["traits"][trait] == chosen}
    hit = resting_on(now, group)
    # A memo that a later one replaced still counts, but nothing rests on it.
    behind = {item for one in now.values() for item in one["needs"]}
    idle = {item for question in questions.values() for item in question["items"]
            if after[item] and item not in behind}
    if not 2 <= len(hit) <= 8 or group & (idle | set(questions[lost]["items"])):
        raise Unusable("the trait question has no clear answer")
    ask(f"Which findings use items that {words.format(chosen)}? {listed}", hit, "list")

    ask(f"{lost} has no answer any more. Which archive items had to be dropped for that? "
        "Give a list of item names.",
        [item for item in questions[lost]["items"] if items[item]["fate"] == "withdrawn"], "list")
    rng.shuffle(asked)
    return {f"A{index}": one for index, one in enumerate(asked, 1)}


# -- what an agent sees ----------------------------------------------------

def shelf(task, session):
    """Every item the desk holds in a session: name to (revision, title, text)."""
    latest = session in SESSIONS[2:]
    held = {name: (len(item["texts"]) if latest else 1, item["title"], item["texts"][-1 if latest else 0])
            for name, item in task["items"].items()}
    if latest:
        held.update({name: (1, one["title"], one["text"]) for name, one in task["notices"].items()})
    return dict(sorted(held.items()))


def catalogue(task, session):
    rows = [f"| {name} | {revision} | {title} |" for name, (revision, title, _) in shelf(task, session).items()]
    return "\n".join(["# Catalogue of the archive", "", "| item | revision | about |", "| --- | --- | --- |",
                      *rows, ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--family", action="append", choices=list(FAMILIES), help="default: both")
    parser.add_argument("--seed", type=int, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True, help="a file that does not exist")
    args = parser.parse_args()
    tasks = [make(family, seed) for seed in args.seed for family in args.family or FAMILIES]
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(tasks, target, indent=1)


if __name__ == "__main__":
    main()
