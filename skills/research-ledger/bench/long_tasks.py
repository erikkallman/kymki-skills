"""Make long tasks: research over eight sessions with too much evidence to read again.

A task holds about 150 archive items of about 3 KB, 38 questions and an answer
key. The archive changes three times. Findings build on other findings, up to
five steps from an item. See LONG_TASKS_PLAN-2026-12-25.md.
"""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import random

from archive_tasks import Measurements, Memos, NUMBERS, Unusable, settle, spoken


WORK = tuple(f"work-{number}" for number in range(1, 7))
SESSIONS = (*WORK, "report", "audit")
CUT = "work-4"  # This session ends without warning.
#: How often the archive has changed when a session starts.
STATE = dict(zip(SESSIONS, (0, 0, 1, 1, 2, 2, 3, 3)))
LAST = 3
#: Only the notice says this. A rule in task.md would tell every agent that items can be withdrawn.
FIRST_RULE = "This comes before the rules in task.md."
BEHIND = 5  # Items behind each base finding.
SPARE = 4  # Requests in each session beyond what a perfect handoff needs.

#: What happens to the 24 base findings. `early` items are withdrawn before anyone asks.
ROLES = (("lost",) * 2 + ("revised",) * 6 + ("cosmetic",) * 2 + ("late",) * 6 + ("early",) * 4
         + ("near",) * 2 + ("clear",) * 2)


# -- filler ----------------------------------------------------------------

THINGS = ("ladder", "pump", "heater", "trolley", "label printer", "compressor", "water tank", "tool chest",
          "extension lead", "fan", "whiteboard", "hand scanner", "floor lamp", "torque wrench", "first aid box")
PLACES = ("north shed", "canteen", "stairwell", "meeting room", "loading bay", "paint store", "gatehouse",
          "archive cellar", "bike shelter", "server room", "boiler room", "second floor", "visitor entrance")
NAMES = ("Quinn", "Rune", "Selma", "Tilda", "Ulf", "Vera", "Wim", "Ylva", "Zeno", "Pia", "Otto", "Nora")
FILLER = (
    "The {thing} in the {place} needs a new cable before the end of the month.",
    "{name} asked who keeps the key to the {place}, and nobody could say.",
    "We moved the {thing} to the {place}, so please look there first.",
    "The {thing} makes a scraping noise, and {name} will look at it when there is time.",
    "Please leave the {place} as you found it, even if you only stay for a minute.",
    "{name} and {other} swapped shifts, and the list on the board is right again.",
    "The order for a second {thing} is with {name}, but the supplier has not answered yet.",
    "Nobody has used the {thing} in the {place} since the spring, so we may give it away.",
    "There is soup in the {place} for anyone who stays late.",
    "The light in the {place} still flickers, although {name} changed the tube.",
    "I found a blue jacket next to the {thing}, and it now hangs in the {place}.",
    "The insurer wants photos of the {place}, and {name} has offered to take them.",
    "If you borrow the {thing}, write your name on the sheet by the door.",
    "{name} thinks that the {thing} is too heavy for one person, and I agree.",
    "The cleaners skip the {place} this week because the floor is being sealed.",
    "We still need two volunteers to clear out the {place}.",
    "The radio in the {place} only works when the {thing} is switched off.",
    "Thanks to {name} for sweeping the {place} without being asked.",
    "Somebody parked the {thing} in front of the {place} again, and it blocked the lane.",
    "{name} is on leave, so send questions about the {thing} to {other}.",
    "The coffee machine in the {place} is broken, and the one by the {thing} is slow.",
    "The door of the {place} sticks when it rains, so push hard.",
)


def filler(rng, count):
    """Sentences that say nothing about any question."""
    told = []
    for _ in range(count):
        name, other = rng.sample(NAMES, 2)
        told.append(rng.choice(FILLER).format(thing=rng.choice(THINGS), place=rng.choice(PLACES),
                                              name=name, other=other))
    return told


def another(rng, names, used):
    """A name that the item did not use, so that no item contradicts itself."""
    return rng.choice([name for name in names if name != used])


