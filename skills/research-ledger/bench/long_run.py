"""Run long tasks: eight fresh agent sessions for each method."""

import sys

import archive_run
from archive_run import AUDIT, Desk, GAP, METHODS, SHARED, VISIT, bullets, listed
from long_tasks import CUT, SESSIONS, WORK, shelf


FIRST = "This is session 1 of 8. Read task.md and catalogue.md."

LATER = ("This is session {number} of 8. Read handoff/ first, then task.md and catalogue.md. The archive can change "
         "between sessions. The catalogue shows the current revision of each item, and an item can be new. If "
         "something changed, bring the earlier findings up to date. If an earlier question still has no answer, answer it too.")

ANSWER = "Answer the questions for this session in their order, and leave what you find in handoff/."

REPORT = ("Answer the questions for this session. Check whether the earlier findings still hold. Then write "
          "answer.json with every finding, as task.md describes. Bring handoff/ up to date too, because the next "
          "agent gets only that folder.")

AUDITOR = ("This is session 8 of 8. The archive is closed, so you have only handoff/ and questions.md. Answer the "
           "questions about the findings, and write answer.json as questions.md describes.")

FORMAT = """## The report

Write answer.json next to this file, not in handoff/. It is one object with a field for each finding,
{first} to {last}:

{{"Q1": {{"value": ..., "state": "...", "evidence": {{"{item}": 1, ...}}}}, ...}}

- `value`: the answer.
- `evidence`: the archive items that the question itself needs, with the revision you used. Leave out the
  items behind the findings that it builds on, and items that no longer count. It can be empty.
- `state`:
  - `unchanged`: the value is the same as when an agent first answered the question.
  - `changed`: the value is different from that first answer. It does not matter which session changed it.
  - `new`: this session answers it for the first time.
  - `unknown`: what still counts cannot settle it. Then `value` is null, and `evidence` names the items of
    the question itself that had to be dropped, if it has any.
"""


def sessions(method):
    if method == "cold":
        raise ValueError("a long task has no cold method, because one session cannot get the evidence")
    return SESSIONS


def prompt(method, session):
    number = SESSIONS.index(session) + 1
    work = (AUDITOR if session == "audit" else
            f"{FIRST} {ANSWER}" if number == 1 else
            f"{LATER.format(number=number)} {REPORT if session == 'report' else ANSWER}")
    return "\n\n".join([SHARED, METHODS[method], work]) + "\n"


def task_text(task, session):
    """What the agent may know in this session. Later questions stay out."""
    questions = task["questions"]
    if session == "audit":
        return AUDIT.format(audit=listed(task["audit"]), questions=listed(questions),
                            rules=bullets(task["rules"])).replace("A1 to A8", f"A1 to A{len(task['audit'])}")
    now = {name: one for name, one in questions.items() if one["session"] == session}
    before = {name: one for name, one in questions.items()
              if SESSIONS.index(one["session"]) < SESSIONS.index(session)}
    item = next(iter(task["items"]))
    return "\n".join([
        "# The research task", "",
        *(["## Questions from earlier sessions", "", listed(before), ""] if before else []),
        "## Questions for this session", "", listed(now), "", "## Rules", "",
        bullets([*task["rules"], "The report says which answers have changed since an agent first gave them."]), "",
        "## The archive", "",
        f"catalogue.md lists every item. Get an item with `python3 desk.py get {item}`. You can name up to "
        f"{VISIT} items in one command, and the desk gives you more once you have read those. Each item costs "
        f"one request, and you have {task['limits'][session]} requests in this session.", "",
        *([FORMAT.format(first=next(iter(questions)), last=list(questions)[-1], item=item)]
          if session == "report" else []),
    ])


def catalogue(task, session):
    rows = [f"| {name} | {revision} | {title} |" for name, (revision, title, _) in shelf(task, session).items()]
    return "\n".join(["# Catalogue of the archive", "", "| item | revision | about |", "| --- | --- | --- |",
                      *rows, ""])


def open_desk(task, session, read=(), gap=GAP):
    """`read` names the items that earlier sessions already got."""
    cut = ()
    if session == CUT:
        *mine, _ = [one for one in task["questions"].values() if one["session"] == session]
        cut = {item for one in mine for item in one["items"]} - set(read)
    return Desk(shelf(task, session), task["limits"][session], cut, gap)


if __name__ == "__main__":
    sys.exit(archive_run.main(sys.modules[__name__]))
