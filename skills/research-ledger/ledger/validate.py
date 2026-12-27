"""What the store refuses.

Structure only. There is no wording rule here and there never will be: a word
list guesses at what will confuse a future reader before any reader is confused.
Wording is steered by the `plain` skill while writing and judged afterwards by
Readbacks. See docs/adr/0011.
"""

from __future__ import annotations

import math

FORMS = ("prose", "quantity", "relation")
PROOF_KINDS = ("execution", "derivation", "citation", "measurement")
VERDICTS = ("pass", "fail", "error", "inconclusive")
DIRECTIONS = ("supports", "refutes", "neutral")
EXPECTATIONS = ("exit_code", "stdout_contains", "value", "at_least", "at_most")

#: Where a Proof can tell the store to look for its number. Real output is
#: labelled rather than bare, so `after` matters as much as `json`.
READS = ("json", "after")

#: What the runner reads out of an execution Proof's body. A key outside this
#: set is a setting nobody applies: `input` for `inputs` meant the Artifacts
#: were never pinned, and the Run passed without a word.
BODY_KEYS = ("command", "expect", "inputs", "tools", "timeout_seconds", "read", "watch")


class Invalid(Exception):
    """The record is missing something a later reader would need."""


def fold(text) -> str:
    return " ".join(str(text).lower().split()).rstrip(".")


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value) -> bool:
    """A real number. A bool is not one, and neither is NaN or an infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def check_claim(form, body, falsifier, names, restatement=None) -> None:
    if form not in FORMS:
        raise Invalid("form %r is not one of %s" % (form, ", ".join(FORMS)))

    if not names:
        raise Invalid("a claim needs at least one canonical name")
    for name in names:
        if not _text(name):
            raise Invalid("a canonical name cannot be blank")

    if not _text(falsifier):
        raise Invalid("a claim needs a falsifier: what would make it false")

    if form == "prose":
        if not _text(body):
            raise Invalid("a prose body cannot be empty")
        if fold(body) == fold(falsifier):
            raise Invalid("the falsifier repeats the body, so nothing could break it")
        return

    if not _text(restatement):
        raise Invalid("a %s claim needs a restatement a reader can follow" % form)
    if not isinstance(body, dict):
        raise Invalid("a %s body must be a mapping, not %s" % (form, type(body).__name__))

    if form == "quantity":
        if not _number(body.get("value")):
            raise Invalid("a quantity needs a numeric value")
        if not _text(body.get("unit")):
            raise Invalid("a quantity needs a unit")
        tolerance = body.get("tolerance")
        if not _number(tolerance):
            raise Invalid("a quantity needs a tolerance, which is its falsifier")
        if tolerance < 0:
            raise Invalid("a tolerance cannot be negative")
        return

    if not _text(body.get("expression")):
        raise Invalid("a relation needs an expression")
    symbols = body.get("symbols")
    if not symbols:
        raise Invalid("a relation needs its symbols declared as canonical names")
    for symbol in symbols:
        if not _text(symbol):
            raise Invalid("a relation symbol cannot be blank")


def check_timeout(value):
    if value is not None and (type(value) is not int or value < 1):
        raise Invalid("timeout must be a positive number of seconds")


def check_verdict(kind, verdict, note) -> None:
    """An Agent judges what no machine can run, and nothing else (ADR 0007)."""
    if kind == "execution":
        raise Invalid("the verdict of a command is not yours to give; it is run by the store")
    if verdict not in VERDICTS:
        raise Invalid("verdict %r is not one of %s" % (verdict, ", ".join(VERDICTS)))
    if not _text(note):
        raise Invalid("an attested run needs the reason the Agent judged it so")


def check_proof(kind, body, horizon_days) -> None:
    if kind not in PROOF_KINDS:
        raise Invalid("proof kind %r is not one of %s" % (kind, ", ".join(PROOF_KINDS)))
    if not isinstance(body, dict):
        raise Invalid("a proof body must be a mapping, not %s" % type(body).__name__)

    if kind == "execution":
        unknown = sorted(set(body) - set(BODY_KEYS))
        if unknown:
            raise Invalid(
                "an execution proof body holds %s, which nothing reads; it takes %s"
                % (", ".join(unknown), ", ".join(BODY_KEYS))
            )
        _check_read(body.get("read"))
        _check_watch(body.get("watch"))
        check_timeout(body.get("timeout_seconds"))
        command = body.get("command")
        if not command:
            raise Invalid("an execution proof needs a command")
        if not isinstance(command, (list, tuple, str)):
            raise Invalid("a command must be a string or a list of arguments")
        expect = body.get("expect")
        if not isinstance(expect, dict) or not expect:
            raise Invalid("an execution proof needs an expect block")
        if not [key for key in expect if key in EXPECTATIONS]:
            raise Invalid(
                "an expect block needs one of %s" % ", ".join(EXPECTATIONS)
            )
        # A key the runner does not read is a check nobody performs, and the
        # Proof passes while its author believes it was tested.
        unknown = sorted(set(expect) - set(EXPECTATIONS) - {"tolerance"})
        if unknown:
            raise Invalid(
                "an expect block holds %s, which nothing checks; it takes %s"
                % (", ".join(unknown), ", ".join(EXPECTATIONS))
            )
        if "value" in expect:
            if not _number(expect["value"]):
                raise Invalid("an expected value must be a finite number")
            if not _number(expect.get("tolerance")):
                raise Invalid("an expected value needs a finite tolerance")
        for bound in ("at_least", "at_most"):
            if bound in expect and not _number(expect[bound]):
                raise Invalid("%s must be a finite number" % bound)
        return

    if kind == "citation":
        if not _text(body.get("source")):
            raise Invalid("a citation needs a source")
        if not _text(body.get("quote")):
            raise Invalid("a citation needs the quote it rests on")
        if not _text(body.get("read_on")):
            raise Invalid("a citation needs the date it was read")
        if horizon_days is None:
            raise Invalid("a citation needs a horizon in days, or it never goes stale")
        if not _number(horizon_days) or horizon_days < 0:
            raise Invalid("a horizon in days cannot be negative")
        return

    if kind == "derivation":
        premises = body.get("premises")
        if not isinstance(premises, (list, tuple)) or not premises or not all(map(_text, premises)):
            raise Invalid("a derivation needs its premises as a list of claim ids")
        if not _text(body.get("steps")):
            raise Invalid("a derivation needs its steps")
        return

    if not _text(body.get("procedure")):
        raise Invalid("a measurement needs the procedure that produced it")
    if not _text(body.get("observed_at")):
        raise Invalid("a measurement needs the time it was observed_at")


def _check_watch(watch) -> None:
    """Paths whose contents matter beyond the command line."""
    if watch is None:
        return
    if isinstance(watch, str) or not isinstance(watch, (list, tuple)):
        raise Invalid("watch takes a list of paths, not %s" % type(watch).__name__)
    if not watch:
        raise Invalid("watch holds no paths; leave it out instead")
    for path in watch:
        if not _text(path):
            raise Invalid("a watched path cannot be blank")


def _check_read(read) -> None:
    """Where to find the number, if the Proof says."""
    if read is None:
        return
    if not isinstance(read, dict):
        raise Invalid("read must be a mapping, not %s" % type(read).__name__)
    named = [key for key in read if key in READS]
    if not named:
        raise Invalid("read takes one of %s" % ", ".join(READS))
    if len(named) > 1 or len(read) > len(named):
        raise Invalid("read names one place to look, and holds %s" % ", ".join(sorted(read)))
    if not _text(read[named[0]]):
        raise Invalid("read %s needs a name to look for" % named[0])


def check_relevance(direction) -> None:
    if direction not in DIRECTIONS:
        raise Invalid("direction %r is not one of %s" % (direction, ", ".join(DIRECTIONS)))