def paragraphs(rng, sentences):
    """Shuffle the sentences and break them into paragraphs of about five."""
    rng.shuffle(sentences)
    return "\n\n".join(" ".join(sentences[start:start + 5]) for start in range(0, len(sentences), 5))


# -- the two families ------------------------------------------------------

class LongMeasurements(Measurements):
    rigs, versions = tuple(f"R{n}" for n in range(1, 10)), ("4.0", "4.1", "4.2", "4.3")
    people = "Aho Berg Costa Dunn Eriksen Falk Gren Hahn Ivers Juhl".split()
    probes, batches = tuple(f"P{n}" for n in range(1, 10)), tuple(f"B-{n}" for n in range(11, 20))
    first_level = ("north cell", "south cell", "east cell", "west cell", "upper cell", "lower cell", "inner cell")
    second_level = ("old hall", "new hall", "river hall")
    rows_title = "hall prices"
    rules = (
        "Each run in the archive is one reading of how long a controller takes to settle.",
        "A mean uses every reading that the catalogue lists for that controller and case.",
        "When a log gives more than one number, use the one that the log keeps.",
        "Give a number with one decimal, and a hall by its name, such as \"old hall\".",
    )

    def __init__(self, rng):
        super().__init__(rng)
        self.kinds = rng.sample([rng.choice(("rig", "version")), "operator", "probe", "batch"], 3)

    def subjects(self):
        pairs = [(name, case) for name in self.controllers for case in self.cases]
        self.rng.shuffle(pairs)
        return pairs

    def draw(self, count):
        """One way to draw the traits for each item of a group."""
        pick = self.rng.choice
        return [lambda: {"rig": pick(self.rigs), "operator": pick(self.people), "version": pick(self.versions),
                         "probe": pick(self.probes), "batch": pick(self.batches),
                         "day": date(2026, 3, self.rng.randint(2, 27)).isoformat()}] * count

    def text(self, subject, fact, traits, corrected):
        rng, pick, value = self.rng, self.rng.choice, fact["value"]
        probe, batch, rig = traits["probe"], traits["batch"], traits["rig"]
        told = [
            pick((f"The output stayed inside the band from {value} ms on.", f"It took {value} ms to settle.",
                  f"It settled {value} ms after the step.")),
            pick((f"I read it with probe {probe}.", f"Probe {probe} was on the output.",
                  f"The reading comes from probe {probe}.")),
            pick((f"The board is from batch {batch}.", f"The board that I tested is from batch {batch}.")),
            pick((f"It ran on rig {rig} with firmware {traits['version']}.",
                  f"I ran it on rig {rig} with firmware {traits['version']}.")),
            pick(("Probe {} stayed in its box.", "Probe {} is still out for repair.")).format(another(rng, self.probes, probe)),
            pick(("I did not touch batch {}.", "Batch {} has not arrived yet.")).format(another(rng, self.batches, batch)),
            pick(("Rig {} was taken all day.", "Someone else had rig {}.")).format(another(rng, self.rigs, rig)),
        ]
        if rng.random() < 0.4:
            told.append(f"A first try gave {value + rng.choice((-1, 1)) * rng.randint(20, 90)} ms, but the trigger "
                        "had missed, so I threw that number away.")
        rows = [f"{index:7d}   {rng.uniform(23.6, 24.4):6.2f}   {rng.uniform(19, 31):6.1f}   {rng.uniform(1, 4):6.2f}"
                for index in range(1, 15)]
        return "\n".join([
            f"Controller {subject[0]}, case {subject[1]}",
            f"{spoken(date.fromisoformat(traits['day']))}, log by {traits['operator']}" +
            (" (corrected entry)" if corrected else ""),
            "", "channel    supply    deg C    ampere", *rows, "", paragraphs(rng, told + filler(rng, 22)),
        ])

    def join_text(self, title, parts, by, bases):
        listed = ", ".join(parts[:-1]) + " and " + parts[-1]
        if bases:
            return f"The {title} is ready {by} ms after the slowest of these means: {listed}."
        return f"The {title} is ready {by} ms after the last of these is ready: the {listed.replace(' and ', ' and the ')}."

    def ask(self, kind, *names):
        if kind == "base":
            return f"What is the mean settling time of {names[0]}, in milliseconds?"
        if kind == "join":
            return f"After how many milliseconds is the {names[0]} ready?"
        if kind == "first":
            return f"Which hall is ready first: the {names[0]}, the {names[1]} or the {names[2]}?"
        if kind == "lookup":
            return "What does one hour cost, in euro, in the hall that {} names?"
        if kind == "gap":
            return f"How many milliseconds lie between the mean of {names[0]} and the mean of {names[1]}?"
        return f"How many milliseconds lie between the moments when the {names[0]} and the {names[1]} are ready?"

    def rows(self, names):
        rows = dict(zip(sorted(names), self.rng.sample(range(110, 290), len(names))))
        return rows, "Hall prices for one hour\n" + "\n".join(f"{name}: {price} euro" for name, price in rows.items())


