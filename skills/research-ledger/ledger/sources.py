"""Does a Proof use a given source?

A source is whatever a Proof reads: an Artifact, a file, a watched folder, or
the thing a citation or a measurement names. See docs/adr/0019.
"""

from __future__ import annotations

import json
import os
import re

#: The parts of a Proof body that say what it reads. A quote and the steps of a
#: derivation can mention a source without resting on it, so they are left out.
READING_KEYS = ("command", "inputs", "watch", "source", "procedure")


def uses(body: dict, runs, source: str, folder) -> bool:
    """Does the Proof name this source, or did one of its Runs read it?"""
    name = source[2:] if source.startswith("./") else source
    whole_name = re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(name))
    for key in READING_KEYS:
        named = body.get(key, ())
        for text in [named] if isinstance(named, str) else named:
            if whole_name.search(str(text)):
                return True
    path = os.path.abspath(source)
    return any(_read(json.loads(run["environment"] or "{}"), source, path, folder) for run in runs)


def _read(record: dict, digest: str, path: str, folder) -> bool:
    ran_in = (record.get("execution") or {}).get("cwd") or folder
    for seen, base in ((record.get("code"), ran_in), (record.get("watch"), folder)):
        for name, found in (seen or {}).items():
            held = os.path.normpath(os.path.join(str(base), name))
            if digest == found or path == held or path.startswith(held + os.sep):
                return True
    return False