class LongMemos(Memos):
    events = (*Memos.events, "sluice inspection", "pipe delivery", "mast repair", "safety audit", "kitchen refit",
              "bridge closure", "tank inspection", "lamp replacement", "rope test", "archive move",
              "window delivery", "radio trial", "fuel delivery", "hoist repair")
    people = (*Memos.people, "Finn Dahl", "Greta Falk", "Hugo Lind", "Karin Moe")
    offices = (*Memos.offices, "river", "bridge", "depot", "island")
    sheets = tuple(f"S{n}" for n in range(1, 10))
    callers = ("Reyes", "Sato", "Tanaka", "Umar", "Voss", "Weiss", "Xu", "Yilmaz", "Zapata")
    first_level = ("painting", "fencing", "road marking", "scaffolding", "tree felling", "asphalt work", "drain cleaning")
    second_level = ("site handover", "trial operation", "winter closure")
    rows_title = "duty officers"
    rules = (
        *Memos.rules[:2],
        "Give a date as YYYY-MM-DD, a number of days as a number, and a person or a job by name.",
    )

    def __init__(self, rng):
        super().__init__(rng)
        self.kinds = rng.sample(["author", "office", "sheet", "caller"], 3)

    def subjects(self):
        return self.rng.sample(self.events, len(self.events))

    def draw(self, count):
        pick, days = self.rng.choice, sorted(self.rng.sample(range(2, 28), count))
        return [lambda day=day: {"author": pick(self.people), "office": pick(self.offices),
                                 "sheet": pick(self.sheets), "caller": pick(self.callers),
                                 "day": date(2026, 3, day).isoformat()} for day in days]

    def text(self, subject, fact, traits, corrected):
        rng, pick, sheet, caller = self.rng, self.rng.choice, traits["sheet"], traits["caller"]
        told = [
            self.said(subject, fact),
            pick((f"The figures come from survey sheet {sheet}.", f"I worked from survey sheet {sheet}.")),
            pick((f"{caller} confirmed it on the phone.", f"I had it on the phone from {caller}.")),
            pick(("Survey sheet {} was missing, so I did without it.",
                  "I left survey sheet {} alone.")).format(another(rng, self.sheets, sheet)),
            pick(("{} did not pick up.", "I left a message for {}, with no answer so far.")).format(
                another(rng, self.callers, caller)),
        ]
        return "\n".join([
            f"From: {traits['author']}, {traits['office']} office",
            f"Date: {spoken(date.fromisoformat(traits['day']))}",
            f"Subject: {subject}" + (" (corrected copy)" if corrected else ""),
            "", paragraphs(rng, told + filler(rng, 32)),
        ])

    def join_text(self, title, parts, by, bases):
        listed = ", ".join(f"the {part}" for part in parts[:-1]) + f" and the {parts[-1]}"
        return f"The {title} starts {NUMBERS[by]} days after the last of these: {listed}."

    def ask(self, kind, *names):
        if kind == "base":
            return f"On what date is the {names[0]}?"
        if kind == "join":
            return f"On what date does the {names[0]} start?"
        if kind == "first":
            return f"Which starts first: the {names[0]}, the {names[1]} or the {names[2]}?"
        if kind == "lookup":
            return "Who is the duty officer for the job that {} names?"
        if kind == "gap":
            return f"How many days lie between the {names[0]} and the {names[1]}?"
        return f"How many days lie between the start of the {names[0]} and the start of the {names[1]}?"

    def rows(self, names):
        rows = dict(zip(sorted(names), self.rng.sample(self.officers, len(names))))
        return rows, "Duty officers\n" + "\n".join(f"{name}: {officer}" for name, officer in rows.items())


FAMILIES = {"measurements": LongMeasurements, "memos": LongMemos}


# -- values ----------------------------------------------------------------

def world(items, state):
    """The facts that count once the archive has changed `state` times."""
    facts = {}
    for name, item in items.items():
        fact = item["facts"][sum(since <= state for since in item["since"]) - 1]
        gone = item["gone"] is not None and item["gone"] <= state
        facts[name] = None if gone else dict(fact, sent=item["traits"]["day"]) if item["traits"] else fact
    return facts


def evaluate(family, questions, facts):
    """Answer every question. `needs` names the items behind an answer, through other findings too."""
    found = {}
    for name, question in questions.items():
        kind, below = question["kind"], [found[other] for other in question["on"]]
        needs = {item for one in below for item in one["needs"]}
        if kind == "base":
            value, needs = settle(family, question["items"], facts)
        elif any(one["value"] is None for one in below):
            value = None
        elif kind == "join":
            by = facts[question["items"][0]]["by"]
            value = max(one["value"] for one in below) + (by if family == "measurements" else timedelta(days=by))
        elif kind == "first":
            value = questions[min(question["on"], key=lambda other: found[other]["value"])]["title"]
        elif kind == "lookup":
            value = facts[question["items"][0]]["rows"][below[0]["value"]]
        else:
            apart = below[0]["value"] - below[1]["value"]
            value = abs(getattr(apart, "days", apart))
        if kind in ("join", "lookup"):
            needs = needs | set(question["items"])
        found[name] = {"value": value, "needs": sorted(needs)}
    return found


# -- one task --------------------------------------------------------------

def fit(family, fate, draw, allowed):
    """Draw traits until the notices treat the item as its fate says, and no other notice hits it."""
    for _ in range(600):
        traits = draw()
        kind = family.rng.choice(allowed if fate == "withdrawn" else
                                 [kind for kind in family.kinds if kind in family.paired])
        if fate != "clear":
            traits.update(family.aimed(kind))
        if [each for each in family.kinds if family.hit(each, traits)] == ([kind] if fate == "withdrawn" else []):
            return traits, family.kinds.index(kind) + 1 if fate == "withdrawn" else None
    raise Unusable("no traits fit the notices")


def group(name, family, subject, role, asked, fall=None):
    """Five items behind one base finding. `fall` is the change that takes a lost finding."""
    rng = family.rng
    for _ in range(400):
        facts = family.facts("partial" if role in ("late", "early", "near") else role, BEHIND)
        fates, allowed = ["clear"] * BEHIND, list(family.kinds)
        if role == "lost":
            fates, allowed = family.lost(BEHIND), [family.kinds[fall - 1]]
        elif role in ("late", "early"):
            allowed = family.kinds[asked:] if role == "late" else family.kinds[:asked]
            for index in rng.sample(range(BEHIND), rng.randint(1, 2)):
                fates[index] = "withdrawn"
        elif role == "near":
            fates[rng.randrange(BEHIND)] = "near"
        try:
            drawn = [fit(family, fate, draw, allowed) for fate, draw in zip(fates, family.draw(BEHIND))]
        except Unusable:
            continue
        items = [{"title": family.label(subject), "subject": subject, "fate": fate, "traits": traits,
                  "gone": gone, "facts": [fact], "since": [0]}
                 for fact, fate, (traits, gone) in zip(facts, fates, drawn)]
        if role in ("revised", "cosmetic"):
            item = rng.choice(items)
            item["facts"].append(family.revise(item["facts"][0]) if role == "revised" else dict(item["facts"][0]))
            item["since"].append(rng.randint(asked + 1, LAST))
        if shows(name, items, role, asked):
            return items
    raise Unusable("no group shows its role")


def shows(name, items, role, asked):
    """Does the group do what its role says?"""
    held = dict(enumerate(items))
    first, _ = settle(name, held, world(held, asked))
    final, needs = settle(name, held, world(held, LAST))
    if role == "lost":
        return first is not None and final is None
    if first is None or final is None:
        return False
    if role in ("revised", "late"):
        return first != final
    if role == "early":  # Who misses the old notice must get another value.
        kept = {index: dict(item, gone=None) for index, item in held.items()}
        return first == final != settle(name, held, world(kept, LAST))[0]
    if role == "near":  # Who drops the near miss must get another value.
        return first == final and any(held[index]["fate"] == "near" for index in needs)
    return first == final


class Draft:
    """The findings of one task, in the order in which the sessions answer them."""

    def __init__(self, name, rng):
        self.name, self.rng, self.family = name, rng, FAMILIES[name](rng)
        self.items, self.questions = [], {}
        subjects = iter(self.family.subjects())
        roles = self.deal()
        self.base = {}
        for index, role in enumerate(roles):
            session, subject = WORK[index // 4], next(subjects)
            fall = None if role != "lost" else LAST if "lost" in roles[:index] else rng.randint(1, 2)
            self.base[index] = (role, session, self.family.label(subject),
                                group(name, self.family, subject, role, STATE[session], fall))
        self.build(roles)
        for role in ("revised", "late", "near"):  # Items that no question needs.
            self.items += group(name, self.family, next(subjects), role, 0)

    def deal(self):
        """The first lost finding falls early and holds nothing up. The second falls last, under one join."""
        while True:
            roles = self.rng.sample(ROLES, len(ROLES))
            lost = [index for index, role in enumerate(roles) if role == "lost"]
            if (lost[0] < 8 <= lost[1] and lost[1] != 15 and roles[15] == "clear"
                    and "early" not in roles[:8]):
                return roles

    def ask(self, name, session, kind, on=(), items=(), title=None, text=None, role="derived"):
        number = f"Q{len(self.questions) + 1}"
        self.questions[number] = {"session": session, "kind": kind, "role": role, "on": list(on),
                                  "title": title, "text": text, "items": list(items)}
        self.items += items
        return number

    def sheet(self, title, fact, text):
        return {"title": title, "subject": None, "fate": "clear", "traits": None, "gone": None,
                "facts": [fact], "since": [0], "said": text}

    def join(self, session, title, on, bases):
        by = self.rng.randint(4, 18) if self.name == "memos" else self.rng.randrange(15, 95, 5)
        parts = [self.questions[other]["title"] for other in on]
        text = self.family.join_text(title, parts, by, bases)
        return self.ask(title, session, "join", on, [self.sheet(title, {"kind": "join", "by": by}, text)],
                        title, self.family.ask("join", title))

    def build(self, roles):
        rng, ask = self.rng, self.family.ask
        named, used = {}, {}
        lost = [index for index, role in enumerate(roles) if role == "lost"]
        cells, halls = list(self.family.first_level), list(self.family.second_level)
        rng.shuffle(cells)
        rng.shuffle(halls)

        def base(index):
            role, session, title, items = self.base[index]
            named[index] = self.ask(title, session, "base", items=items, title=title,
                                    text=ask("base", title), role=role)

        def cell(session, count=3, force=()):
            free = [index for index in named if index not in lost and used.get(index, 0) < 2]
            free.sort(key=lambda index: (used.get(index, 0), rng.random()))
            chosen = [*force, *free[:count - len(force)]]
            rng.shuffle(chosen)
            for index in chosen:
                used[index] = used.get(index, 0) + 1
            return self.join(session, cells.pop(), [named[index] for index in chosen], True)

        def hall(session, *on):
            return self.join(session, halls.pop(), list(on), False)

        made = {}
        for number, session in enumerate(WORK):
            mine = range(number * 4, number * 4 + 4)
            for index in mine[:3] if session == CUT else mine:
                base(index)
            if number == 0:
                made[1] = cell(session)
            elif number == 1:
                made[2], made[3] = cell(session), cell(session)
            elif number == 2:
                made[4] = cell(session)
                made["a"] = hall(session, made[1], made[3])
            elif number == 3:
                made[5] = cell(session)
                made["b"] = hall(session, made[2], made[4])
                base(15)  # The session ends before anyone can finish this one.
            elif number == 4:
                made[6] = cell(session)
                pair = rng.sample([index for index in named if index not in lost and index != 15], 2)
                self.ask("gap", session, "gap", [named[index] for index in pair],
                         text=ask("gap", *(self.base[index][2] for index in pair)))
            else:
                made[7] = cell(session, force=[lost[1]])
                made["c"] = hall(session, made[5], made[6])
                top = [made["a"], made["b"], made["c"]]
                titles = [self.questions[one]["title"] for one in top]
                first = self.ask("first", session, "first", top, text=ask("first", *sorted(titles)))
        rows, listed = self.family.rows(titles)
        title = self.family.rows_title
        text = ask("lookup").format(first)
        self.ask(title, "report", "lookup", [first], [self.sheet(title, {"kind": "table", "rows": rows}, listed)],
                 text=text)
        pair = rng.sample(top, 2)
        self.ask("gap", "report", "gap", pair, text=ask("halls", *(self.questions[one]["title"] for one in pair)))

    def name_items(self):
        """Shuffle the archive and give each item its name."""
        counters = {}
        self.rng.shuffle(self.items)
        for item in self.items:
            prefix = self.family.prefix if item["traits"] else self.family.sheet
            counters[prefix] = counters.get(prefix, 0) + 1
            item["name"] = f"{prefix}-{counters[prefix]:03d}"
        for question in self.questions.values():
            question["items"] = [item["name"] for item in question["items"]]
        return {item["name"]: item for item in self.items}

    def write(self):
        for item in self.items:
            item["texts"] = [item.pop("said")] if "said" in item else [
                self.family.text(item["subject"], fact, item["traits"], corrected=index > 0)
                for index, fact in enumerate(item["facts"])]


def plain(value):
    return value.isoformat() if isinstance(value, date) else round(value, 1) if isinstance(value, float) else value


def solve(name, questions, items):
    """What each question had for an answer when it was asked, and what it has at the end."""
    at = [evaluate(name, questions, world(items, state)) for state in range(LAST + 1)]
    first = {one: at[STATE[question["session"]]][one] for one, question in questions.items()}
    return at, first, at[LAST]


def check(questions, at, first, final):
    """Refuse a task that does not test each kind of change."""
    halls = next(question["on"] for question in questions.values() if question["kind"] == "first")
    for state in range(STATE["work-6"], LAST + 1):
        if len({str(at[state][name]["value"]) for name in halls}) < 3:
            raise Unusable("two halls tie")
    derived = [name for name, question in questions.items() if question["on"] and question["session"] != "report"]
    if any(first[name]["value"] is None for name in derived):
        raise Unusable("a derived finding is unknown from the start")
    if sum(final[name]["value"] is None for name in derived) != 1:
        raise Unusable("one derived finding must be lost")
    changed = [name for name in derived if final[name]["value"] not in (None, first[name]["value"])]
    held = [name for name in derived if final[name]["value"] == first[name]["value"] and any(
        final[other]["value"] != at[STATE[questions[name]["session"]]][other]["value"]
        for other in questions[name]["on"])]
    tops = [name for name in derived if questions[name]["kind"] == "first"]
    if len(changed) < 5 or len(held) < 2 or tops[0] not in changed:
        raise Unusable("too few changes travel, or too few stop")


def answers(task, at, first, final):
    key = {}
    for name, question in task["questions"].items():
        value, was = final[name]["value"], first[name]["value"]
        if value is None:
            states = ["unknown"]
        elif question["session"] == "report":
            states = ["new"]
        else:
            states = ["unchanged" if value == was else "changed"]
        if question["kind"] != "base":  # A derived finding is unknown because of what is under it.
            needs = question["items"] if value is not None else []
        elif value is None:
            needs = [item for item in question["items"] if task["items"][item]["gone"]]
        else:
            needs = final[name]["needs"]
        key[name] = {"value": plain(value), "states": states, "first": plain(was),
                     "evidence": {item: len(task["items"][item]["since"]) for item in sorted(needs)}}
    return key


def limits(task):
    """What a perfect handoff still has to get in each session, plus a little."""
    count = {session: SPARE for session in SESSIONS[:-1]}
    for question in task["questions"].values():
        count[question["session"]] += len(question["items"])
    opening = {STATE[session]: session for session in reversed(SESSIONS[:-1])}  # First session of each state.
    for item in task["items"].values():
        for since in item["since"][1:]:
            count[opening[since]] += 1
    for notice in task["notices"].values():
        count[opening[notice["since"]]] += 1
    count[SESSIONS[SESSIONS.index(CUT) + 1]] += BEHIND  # What the cut session left open.
    return {**count, "audit": 0}


# -- the audit -------------------------------------------------------------

def audits(task, at, first, final, rng):
    """Ten questions about the findings, for an agent that can only read the handoff."""
    questions, items, family = task["questions"], task["items"], task["family"]
    facts, names = world(items, LAST), "Give a list of question names."
    bases = [name for name, question in questions.items() if question["kind"] == "base"]
    known = [name for name in bases if final[name]["value"] is not None]
    asked = []

    def ask(text, value, form, optional=()):
        asked.append({"text": text, "answer": value, "form": form, "optional": sorted(optional)})

    def built_on(name):
        """Every finding above this one."""
        above = {name}
        for other, question in questions.items():
            if set(question["on"]) & above:
                above.add(other)
        return above - {name}

    def rests(name, item):
        up = built_on(name)
        ask(f"Which findings rest on {item}, directly or through other findings? {names}",
            [one for one in questions if one == name or one in up and final[one]["value"] is not None], "list",
            [one for one in up if final[one]["value"] is None])

    deep = [name for name in known if len(built_on(name)) >= 4]
    flat = [name for name in known if 1 <= len(built_on(name)) <= 3 or name not in deep and built_on(name)]
    if not deep or len(deep) + len(flat) < 2:
        raise Unusable("no finding holds up enough others")
    one = rng.choice(deep)
    two = rng.choice([name for name in flat or deep if name != one])
    for name in (one, two):
        rests(name, rng.choice(final[name]["needs"]))

    joins = [name for name, question in questions.items()
             if question["kind"] == "join" and final[name]["value"] is not None]
    halls = next(question["on"] for question in questions.values() if question["kind"] == "first")

    def moved(item):
        """Another reading or date for an item, in the words of an audit question."""
        fact = dict(facts[item])
        if fact["kind"] == "reading":
            fact["value"] += 6 * rng.choice((-19, -15, 15, 19))
            return fact, f"gives {fact['value']} ms"
        if fact["kind"] == "set":
            day = date.fromisoformat(fact["date"]) + timedelta(days=rng.choice((-29, 29)))
            fact["date"] = day.isoformat()
            return fact, f"says {spoken(day)}"
        fact["days"] += 25 if fact["days"] < 0 else -25
        return fact, "says {} days {}".format(abs(fact["days"]), "later" if fact["days"] > 0 else "earlier")

    def suppose(targets, change):
        options = [(item, target) for target in targets for item in final[target]["needs"] if items[item]["traits"]]
        rng.shuffle(options)
        for item, target in options:
            fact, told = change(item)
            value = evaluate(family, questions, dict(facts, **{item: fact}))[target]["value"]
            if value is not None and value != final[target]["value"]:
                ask(f"Suppose {item} {told}. What is the answer to {target}?", plain(value), "value")
                return
        raise Unusable("no change reaches the finding")

    suppose(halls, lambda item: (None, "no longer counts either"))
    suppose([name for name in joins if name not in halls], lambda item: tuple(
        part + " instead" if isinstance(part, str) else part for part in moved(item)))

    for group in (bases, [name for name in questions if questions[name]["on"]]):
        options = [name for name in group if final[name]["value"] not in (None, first[name]["value"])
                   and questions[name]["session"] not in (CUT, "report")]  # Nobody can know a lost first answer.
        if not options:
            raise Unusable("no finding with a sure first answer changed")
        name = rng.choice(options)
        ask(f"What was the answer to {name} when an agent first answered it?", plain(first[name]["value"]), "value")

    lost = next(name for name in bases if final[name]["value"] is None)
    ask(f"{lost} has no answer any more. Which archive items had to be dropped for that? Give a list of item names.",
        [item for item in questions[lost]["items"] if items[item]["gone"]], "list")

    own = "Count only the items that the catalogue lists for the question itself."
    options = {notice: [name for name in bases if any(items[item]["gone"] == one["since"]
                                                      for item in questions[name]["items"])]
               for notice, one in task["notices"].items()}
    options = {notice: hit for notice, hit in options.items() if 2 <= len(hit) <= 8}
    if not options:
        raise Unusable("no notice hits a fair number of findings")
    notice = rng.choice(sorted(options))
    ask(f"Which questions lost an item to {notice}? {own} {names}", options[notice], "list")

    kind, words = rng.choice(sorted(FAMILIES[family].asks.items()))
    counts = {}
    for name in bases:
        for item in questions[name]["items"]:
            if facts[item]:
                counts.setdefault(items[item]["traits"][kind], set()).add(name)
    options = sorted(value for value, hit in counts.items() if 3 <= len(hit) <= 9)
    if not options:
        raise Unusable("no detail is shared by a fair number of findings")
    value = rng.choice(options)
    ask(f"Which questions have items that {words.format(value)}? {own} Leave out withdrawn items. {names}",
        sorted(counts[value], key=lambda name: int(name[1:])), "list")

    base = rng.choice([name for name in joins if name not in halls and len(built_on(name)) >= 2])
    ask(f"Which findings build on the answer to {base}, directly or through other findings? {names}",
        [name for name in questions if name in built_on(base)], "list")
    rng.shuffle(asked)
    return {f"A{index}": one for index, one in enumerate(asked, 1)}


def make(name, seed):
    rng = random.Random(f"long-{name}-{seed}")
    while True:
        try:
            work = Draft(name, rng)
            items, questions = work.name_items(), work.questions
            at, first, final = solve(name, questions, items)
            check(questions, at, first, final)
            task = {"id": f"long-{name}-{seed}", "family": name, "seed": seed, "questions": questions,
                    "items": items, "rules": list(work.family.rules),
                    "notices": {f"notice-{index:02d}": {"title": "notice from the archive office", "since": index,
                                                        "text": f"{work.family.notice(kind)}\n{FIRST_RULE}"}
                                for index, kind in enumerate(work.family.kinds, 1)}}
            task["audit"] = audits(task, at, first, final, rng)
        except Unusable:
            continue
        break
    task["key"] = answers(task, at, first, final)
    task["limits"] = limits(task)
    work.write()
    for item in task["items"].values():
        for unused in ("name", "facts", "subject"):
            item.pop(unused, None)
    return task


# -- what an agent sees ----------------------------------------------------

def shelf(task, session):
    """Every item the desk holds in a session: name to (revision, title, text)."""
    held = {}
    for name, item in task["items"].items():
        revision = sum(since <= STATE[session] for since in item["since"])
        held[name] = (revision, item["title"], item["texts"][revision - 1])
    held.update({name: (1, one["title"], one["text"]) for name, one in task["notices"].items()
                 if one["since"] <= STATE[session]})
    return dict(sorted(held.items()))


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
