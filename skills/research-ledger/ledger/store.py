"""The append-only core.

Every write in this module is an INSERT. There is no UPDATE statement anywhere,
and the only DELETE removes Artifact bytes when someone purges a secret. See
docs/adr/0001 and docs/adr/0013.

Races are settled two ways. A write transaction opens with BEGIN IMMEDIATE, so
two processes never write at once. A caller that read state before its
transaction can still hold a stale view, so every chain carries a unique index
on (subject, the row it replaces): the loser of that race gets a Conflict and
re-reads instead of quietly overwriting the winner.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ledger.environment import WatchTooLarge, code_in, execution_review, hash_file, tool_files, watch_paths
from ledger.environment import fingerprint as environment_fingerprint
from ledger import isolation
from ledger.project import Projections, readable
from ledger.runner import DEFAULT_TIMEOUT, OUTPUT_LIMIT, cannot_start, execute, verdict_for
from ledger.validate import (
    Invalid, check_claim, check_proof, check_relevance, check_timeout, check_verdict, fold,
)


#: Search splits on anything that is not a letter, a digit, a dot or a hyphen,
#: so `{"unit":"s"}` yields `unit` and `s` rather than one glued token, and
#: `1e-8` survives whole.
SEARCH_SPLIT = re.compile(r"[^a-z0-9.\-]+")


def search_words(text):
    return {word for word in SEARCH_SPLIT.split(str(text).lower()) if word}

SCHEMA_VERSION = 5

#: How many Claims a search keeps, and how many of those a save shows.
SEARCH_LIMIT = 10
SIMILAR_SHOWN = 3

#: Written by the database, never by a caller. See docs/adr/0012.
STAMP = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"

#: The same clock, shifted by a bound modifier. Both constants exist so no
#: query has to spell a strftime format inline, where a doubled percent sign is
#: right in a formatted string and silently wrong in a plain one.
SHIFTED = "strftime('%Y-%m-%dT%H:%M:%fZ','now',?)"

ID_LENGTH = 16
_NO_SESSION_FIELD = object()


def _check_writer(agent, session=_NO_SESSION_FIELD):
    if not isinstance(agent, str) or not agent.strip():
        raise Invalid("a write needs a nonblank agent identity")
    if session is not _NO_SESSION_FIELD and (not isinstance(session, str) or not session.strip()):
        raise Invalid("a write needs a nonblank session identity")

FORMS = ("prose", "quantity", "relation")

APPEND_ONLY = (
    "hypotheses",
    "hypothesis_status",
    "claims",
    "phrasings",
    "claim_names",
    "relevances",
    "contradictions",
    "retractions",
    "readbacks",
    "merges",
    "merge_retractions",
    "supersessions",
    "purges",
    "searches",
    "proofs",
    "runs",
    "artifacts",
    "leases",
    "lease_releases",
    "triage",
    "claim_assertions",
    "artifact_observations",
    "record_receipts",
)


class LedgerError(Exception):
    """Base for every error this module raises."""


class Conflict(LedgerError):
    """Another Agent already wrote the row you tried to follow."""


class LeaseHeld(LedgerError):
    """The resource is leased by someone else and the lease is still live."""


class StaleToken(LedgerError):
    """The search token cannot authorize this write."""


class UnknownForm(LedgerError):
    """The Form is not one of the three this store knows."""


SCHEMA = """
CREATE TABLE schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE hypotheses (
    id         TEXT PRIMARY KEY,
    statement  TEXT NOT NULL,
    falsifier  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    session_id TEXT NOT NULL
);

CREATE TABLE hypothesis_status (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id TEXT NOT NULL REFERENCES hypotheses(id),
    parent_seq    INTEGER NOT NULL,
    status        TEXT NOT NULL
                  CHECK (status IN ('open','deferred','supported','refuted','withdrawn')),
    reason        TEXT,
    wake_when     TEXT,
    wake_check    TEXT,
    declared_at   TEXT NOT NULL,
    declared_by   TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    CHECK (status <> 'deferred' OR (wake_when IS NOT NULL AND wake_check IS NOT NULL))
);
CREATE UNIQUE INDEX ux_status_chain ON hypothesis_status(hypothesis_id, parent_seq);

CREATE TABLE searches (
    token      TEXT PRIMARY KEY,
    query      TEXT NOT NULL,
    candidates TEXT NOT NULL,
    made_at    TEXT NOT NULL,
    made_by    TEXT NOT NULL,
    session_id TEXT NOT NULL
);
CREATE TABLE claims (
    id           TEXT PRIMARY KEY,
    form         TEXT NOT NULL CHECK (form IN ('prose','quantity','relation')),
    falsifier    TEXT NOT NULL,
    restatement  TEXT,
    search_token TEXT NOT NULL REFERENCES searches(token),
    created_at   TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    session_id   TEXT NOT NULL
);

CREATE TABLE phrasings (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id   TEXT NOT NULL REFERENCES claims(id),
    parent_seq INTEGER NOT NULL,
    body       TEXT NOT NULL,
    reason     TEXT,
    written_at TEXT NOT NULL,
    written_by TEXT NOT NULL,
    session_id TEXT NOT NULL
);
CREATE UNIQUE INDEX ux_phrasing_chain ON phrasings(claim_id, parent_seq);

CREATE TABLE claim_names (
    claim_id TEXT NOT NULL REFERENCES claims(id),
    name     TEXT NOT NULL,
    PRIMARY KEY (claim_id, name)
);

CREATE TABLE relevances (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id      TEXT NOT NULL REFERENCES claims(id),
    hypothesis_id TEXT NOT NULL REFERENCES hypotheses(id),
    direction     TEXT NOT NULL CHECK (direction IN ('supports','refutes','neutral')),
    asserted_at   TEXT NOT NULL,
    asserted_by   TEXT NOT NULL,
    session_id    TEXT NOT NULL
);
CREATE UNIQUE INDEX ux_relevance_once
    ON relevances(claim_id, hypothesis_id, asserted_by, direction);

CREATE TABLE proofs (
    id           TEXT PRIMARY KEY,
    claim_id     TEXT NOT NULL REFERENCES claims(id),
    kind         TEXT NOT NULL
                 CHECK (kind IN ('execution','derivation','citation','measurement')),
    body         TEXT NOT NULL,
    horizon_days INTEGER,
    added_at     TEXT NOT NULL,
    added_by     TEXT NOT NULL,
    session_id   TEXT NOT NULL
);

CREATE TABLE runs (
    seq                INTEGER PRIMARY KEY AUTOINCREMENT,
    proof_id           TEXT NOT NULL REFERENCES proofs(id),
    how                TEXT NOT NULL CHECK (how IN ('executed','attested')),
    verdict            TEXT NOT NULL
                       CHECK (verdict IN ('pass','fail','error','inconclusive')),
    exit_code          INTEGER,
    output_digest      TEXT,
    inputs             TEXT,
    environment        TEXT,
    environment_digest TEXT,
    note               TEXT,
    observed_at        TEXT,
    ran_at             TEXT NOT NULL,
    ran_by             TEXT NOT NULL,
    session_id         TEXT NOT NULL,
    CHECK (how <> 'executed' OR environment_digest IS NOT NULL)
);

CREATE TABLE artifacts (
    digest             TEXT PRIMARY KEY,
    size_bytes         INTEGER NOT NULL,
    media_type         TEXT,
    storage            TEXT NOT NULL CHECK (storage IN ('inline','file','locator')),
    locator            TEXT,
    made_by_command    TEXT,
    made_from          TEXT,
    environment        TEXT,
    environment_digest TEXT,
    recorded_at        TEXT NOT NULL,
    recorded_by        TEXT NOT NULL,
    session_id         TEXT NOT NULL
);

CREATE TABLE triage (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id TEXT NOT NULL REFERENCES hypotheses(id),
    cost          TEXT NOT NULL
                  CHECK (cost IN ('cheap','moderate','expensive')),
    consequence   TEXT NOT NULL
                  CHECK (consequence IN ('decisive','narrowing','minor')),
    reason        TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    recorded_at   TEXT NOT NULL,
    recorded_by   TEXT NOT NULL,
    session_id    TEXT NOT NULL
);

CREATE INDEX triage_by_hypothesis ON triage(hypothesis_id, seq DESC);

CREATE TABLE artifact_bytes (
    digest TEXT PRIMARY KEY REFERENCES artifacts(digest),
    bytes  BLOB NOT NULL
);

CREATE TABLE purges (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    digest    TEXT NOT NULL REFERENCES artifacts(digest),
    reason    TEXT NOT NULL,
    purged_at TEXT NOT NULL,
    purged_by TEXT NOT NULL
);

CREATE TABLE leases (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    resource   TEXT NOT NULL,
    parent_seq INTEGER NOT NULL,
    holder     TEXT NOT NULL,
    session_id TEXT NOT NULL,
    taken_at   TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE UNIQUE INDEX ux_lease_chain ON leases(resource, parent_seq);

CREATE TABLE lease_releases (
    lease_seq   INTEGER PRIMARY KEY REFERENCES leases(seq),
    released_at TEXT NOT NULL,
    released_by TEXT NOT NULL
);

CREATE TABLE contradictions (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_a     TEXT NOT NULL REFERENCES claims(id),
    claim_b     TEXT NOT NULL REFERENCES claims(id),
    reason      TEXT NOT NULL,
    declared_at TEXT NOT NULL,
    declared_by TEXT NOT NULL,
    session_id  TEXT NOT NULL
);

CREATE TABLE retractions (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id       TEXT NOT NULL REFERENCES claims(id),
    because        TEXT NOT NULL
                   CHECK (because IN ('failing_run','contradicting_claim','withdrawn')),
    run_seq        INTEGER REFERENCES runs(seq),
    other_claim_id TEXT REFERENCES claims(id),
    reason         TEXT NOT NULL,
    retracted_at   TEXT NOT NULL,
    retracted_by   TEXT NOT NULL,
    session_id     TEXT NOT NULL
);

CREATE TABLE readbacks (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id   TEXT NOT NULL REFERENCES claims(id),
    usable     INTEGER NOT NULL CHECK (usable IN (0, 1)),
    note       TEXT,
    read_at    TEXT NOT NULL,
    read_by    TEXT NOT NULL,
    session_id TEXT NOT NULL
);

CREATE TABLE supersessions (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    old_claim_id TEXT NOT NULL REFERENCES claims(id),
    new_claim_id TEXT NOT NULL REFERENCES claims(id),
    reason       TEXT NOT NULL,
    declared_at  TEXT NOT NULL,
    declared_by  TEXT NOT NULL,
    session_id   TEXT NOT NULL,
    CHECK (old_claim_id <> new_claim_id)
);
CREATE UNIQUE INDEX ux_supersession_once
    ON supersessions(old_claim_id, new_claim_id, declared_by);

CREATE TABLE merges (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    alias      TEXT NOT NULL,
    survivor   TEXT NOT NULL,
    reason     TEXT NOT NULL,
    merged_at  TEXT NOT NULL,
    merged_by  TEXT NOT NULL,
    session_id TEXT NOT NULL,
    CHECK (alias <> survivor)
);

CREATE TABLE merge_retractions (
    merge_seq    INTEGER PRIMARY KEY REFERENCES merges(seq),
    reason       TEXT NOT NULL,
    retracted_at TEXT NOT NULL,
    retracted_by TEXT NOT NULL
);

-- Entry walks every Claim bearing on one Hypothesis and asks a few questions
-- about each. Without these every one of those questions scanned a whole
-- table, so entry cost the square of the store: 13 s at 800 Claims.
CREATE INDEX proofs_by_claim ON proofs(claim_id);
CREATE INDEX runs_by_proof ON runs(proof_id, seq);
CREATE INDEX relevances_by_hypothesis ON relevances(hypothesis_id, claim_id);
CREATE INDEX retractions_by_claim ON retractions(claim_id);
CREATE INDEX readbacks_by_claim ON readbacks(claim_id, read_by);
CREATE INDEX supersessions_by_old_claim ON supersessions(old_claim_id);
CREATE INDEX contradictions_by_claim ON contradictions(claim_a, claim_b);
CREATE INDEX merges_by_alias ON merges(alias, seq DESC);

"""

PROVENANCE_SCHEMA = (
    """CREATE TABLE claim_assertions (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id      TEXT NOT NULL REFERENCES claims(id),
    proof_id      TEXT REFERENCES proofs(id),
    hypothesis_id TEXT REFERENCES hypotheses(id),
    direction     TEXT CHECK (direction IN ('supports','refutes','neutral')),
    search_token  TEXT NOT NULL REFERENCES searches(token),
    body          TEXT,
    recorded_at   TEXT NOT NULL,
    recorded_by   TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    legacy        INTEGER NOT NULL CHECK (legacy IN (0, 1))
)""",
    "CREATE INDEX assertions_by_claim ON claim_assertions(claim_id, seq)",
    """CREATE TABLE artifact_observations (
    seq                INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_digest    TEXT NOT NULL REFERENCES artifacts(digest),
    source_path        TEXT,
    media_type         TEXT,
    made_by_command    TEXT,
    made_from          TEXT,
    environment        TEXT,
    environment_digest TEXT,
    recorded_at        TEXT NOT NULL,
    recorded_by        TEXT NOT NULL,
    session_id         TEXT NOT NULL,
    legacy             INTEGER NOT NULL CHECK (legacy IN (0, 1))
)""",
    "CREATE INDEX observations_by_artifact ON artifact_observations(artifact_digest, seq)",
)
SCHEMA += "\n".join(statement + ";" for statement in PROVENANCE_SCHEMA)

RECEIPT_SCHEMA = """CREATE TABLE record_receipts (
    search_token   TEXT NOT NULL PRIMARY KEY REFERENCES searches(token),
    request_digest TEXT
)"""
SCHEMA += RECEIPT_SCHEMA + ";\n"


def _append_guards(table):
    return tuple(
        "CREATE TRIGGER no_%s_%s BEFORE %s ON %s "
        "BEGIN SELECT RAISE(ABORT, '%s is append-only'); END"
        % (verb.lower(), table, verb, table, table)
        for verb in ("UPDATE", "DELETE")
    )


#: Scripts that carry an older store forward, keyed by the version they produce.
#: A store opened at a lower version runs every pending script in order, inside
#: one transaction, so a half-applied schema cannot survive a crash.
MIGRATIONS = {
    5: (RECEIPT_SCHEMA,) + _append_guards("record_receipts") + (
        """INSERT INTO record_receipts(search_token)
        SELECT DISTINCT search_token FROM claim_assertions""",
    ),
    4: PROVENANCE_SCHEMA + _append_guards("claim_assertions") + _append_guards(
        "artifact_observations"
    ) + (
        """INSERT INTO claim_assertions
        (claim_id, search_token, body, recorded_at, recorded_by, session_id, legacy)
        SELECT c.id, c.search_token, p.body, c.created_at, c.created_by, c.session_id, 1
        FROM claims c LEFT JOIN phrasings p ON p.claim_id = c.id AND p.parent_seq = 0""",
        """INSERT INTO artifact_observations
        (artifact_digest, source_path, media_type, made_by_command, made_from, environment,
         environment_digest, recorded_at, recorded_by, session_id, legacy)
        SELECT digest, locator, media_type, made_by_command, made_from, environment,
               environment_digest, recorded_at, recorded_by, session_id, 1
        FROM artifacts""",
    ),
    3: (
        "CREATE INDEX proofs_by_claim ON proofs(claim_id)",
        "CREATE INDEX runs_by_proof ON runs(proof_id, seq)",
        "CREATE INDEX relevances_by_hypothesis ON relevances(hypothesis_id, claim_id)",
        "CREATE INDEX retractions_by_claim ON retractions(claim_id)",
        "CREATE INDEX readbacks_by_claim ON readbacks(claim_id, read_by)",
        "CREATE INDEX supersessions_by_old_claim ON supersessions(old_claim_id)",
        "CREATE INDEX contradictions_by_claim ON contradictions(claim_a, claim_b)",
        "CREATE INDEX merges_by_alias ON merges(alias, seq DESC)",
    ),
    2: (
        """CREATE TABLE triage (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id TEXT NOT NULL REFERENCES hypotheses(id),
    cost          TEXT NOT NULL
                  CHECK (cost IN ('cheap','moderate','expensive')),
    consequence   TEXT NOT NULL
                  CHECK (consequence IN ('decisive','narrowing','minor')),
    reason        TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    recorded_at   TEXT NOT NULL,
    recorded_by   TEXT NOT NULL,
    session_id    TEXT NOT NULL
)""",
        "CREATE INDEX triage_by_hypothesis ON triage(hypothesis_id, seq DESC)",
        "CREATE TRIGGER no_update_triage BEFORE UPDATE ON triage "
        "BEGIN SELECT RAISE(ABORT, 'triage is append-only'); END",
        "CREATE TRIGGER no_delete_triage BEFORE DELETE ON triage "
        "BEGIN SELECT RAISE(ABORT, 'triage is append-only'); END",
    ),
}

#: How a triaged Hypothesis is ordered. Decisive first, because a question that
#: can kill a line should be answered before the line is built on. Cheapest
#: first within that, because the cheap decisive check is the one that pays.
CONSEQUENCE_ORDER = ("decisive", "narrowing", "minor")
COST_ORDER = ("cheap", "moderate", "expensive")


def _guards() -> str:
    lines = []
    for table in APPEND_ONLY:
        lines.extend(statement + ";" for statement in _append_guards(table))
    lines.append(
        "CREATE TRIGGER no_update_artifact_bytes BEFORE UPDATE ON artifact_bytes "
        "BEGIN SELECT RAISE(ABORT, 'artifact_bytes is write-once'); END;"
    )
    return "\n".join(lines)


def canonical(form: str, body) -> str:
    """The text an id is taken from.

    Prose folds case and whitespace, so two Agents typing the same sentence land
    on one Claim. Structured Forms are re-serialised with sorted keys for the
    same reason.
    """
    if form not in FORMS:
        raise UnknownForm(form)
    if form == "prose":
        return " ".join(str(body).lower().split()).rstrip(".")
    if isinstance(body, str):
        body = json.loads(body)
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _digest(prefix: str, text: str) -> str:
    return "%s_%s" % (prefix, hashlib.sha256(text.encode("utf-8")).hexdigest()[:ID_LENGTH])


def claim_id(form: str, body, names=()) -> str:
    """What makes two writings the same Claim.

    The body alone is not enough. A quantity's body carries numbers and no
    subject, so two measurements of different things hashed alike, merged into
    one row, and merged their Canonical Names onto it. The Names say what the
    Claim is about, so they belong in its identity.

    This narrows ADR 0003. Splitting two Claims that are really one is a visible
    duplicate the search gate exists to catch. Merging two Claims that are
    really two is silent, and append-only makes it permanent.
    """
    subject = "\n".join(sorted(str(name) for name in names))
    return _digest("c", "%s\n%s\n%s" % (form, canonical(form, body), subject))


def hypothesis_id(statement: str) -> str:
    return _digest("h", canonical("prose", statement))


def proof_id(claim: str, kind: str, body) -> str:
    if isinstance(body, str):
        body = json.loads(body)
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return _digest("p", "%s\n%s\n%s" % (claim, kind, payload))


def _as_text(form: str, body) -> str:
    if form == "prose" or isinstance(body, str):
        return str(body)
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


class Ledger(Projections):
    """One research project's store.

    Writing lives here. Reading lives in `Projections`, mixed in above, because
    the two halves answer to different rules: a write appends and arbitrates a
    race, a read stays bounded however large the store grows.
    """

    #: Bytes at or below this size live in the database.
    INLINE_LIMIT = 1 << 20
    #: Bytes above this size are never copied; the store keeps a hash and a locator.
    COPY_LIMIT = 100 << 20
    #: How long a search stands behind a write.
    TOKEN_TTL_SECONDS = 900

    def __init__(self, connection: sqlite3.Connection, path: Path):
        self._conn = connection
        self._path = Path(path)
        self._objects = Path(str(path) + ".objects")
        # Held for this object's life, which in the command line is one
        # command. A long-lived process would need it cleared when the
        # repository moves.
        self._env_cache = {}
        self.inline_limit = self.INLINE_LIMIT
        self.copy_limit = self.COPY_LIMIT
        self.token_ttl_seconds = self.TOKEN_TTL_SECONDS

    # -- opening -----------------------------------------------------------

    @classmethod
    def create(cls, path) -> "Ledger":
        path = Path(path)
        connection = cls._connect(path)
        try:
            # One transaction. A commit per statement flushes the disk each
            # time, which took 6 seconds on a spinning disk, and a crash
            # between two of them left a store that could not be opened.
            connection.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + _guards())
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, %s)" % STAMP,
                (SCHEMA_VERSION,),
            )
            connection.execute("COMMIT")
        except BaseException:
            connection.close()  # Closing rolls back what was not committed.
            raise
        return cls(connection, path)

    @classmethod
    def open(cls, path) -> "Ledger":
        path = Path(path)
        if not path.exists():
            raise LedgerError(
                "no ledger at %s; check the path, or run init to start one" % path
            )
        connection = cls._connect(path)
        found = connection.execute(
            "SELECT MAX(version) AS version FROM schema_migrations"
        ).fetchone()["version"]
        if found is None:
            raise LedgerError("%s holds no schema version" % path)
        if found > SCHEMA_VERSION:
            raise LedgerError(
                "%s was written by schema version %d; this code speaks %d"
                % (path, found, SCHEMA_VERSION)
            )
        if found < SCHEMA_VERSION:
            cls._migrate(connection, found)
        return cls(connection, path)

    @staticmethod
    def _migrate(connection: sqlite3.Connection, found: int) -> None:
        pending = sorted(v for v in MIGRATIONS if v > found)
        missing = [v for v in range(found + 1, SCHEMA_VERSION + 1) if v not in MIGRATIONS]
        if missing:
            raise LedgerError(
                "no migration to schema version %s; this store cannot be carried forward"
                % ", ".join(str(v) for v in missing)
            )
        connection.execute("BEGIN IMMEDIATE")
        try:
            current = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            for version in pending:
                if version <= current:
                    continue
                for statement in MIGRATIONS[version]:
                    connection.execute(statement)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, %s)" % STAMP,
                    (version,),
                )
        except Exception:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")

    @staticmethod
    def _connect(path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(str(path), isolation_level=None, timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        # Stated, not inherited. A commit costs 0.24 ms here and NORMAL saves
        # none of it, because macOS fsync does not flush the drive cache. See
        # RESULT.md. Anyone who changes this should have that number in hand.
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def close(self) -> None:
        self._conn.close()

    @property
    def connection(self) -> sqlite3.Connection:
        """For tests and read-only inspection."""
        return self._conn

    # -- transactions ------------------------------------------------------

    @contextmanager
    def _write(self, agent, session=_NO_SESSION_FIELD):
        _check_writer(agent, session)
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except sqlite3.IntegrityError as error:
            self._conn.execute("ROLLBACK")
            if "UNIQUE constraint failed" in str(error):
                raise Conflict(str(error))
            raise
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")

    # -- hypotheses --------------------------------------------------------

    def add_hypothesis(self, statement: str, falsifier: str, agent: str, session: str) -> str:
        for field, value in (("statement", statement), ("falsifier", falsifier)):
            if not isinstance(value, str) or not value.strip():
                raise Invalid("a hypothesis needs a nonblank %s" % field)
        identifier = hypothesis_id(statement)
        with self._write(agent, session) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO hypotheses"
                "(id, statement, falsifier, created_at, created_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (identifier, statement, falsifier, agent, session),
            )
            conn.execute(
                "INSERT OR IGNORE INTO hypothesis_status"
                "(hypothesis_id, parent_seq, status, declared_at, declared_by, session_id) "
                "VALUES (?, 0, 'open', %s, ?, ?)" % STAMP,
                (identifier, agent, session),
            )
        return identifier

    def declare_status(
        self,
        hypothesis: str,
        status: str,
        parent_seq: int,
        agent: str,
        session: str,
        reason: str = None,
        wake_when: str = None,
        wake_check: str = None,
    ) -> int:
        if status in ("supported", "refuted", "withdrawn") and not (reason or "").strip():
            raise Invalid("a %s declaration needs a reason" % status)
        if status == "deferred" and not (wake_when and wake_check):
            raise Invalid(
                "a deferred hypothesis needs a wake condition and a cheap way to test it; "
                "deferral without one is abandonment with better manners"
            )
        if status == "deferred":
            problem = cannot_start(wake_check, self._path.parent)
            if problem:
                raise Invalid(
                    "this wake check cannot run: %s. Name one program, or write "
                    "sh -c \"...\" for a shell line. If you wait for a person, test for the "
                    "file that will hold the answer: test -f answer.md" % problem
                )
        with self._write(agent, session) as conn:
            parent = self.status(hypothesis)
            if parent is None or parent["seq"] != parent_seq:
                raise Conflict(
                    "status %r is not current for hypothesis %s" % (parent_seq, hypothesis)
                )
            if status in ("supported", "refuted"):
                computed = self.dossier(hypothesis, cap=0)["computed_state"]
                if computed != status:
                    raise Conflict(
                        "hypothesis %s cannot be declared %s: qualifying evidence reads %s"
                        % (hypothesis, status, computed)
                    )
            cursor = conn.execute(
                "INSERT INTO hypothesis_status"
                "(hypothesis_id, parent_seq, status, reason, wake_when, wake_check,"
                " declared_at, declared_by, session_id) "
                "VALUES (?, ?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (hypothesis, parent_seq, status, reason, wake_when, wake_check, agent, session),
            )
            return cursor.lastrowid

    def triage(
        self,
        hypothesis: str,
        cost: str,
        consequence: str,
        reason: str,
        agent: str,
        session: str,
    ) -> int:
        """Judge what a Hypothesis costs to check and what refuting it settles.

        Both judgements are guesses, so both carry a reason and neither
        overwrites the last one. A store that only kept the newest judgement
        would lose the fact that somebody changed their mind, which is the part
        a later Agent needs.
        """
        if cost not in COST_ORDER:
            raise Invalid(
                "cost is one of %s; %r says nothing an ordering can use"
                % (", ".join(COST_ORDER), cost)
            )
        if consequence not in CONSEQUENCE_ORDER:
            raise Invalid(
                "consequence is one of %s; %r says nothing an ordering can use"
                % (", ".join(CONSEQUENCE_ORDER), consequence)
            )
        if not (reason or "").strip():
            raise Invalid(
                "a triage needs the reason behind it; a rank with no reason "
                "cannot be argued with later"
            )
        with self._write(agent, session) as conn:
            known = conn.execute(
                "SELECT 1 FROM hypotheses WHERE id = ?", (hypothesis,)
            ).fetchone()
            if known is None:
                raise Conflict("no hypothesis %s" % hypothesis)
            state = conn.execute(
                "SELECT status FROM hypothesis_status WHERE hypothesis_id = ? "
                "ORDER BY seq DESC LIMIT 1",
                (hypothesis,),
            ).fetchone()
            if state is not None and state["status"] in ("supported", "refuted", "withdrawn"):
                raise Conflict(
                    "hypothesis %s is %s; ordering a settled question wastes the queue"
                    % (hypothesis, state["status"])
                )
            cursor = conn.execute(
                "INSERT INTO triage"
                "(hypothesis_id, cost, consequence, reason,"
                " recorded_at, recorded_by, session_id) "
                "VALUES (?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (hypothesis, cost, consequence, reason, agent, session),
            )
            return cursor.lastrowid

    def latest_triage(self, hypothesis: str):
        return self._conn.execute(
            "SELECT * FROM triage WHERE hypothesis_id = ? ORDER BY seq DESC LIMIT 1",
            (hypothesis,),
        ).fetchone()

    def queue(self, limit: int = 20) -> dict:
        """What to check next, and what nobody has judged yet.

        Decisive before narrowing, and cheap before expensive within that. The
        cheap decisive check is the one that stops a month of work, so it goes
        first; an expensive decisive check still outranks a cheap minor one,
        because refining a line before knowing it is alive is the more
        expensive mistake.

        Untriaged Hypotheses are listed apart rather than ranked last. An
        ordering cannot place a question nobody has judged, and pretending
        otherwise buries it.
        """
        ranked, unjudged = self._unsettled()
        return {
            "next": ranked[:limit],
            "unjudged": unjudged[:limit],
            "ranked_total": len(ranked),
            "unjudged_total": len(unjudged),
        }

    def _unsettled(self):
        """The open and deferred Hypotheses: those in order, and those unjudged."""
        rows = self._conn.execute(
            "SELECT h.id AS id, h.statement AS statement, s.status AS status "
            "FROM hypotheses h "
            "JOIN hypothesis_status s ON s.seq = ("
            "  SELECT seq FROM hypothesis_status WHERE hypothesis_id = h.id"
            "  ORDER BY seq DESC LIMIT 1) "
            "WHERE s.status IN ('open','deferred')"
        ).fetchall()

        ranked, unjudged = [], []
        for row in rows:
            judged = self.latest_triage(row["id"])
            entry = {
                "hypothesis": row["id"],
                "statement": row["statement"],
                "status": row["status"],
            }
            if judged is None:
                unjudged.append(entry)
                continue
            entry.update(
                cost=judged["cost"],
                consequence=judged["consequence"],
                reason=judged["reason"],
                judged_at=judged["recorded_at"],
                judged_by=judged["recorded_by"],
            )
            ranked.append(entry)

        ranked.sort(
            key=lambda e: (
                CONSEQUENCE_ORDER.index(e["consequence"]),
                COST_ORDER.index(e["cost"]),
                e["hypothesis"],
            )
        )
        unjudged.sort(key=lambda e: e["hypothesis"])
        return ranked, unjudged

    def status(self, hypothesis: str):
        return self._conn.execute(
            "SELECT * FROM hypothesis_status WHERE hypothesis_id = ? "
            "ORDER BY seq DESC LIMIT 1",
            (hypothesis,),
        ).fetchone()

    # -- claims ------------------------------------------------------------

    def search(self, query: str, agent: str, session: str, names=(), limit: int = SEARCH_LIMIT):
        """Find what the ledger already says, by words and by names.

        A save searches for itself (ADR 0020). This is for an Agent that wants
        to know before it starts to test something. `record` still takes the
        token this returns, for callers written when it was required.
        """
        candidates = self._candidates(query, names, limit=limit)
        token = "t_%s" % secrets.token_hex(8)
        with self._write(agent, session) as conn:
            self._insert_search(conn, token, query, candidates, agent, session)
        return {"token": token, "candidates": candidates}

    @staticmethod
    def _insert_search(conn, token, query, candidates, agent, session) -> None:
        conn.execute(
            "INSERT INTO searches(token, query, candidates, made_at, made_by, session_id) "
            "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
            (token, query, json.dumps(candidates), agent, session),
        )

    def _candidates(self, query: str, names=(), leave_out: str = None,
                    limit: int = SEARCH_LIMIT) -> list:
        """The Claims that share two words or one name with this, closest first."""
        wanted = search_words(query)
        named = set(names)
        claims = self._conn.execute(
            "SELECT c.id AS id, c.form AS form, c.restatement AS restatement, "
            "p.body AS body FROM claims c "
            "JOIN phrasings p ON p.claim_id = c.id "
            "WHERE p.seq = (SELECT MAX(seq) FROM phrasings WHERE claim_id = c.id)"
        )
        # Read names while the Claim cursor holds its snapshot.
        name_matches = Counter()
        if named:
            name_matches.update(
                row["claim_id"]
                for row in self._conn.execute("SELECT claim_id, name FROM claim_names")
                if row["name"] in named
            )
        candidates = []
        for row in claims:
            if row["id"] == leave_out:
                continue
            # Both, because a quantity is findable by its sentence and by the
            # names inside its JSON, and a searcher knows only one of them.
            shared_words = len(
                wanted & (search_words(row["body"]) | search_words(row["restatement"] or ""))
            )
            shared_names = name_matches[row["id"]]
            if shared_words >= 2 or shared_names >= 1:
                candidates.append(
                    {
                        "claim": row["id"],
                        "body": readable(row["form"], row["restatement"], row["body"]),
                        "stated": row["body"],
                        "shared_words": shared_words,
                        "shared_names": shared_names,
                    }
                )
        candidates.sort(key=lambda item: (-item["shared_words"] - item["shared_names"], item["claim"]))
        return [dict(item, state=self.claim_state(item["claim"])) for item in candidates[:limit]]

    def similar_to(self, claim: dict) -> list:
        """What a save of this Claim would show, without saving it."""
        ready = self._prepare(claim)
        return self._similar(ready["claim"], self._candidates_for(ready))

    def _candidates_for(self, ready: dict) -> list:
        return self._candidates(
            readable(ready["form"], ready.get("restatement"), ready["text"]),
            ready["names"], leave_out=ready["claim"],
        )

    @staticmethod
    def _similar(claim: str, candidates) -> list:
        return [
            {"claim": item["claim"], "body": item["body"], "state": item["state"],
             "similar_to": claim}
            for item in candidates[:SIMILAR_SHOWN]
        ]

    def record(
        self,
        form: str,
        body,
        falsifier: str,
        names,
        proof: dict,
        relevance: dict,
        agent: str,
        session: str,
        token: str = None,
        restatement: str = None,
        verdict: str = None,
        note: str = None,
    ) -> str:
        """Write one Claim with its first Proof and Relevance, or write nothing.

        This is the only door into the store for a Claim. It commits at the
        moment of the observation, because a session that runs out of context
        never reaches a closing write-back step.
        """
        written = self.record_many(
            [
                {
                    "form": form,
                    "body": body,
                    "falsifier": falsifier,
                    "names": names,
                    "proof": proof,
                    "relevance": relevance,
                    "token": token,
                    "restatement": restatement,
                    "verdict": verdict,
                    "note": note,
                }
            ],
            agent=agent,
            session=session,
        )
        return written[0]

    def record_many(self, claims, agent: str, session: str):
        """The ids of the Claims that `save_many` writes."""
        return [saved["claim"] for saved in self.save_many(claims, agent, session)]

    def save_many(self, claims, agent: str, session: str) -> list:
        """Write several Claims in one transaction, or write none of them.

        Same door as `record`, which calls this with a list of one. A batch
        exists because the experiment measured 217 ms of python startup per
        Claim and one commit per Claim on top, and a session that records
        twenty observations should pay both once.

        Every Claim is checked before any is written, so a batch that would be
        refused leaves nothing behind.

        The store searches for each Claim inside this transaction, just before
        it writes. Only one writer holds the lock, so of two Agents saving one
        finding at once, the later is always shown the earlier (ADR 0020).
        """
        prepared = [self._prepare(claim) for claim in claims]
        with self._write(agent, session) as conn:
            return [self._save(conn, ready, agent, session) for ready in prepared]

    def _save(self, conn, ready: dict, agent: str, session: str) -> dict:
        self._refuse_a_quiet_overwrite(conn, ready)
        token = ready.get("token")
        if token is None:
            search = self._saved_before(ready, agent, session)
            fresh = search is None
            if fresh:
                search = token = "s_%s" % secrets.token_hex(8)
        else:
            fresh = self._consume_search(conn, ready, agent, session)
            search = "%s_save" % token
        if fresh:
            query = readable(ready["form"], ready.get("restatement"), ready["text"])
            self._insert_search(
                conn, search, query, self._candidates_for(ready), agent, session)
            self._insert(conn, dict(ready, token=token), agent, session)
        run = None
        if ready.get("verdict") is not None:
            run = self._insert_verdict(
                conn, ready["proof_key"], ready["verdict"], ready["note"], None, agent, session,
                once=True)
        # Read back what the save stored, so sending it again answers the same.
        stored = conn.execute(
            "SELECT candidates FROM searches WHERE token = ?", (search,)).fetchone()
        return {
            "claim": ready["claim"], "proof": ready["proof_key"], "run": run,
            "similar": self._similar(
                ready["claim"],
                [row for row in json.loads(stored["candidates"]) if "state" in row]
                if stored else []),
        }

    def _saved_before(self, ready: dict, agent: str, session: str):
        """The search behind an identical save by this Agent in this Session."""
        row = self._conn.execute(
            "SELECT search_token FROM claim_assertions WHERE claim_id = ? AND proof_id = ? "
            "AND hypothesis_id = ? AND direction = ? AND body = ? "
            "AND recorded_by = ? AND session_id = ? ORDER BY seq LIMIT 1",
            (ready["claim"], ready["proof_key"], ready["hypothesis"], ready["direction"],
             ready["text"], agent, session),
        ).fetchone()
        if row is None:
            return None
        # A save with a token of its own keeps the ledger's search beside it.
        token = row["search_token"]
        return token if token.startswith("s_") else "%s_save" % token

    @staticmethod
    def _refuse_a_quiet_overwrite(conn, ready: dict) -> None:
        """Say so when a second write disagrees with the Claim already there.

        The insert ignores a conflict, which kept a retry free and also threw
        away a second writer's Falsifier and Restatement without a word. Same
        values stay free. Different values are refused, with the difference in
        the message.
        """
        held = conn.execute(
            "SELECT falsifier, restatement FROM claims WHERE id = ?", (ready["claim"],)
        ).fetchone()
        if held is None:
            return
        for field in ("falsifier", "restatement"):
            mine = ready.get(field)
            theirs = held[field]
            if mine is not None and theirs is not None and mine != theirs:
                raise Invalid(
                    "claim %s already holds the %s %r, and yours says %r; "
                    "reword one of them or write a separate claim"
                    % (ready["claim"], field, theirs, mine)
                )

    @staticmethod
    def _prepare(claim: dict) -> dict:
        """Check one Claim and work out its ids, touching no connection."""
        form = claim["form"]
        body = claim["body"]
        proof = claim["proof"]
        relevance = claim["relevance"]
        check_claim(
            form=form,
            body=body,
            falsifier=claim["falsifier"],
            names=claim["names"],
            restatement=claim.get("restatement"),
        )
        kind = proof.get("kind")
        proof_body = proof.get("body")
        check_proof(kind, proof_body, proof.get("horizon_days"))
        check_relevance(relevance.get("direction"))

        if claim.get("verdict") is not None:
            check_verdict(kind, claim["verdict"], claim.get("note"))
        elif claim.get("note") is not None:
            raise Invalid("a note explains a verdict, and this holds no verdict")

        identifier = claim_id(form, body, claim["names"])
        return dict(
            claim,
            claim=identifier,
            text=_as_text(form, body),
            kind=kind,
            proof_body=proof_body,
            horizon=proof.get("horizon_days"),
            proof_key=proof_id(identifier, kind, proof_body),
            hypothesis=relevance.get("hypothesis"),
            direction=relevance["direction"],
        )

    def _insert(self, conn, ready: dict, agent: str, session: str) -> None:
        if conn.execute(
            "SELECT 1 FROM hypotheses WHERE id = ?", (ready["hypothesis"],)
        ).fetchone() is None:
            raise Invalid("no hypothesis %r in this ledger" % ready["hypothesis"])

        conn.execute(
            "INSERT OR IGNORE INTO claims"
            "(id, form, falsifier, restatement, search_token,"
            " created_at, created_by, session_id) "
            "VALUES (?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
            (ready["claim"], ready["form"], ready["falsifier"],
             ready.get("restatement"), ready["token"], agent, session),
        )
        conn.execute(
            "INSERT OR IGNORE INTO phrasings"
            "(claim_id, parent_seq, body, written_at, written_by, session_id) "
            "VALUES (?, 0, ?, %s, ?, ?)" % STAMP,
            (ready["claim"], ready["text"], agent, session),
        )
        for name in ready["names"]:
            conn.execute(
                "INSERT OR IGNORE INTO claim_names(claim_id, name) VALUES (?, ?)",
                (ready["claim"], name),
            )
        conn.execute(
            "INSERT OR IGNORE INTO proofs"
            "(id, claim_id, kind, body, horizon_days, added_at, added_by, session_id) "
            "VALUES (?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
            (ready["proof_key"], ready["claim"], ready["kind"],
             json.dumps(ready["proof_body"], sort_keys=True), ready["horizon"],
             agent, session),
        )
        conn.execute(
            "INSERT OR IGNORE INTO relevances"
            "(claim_id, hypothesis_id, direction, asserted_at, asserted_by, session_id) "
            "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
            (ready["claim"], ready["hypothesis"], ready["direction"], agent, session),
        )
        conn.execute(
            "INSERT INTO claim_assertions"
            "(claim_id, proof_id, hypothesis_id, direction, search_token, body,"
            " recorded_at, recorded_by, session_id, legacy) "
            "VALUES (?, ?, ?, ?, ?, ?, %s, ?, ?, 0)" % STAMP,
            (ready["claim"], ready["proof_key"], ready["hypothesis"], ready["direction"],
             ready["token"], ready["text"], agent, session),
        )

    def claim_assertions(self, claim):
        return list(self._conn.execute(
            "SELECT * FROM claim_assertions WHERE claim_id = ? ORDER BY seq", (claim,)
        ))

    def observe(
        self,
        form: str,
        body,
        falsifier: str,
        names,
        proof: dict,
        relevance: dict,
        agent: str,
        session: str,
        token: str = None,
        restatement: str = None,
        cwd=None,
        timeout: int = None,
        isolated: bool = False,
    ) -> dict:
        """Write a Claim and run its Proof in one call.

        A proved Claim used to cost two processes, `record` then `run`, and the
        experiment measured 217 ms of python startup in each. This makes it one.

        There is no verdict argument here either, for the reason in ADR 0007.
        The Claim is validated before anything executes, so a Claim the store
        would refuse never runs a command.
        """
        if proof.get("kind") != "execution":
            raise LedgerError(
                "only an execution proof can be observed; record a %s and attest it"
                % proof.get("kind")
            )
        check_timeout(timeout)
        check_proof("execution", proof.get("body"), proof.get("horizon_days"))
        self._watched(proof["body"], cwd)
        if isolated:
            self.review_execution("execution", proof["body"], cwd=cwd, timeout=timeout, isolated=True)
        saved = self.save_many([{
            "form": form, "body": body, "falsifier": falsifier, "names": names, "proof": proof,
            "relevance": relevance, "token": token, "restatement": restatement,
        }], agent=agent, session=session)[0]
        run = self.run(saved["proof"], agent=agent, session=session, cwd=cwd, timeout=timeout,
                       isolated=isolated)
        return dict(saved, run=run)

    def _consume_search(self, conn, ready: dict, agent: str, session: str) -> bool:
        """Return whether this transaction must write the Claim and provenance."""
        token = ready["token"]
        window = "%+d seconds" % -self.token_ttl_seconds
        found = conn.execute(
            "SELECT s.made_at > %s AS fresh, r.search_token AS used, r.request_digest "
            "FROM searches s LEFT JOIN record_receipts r ON r.search_token = s.token "
            "WHERE s.token = ? AND s.made_by = ? AND s.session_id = ?" % SHIFTED,
            (window, token, agent, session),
        ).fetchone()
        if found is None or (found["used"] is None and not found["fresh"]):
            raise StaleToken(
                "%r is not a fresh search by %s in session %s; leave the token out, because "
                "the ledger searches when you save" % (token, agent, session)
            )
        request = [
            ready["claim"], ready["form"], ready["text"], ready["falsifier"],
            sorted(ready["names"]), ready.get("restatement"), ready["kind"],
            ready["proof_body"], ready["horizon"], ready["hypothesis"], ready["direction"],
        ]
        if ready.get("verdict") is not None:
            request += [ready["verdict"], ready["note"]]
        encoded = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        if found["used"] is not None:
            if found["request_digest"] == digest:
                return False
            raise StaleToken("search token %r was already used; search again for a new write" % token)
        conn.execute(
            "INSERT INTO record_receipts(search_token, request_digest) VALUES (?, ?)",
            (token, digest),
        )
        return True

    def add_phrasing(
        self,
        claim: str,
        body,
        parent_seq: int,
        agent: str,
        session: str,
        reason: str,
    ) -> int:
        self._require_claims(claim)
        with self._write(agent, session) as conn:
            cursor = conn.execute(
                "INSERT INTO phrasings"
                "(claim_id, parent_seq, body, reason, written_at, written_by, session_id) "
                "VALUES (?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (claim, parent_seq, str(body), reason, agent, session),
            )
            return cursor.lastrowid

    def phrasings(self, claim: str):
        return list(
            self._conn.execute(
                "SELECT * FROM phrasings WHERE claim_id = ? ORDER BY seq", (claim,)
            )
        )

    # -- relevances --------------------------------------------------------

    def add_relevance(
        self, claim: str, hypothesis: str, direction: str, agent: str, session: str
    ) -> None:
        check_relevance(direction)
        for table, identifier in (("claims", claim), ("hypotheses", hypothesis)):
            if self._conn.execute(
                "SELECT 1 FROM %s WHERE id = ?" % table, (identifier,)
            ).fetchone() is None:
                raise LedgerError("no %s %r in this ledger" % (table[:-1], identifier))
        with self._write(agent, session) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO relevances"
                "(claim_id, hypothesis_id, direction, asserted_at, asserted_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (claim, hypothesis, direction, agent, session),
            )

    # -- leases ------------------------------------------------------------

    def take_lease(self, resource: str, holder: str, session: str, seconds: int) -> int:
        modifier = "%+d seconds" % seconds
        with self._write(holder, session) as conn:
            tip = conn.execute(
                "SELECT l.seq, l.holder, l.expires_at, r.lease_seq AS released "
                "FROM leases l LEFT JOIN lease_releases r ON r.lease_seq = l.seq "
                "WHERE l.resource = ? ORDER BY l.seq DESC LIMIT 1",
                (resource,),
            ).fetchone()
            parent = 0
            if tip is not None:
                parent = tip["seq"]
                live = conn.execute(
                    "SELECT ? > %s AS live" % STAMP, (tip["expires_at"],)
                ).fetchone()["live"]
                if tip["released"] is None and live:
                    raise LeaseHeld(
                        "%s is held by %s until %s" % (resource, tip["holder"], tip["expires_at"])
                    )
            cursor = conn.execute(
                "INSERT INTO leases"
                "(resource, parent_seq, holder, session_id, taken_at, expires_at) "
                "VALUES (?, ?, ?, ?, %s, %s)" % (STAMP, SHIFTED),
                (resource, parent, holder, session, modifier),
            )
            return cursor.lastrowid

    def release_lease(self, lease_seq: int, agent: str) -> None:
        with self._write(agent) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO lease_releases(lease_seq, released_at, released_by) "
                "VALUES (?, %s, ?)" % STAMP,
                (lease_seq, agent),
            )

    def live_lease(self, resource: str):
        return self._conn.execute(
            "SELECT l.* FROM leases l LEFT JOIN lease_releases r ON r.lease_seq = l.seq "
            "WHERE l.resource = ? AND r.lease_seq IS NULL AND l.expires_at > %s "
            "ORDER BY l.seq DESC LIMIT 1" % STAMP,
            (resource,),
        ).fetchone()

    def live_leases(self):
        """Every Lease still held, across the store. The mirror of the next one."""
        return list(
            self._conn.execute(
                "SELECT l.* FROM leases l LEFT JOIN lease_releases r ON r.lease_seq = l.seq "
                "WHERE r.lease_seq IS NULL AND l.expires_at > %s ORDER BY l.seq" % STAMP
            )
        )

    def abandoned_leases(self):
        return list(
            self._conn.execute(
                "SELECT l.* FROM leases l LEFT JOIN lease_releases r ON r.lease_seq = l.seq "
                "WHERE r.lease_seq IS NULL AND l.expires_at <= %s ORDER BY l.seq" % STAMP
            )
        )

    # -- judgements --------------------------------------------------------

    def add_proof(self, claim: str, proof: dict, agent: str, session: str) -> str:
        """Attach another route to an existing Claim. Two routes are corroboration."""
        kind = proof.get("kind")
        body = proof.get("body")
        horizon = proof.get("horizon_days")
        check_proof(kind, body, horizon)
        if self._conn.execute("SELECT 1 FROM claims WHERE id = ?", (claim,)).fetchone() is None:
            raise LedgerError("no claim %s in this ledger" % claim)
        identifier = proof_id(claim, kind, body)
        with self._write(agent, session) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO proofs"
                "(id, claim_id, kind, body, horizon_days, added_at, added_by, session_id) "
                "VALUES (?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (identifier, claim, kind, json.dumps(body, sort_keys=True), horizon,
                 agent, session),
            )
        return identifier

    def retract(self, claim: str, because: str, reason: str, agent: str, session: str,
                run_seq: int = None, other_claim_id: str = None) -> int:
        """Withdraw a Claim, pointing at what made you.

        An unexplained retraction erases the record this store exists to keep,
        so the store demands one of three things it can follow.
        """
        if because not in ("failing_run", "contradicting_claim", "withdrawn"):
            raise Invalid(
                "a retraction cites a failing_run, a contradicting_claim, or is withdrawn"
            )
        if not reason or not reason.strip():
            raise Invalid("a retraction needs its reason in words")
        self._require_claims(claim)
        if because == "failing_run":
            if run_seq is None:
                raise Invalid("a retraction citing a failing run needs that run")
            run = self._conn.execute(
                "SELECT runs.verdict, proofs.claim_id FROM runs "
                "JOIN proofs ON proofs.id = runs.proof_id WHERE runs.seq = ?",
                (run_seq,),
            ).fetchone()
            if run is None:
                raise LedgerError("no run %s in this ledger" % run_seq)
            if run["claim_id"] != claim or run["verdict"] != "fail":
                raise LedgerError("run %s must have failed a proof of claim %s" % (run_seq, claim))
        if because == "contradicting_claim":
            if other_claim_id is None:
                raise Invalid("a retraction citing another claim needs that claim")
            if other_claim_id == claim or self._conn.execute(
                "SELECT 1 FROM contradictions "
                "WHERE (claim_a = ? AND claim_b = ?) OR (claim_a = ? AND claim_b = ?) "
                "LIMIT 1",
                (claim, other_claim_id, other_claim_id, claim),
            ).fetchone() is None:
                raise LedgerError(
                    "no declared contradiction between claims %s and %s" % (claim, other_claim_id)
                )

        with self._write(agent, session) as conn:
            cursor = conn.execute(
                "INSERT INTO retractions"
                "(claim_id, because, run_seq, other_claim_id, reason,"
                " retracted_at, retracted_by, session_id) "
                "VALUES (?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (claim, because, run_seq, other_claim_id, reason, agent, session),
            )
            return cursor.lastrowid

    def declare_contradiction(self, claim_a: str, claim_b: str, reason: str,
                              agent: str, session: str) -> int:
        if claim_a == claim_b:
            raise LedgerError("a claim cannot contradict itself")
        self._require_claims(claim_a, claim_b)
        with self._write(agent, session) as conn:
            cursor = conn.execute(
                "INSERT INTO contradictions"
                "(claim_a, claim_b, reason, declared_at, declared_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (claim_a, claim_b, reason, agent, session),
            )
            return cursor.lastrowid

    def readback(self, claim: str, usable: bool, agent: str, session: str,
                 note: str = None) -> int:
        """Record whether a later reader could act on this Claim."""
        if not usable and not (note and note.strip()):
            raise Invalid("say what you could not act on, or the report teaches nobody")
        self._require_claims(claim)
        with self._write(agent, session) as conn:
            cursor = conn.execute(
                "INSERT INTO readbacks(claim_id, usable, note, read_at, read_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (claim, 1 if usable else 0, note, agent, session),
            )
            return cursor.lastrowid

    def merge(self, alias: str, survivor: str, reason: str, agent: str, session: str) -> int:
        """Record that two Canonical Names meant one thing. Claims stay as written."""
        if alias == survivor:
            raise LedgerError("a name cannot merge into itself")
        if self.resolve_name(survivor) == alias:
            raise LedgerError(
                "%s already resolves to %s; merging back would close a loop" % (survivor, alias)
            )
        with self._write(agent, session) as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO merges"
                "(alias, survivor, reason, merged_at, merged_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (alias, survivor, reason, agent, session),
            )
            return cursor.lastrowid

    def retract_merge(self, merge_seq: int, reason: str, agent: str) -> None:
        if not reason or not reason.strip():
            raise Invalid("say why the merge was wrong, or the record teaches nobody")
        if self._conn.execute(
            "SELECT 1 FROM merges WHERE seq = ?", (merge_seq,)
        ).fetchone() is None:
            raise LedgerError("no merge %s in this ledger" % merge_seq)
        with self._write(agent) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO merge_retractions"
                "(merge_seq, reason, retracted_at, retracted_by) VALUES (?, ?, %s, ?)" % STAMP,
                (merge_seq, reason, agent),
            )

    # -- proofs and runs ---------------------------------------------------

    def proof(self, proof_id: str):
        return self._conn.execute(
            "SELECT * FROM proofs WHERE id = ?", (proof_id,)
        ).fetchone()

    def proofs_of(self, claim: str):
        return list(
            self._conn.execute(
                "SELECT * FROM proofs WHERE claim_id = ? ORDER BY added_at, id", (claim,)
            )
        )

    def runs(self, proof_id: str):
        return list(
            self._conn.execute(
                "SELECT * FROM runs WHERE proof_id = ? ORDER BY seq", (proof_id,)
            )
        )

    def run_row(self, seq: int):
        return self._conn.execute("SELECT * FROM runs WHERE seq = ?", (seq,)).fetchone()

    def fingerprint(self, inputs=(), tools=(), cwd=None, code=None, watch=None,
                    recorded_tools=None):
        """Overridable so a test can move the environment without moving a machine."""
        return environment_fingerprint(
            inputs=inputs, tools=tools, cwd=cwd, code=code, watch=watch,
            cache=self._env_cache, recorded_tools=recorded_tools,
        )

    def _watched(self, body, cwd=None) -> list:
        """The watched paths as the ledger's folder names them.

        A caller writes them from the folder where the command runs. A later
        check starts from the ledger's folder, so the Run keeps them that way.

        A path that is not there is refused. A run once recorded such a path as
        missing and passed. It then stayed fresh whatever the source did,
        because missing still matched missing.
        """
        folder = self._path.parent.resolve()
        start = Path(cwd).resolve() if cwd else folder
        given = [str(path) for path in body.get("watch", ())]
        gone = [path for path in given
                if not ((start / path).is_file() or (start / path).is_dir())]
        if gone:
            raise Invalid(
                "watch names %s, which is not in %s; watched paths start where the command "
                "runs, which is the ledger's folder unless you pass --cwd"
                % (", ".join(gone), start)
            )
        if start == folder:
            return given
        return [path if os.path.isabs(path) else os.path.relpath(start / path, folder)
                for path in given]

    def _code_file(self, path: str, captured: dict):
        """Where a file that a Run pinned is now, or None.

        A run with `--cwd sub` once held `sub/data.txt` and not where `sub` is.
        Look for those from the folder where the command ran, then from each
        folder above it. The oldest Runs do not say where they ran: for those,
        look in the ledger's folder, and then from where the reader stands. The
        hash still has to match, so a wrong file never makes a Run fresh.
        """
        ran_in = (captured.get("execution") or {}).get("cwd")
        above = (Path(ran_in), *Path(ran_in).parents) if ran_in else ()
        for folder in (*above, self._path.parent, Path.cwd()):
            if (folder / path).is_file():
                return folder / path
        return None

    def review_execution(self, kind, body, cwd=None, timeout=None, *, isolated=False, **scope):
        if kind != "execution":
            raise Invalid("only an execution proof can run")
        check_timeout(timeout)
        check_timeout(body.get("timeout_seconds"))
        seconds = timeout or body.get("timeout_seconds") or DEFAULT_TIMEOUT
        if isolated:
            if cwd is not None:
                raise Invalid("isolated execution uses /work as its working directory")
            request = dict(isolation.plan(body, seconds), database=str(self._path.resolve()),
                           proof_body=body, **scope)
            payload = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
            return {"execution": request, "approval": "sha256:" + hashlib.sha256(payload).hexdigest()}
        paths = self._watched(body, cwd)
        try:
            watched = watch_paths(paths, cwd=self._path.parent)
        except WatchTooLarge as error:
            raise Invalid(str(error)) from error
        return execution_review(
            body["command"], cwd or self._path.parent,
            seconds,
            database=str(self._path.resolve()), proof_body=body, watch=watched,
            tool_files=tool_files(body.get("tools", ()), cwd=Path.cwd()),
            **scope,
        )

    def run(self, proof_id: str, agent: str, session: str, cwd=None, timeout: int = None,
            require_lease: bool = True, *, isolated: bool = False):
        """Execute an execution Proof and record what happened.

        There is no verdict parameter, and there will not be one. An Agent that
        could state the verdict could state it without running anything, and
        nothing in the store would know. See docs/adr/0007.

        The fingerprint describes where the ledger lives, not where the command
        ran, so a later staleness check can recompute it without storing a path.
        """
        _check_writer(agent, session)
        row = self.proof(proof_id)
        if row is None:
            raise LedgerError("no proof %s in this ledger" % proof_id)
        if row["kind"] != "execution":
            raise LedgerError(
                "a %s proof is attested, not run: %s" % (row["kind"], proof_id)
            )

        body = json.loads(row["body"])
        inputs = list(body.get("inputs", ()))
        check_timeout(timeout)
        check_timeout(body.get("timeout_seconds"))
        timeout = timeout or body.get("timeout_seconds") or DEFAULT_TIMEOUT
        paths = self._watched(body, cwd)
        work_dir = Path(cwd) if cwd else self._path.parent
        sandbox = None
        if isolated:
            if cwd is not None:
                raise Invalid("isolated execution uses /work as its working directory")
            sandbox = isolation.plan(body, timeout)

        lease = None
        if require_lease:
            lease = self.take_lease("proof:%s" % proof_id, agent, session, seconds=timeout + 60)
        try:
            try:
                watched = watch_paths(paths, cwd=self._path.parent)
            except WatchTooLarge as error:
                watched = None
                too_large = str(error)
            else:
                too_large = None
            tool_cwd = str(Path.cwd())
            pinned_tools = tool_files(body.get("tools", ()), cwd=tool_cwd)
            record, digest = self.fingerprint(
                inputs=inputs,
                tools=body.get("tools", ()),
                cwd=self._path.parent,
                # Full paths, so that a reader in any folder finds the same files.
                code=(sandbox["runtime_files"] if sandbox
                      else code_in(body["command"], cwd=os.path.abspath(work_dir))),
                watch=watched,
            )
            if body.get("tools"):
                record["tool_cwd"] = tool_cwd
                record["tool_files"] = pinned_tools
            unusable = [] if sandbox else [
                problem for name in inputs if (problem := self._artifact_problem(name))
            ]
            result = None
            if too_large is not None:
                # A Proof that cannot be pinned cannot be tested, and an error
                # says so where a pass would have hidden it.
                verdict = "error"
                note = too_large
            elif unusable:
                verdict = "error"
                note = "; ".join(unusable)
            else:
                try:
                    result = (isolation.run(sandbox, self._read_isolated_input) if sandbox
                              else execute(body["command"], cwd=work_dir, timeout=timeout))
                    verdict, note = verdict_for(body["expect"], result, body.get("read"))
                except (Invalid, LedgerError, OSError) as error:
                    verdict, note = "error", str(error)

            output = None
            if result is not None:
                details = {
                    "cwd": sandbox["cwd"] if sandbox else str(work_dir.resolve()),
                    "mode": sandbox["mode"] if sandbox else "trusted-local",
                    "wall_seconds": result["wall_seconds"],
                    "exit_signal": -result["exit_code"] if (result["exit_code"] or 0) < 0 else None,
                    "stdout_bytes": result["stdout_bytes"],
                    "stderr_bytes": result["stderr_bytes"],
                    "output_limit_bytes": OUTPUT_LIMIT,
                    "error": result["error"],
                }
                for stream in ("stdout", "stderr"):
                    if not result[stream]:
                        continue
                    captured = self.add_bytes(
                        result[stream].encode("utf-8"), agent=agent, session=session,
                        media_type="text/plain", made_by_command=body["command"],
                        made_from=inputs, environment=record,
                    )
                    details[stream + "_digest"] = captured
                output = details.get("stdout_digest")
                record["execution"] = details

            with self._write(agent, session) as conn:
                cursor = conn.execute(
                    "INSERT INTO runs"
                    "(proof_id, how, verdict, exit_code, output_digest, inputs,"
                    " environment, environment_digest, note, ran_at, ran_by, session_id) "
                    "VALUES (?, 'executed', ?, ?, ?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
                    (
                        proof_id,
                        verdict,
                        result["exit_code"] if result else None,
                        output,
                        json.dumps(inputs),
                        json.dumps(record, sort_keys=True),
                        digest,
                        note,
                        agent,
                        session,
                    ),
                )
                seq = cursor.lastrowid
        finally:
            if lease is not None:
                self.release_lease(lease, agent)
        return self.run_row(seq)

    def attest(self, proof_id: str, verdict: str, agent: str, session: str, note: str,
               observed_at: str = None) -> int:
        """Record an Agent's judgement of a Proof no machine can run."""
        row = self.proof(proof_id)
        if row is None:
            raise LedgerError("no proof %s in this ledger" % proof_id)
        if row["kind"] == "execution":
            raise LedgerError(
                "an execution proof is run by the store, not attested: %s" % proof_id
            )
        check_verdict(row["kind"], verdict, note)
        with self._write(agent, session) as conn:
            return self._insert_verdict(
                conn, proof_id, verdict, note, observed_at, agent, session)["seq"]

    @staticmethod
    def _insert_verdict(conn, proof_id, verdict, note, observed_at, agent, session, once=False):
        """Write an attested Run. With `once`, an identical one already there is enough."""
        if once:
            held = conn.execute(
                "SELECT * FROM runs WHERE proof_id = ? AND how = 'attested' AND verdict = ? "
                "AND note = ? AND ran_by = ? AND session_id = ? ORDER BY seq LIMIT 1",
                (proof_id, verdict, note, agent, session),
            ).fetchone()
            if held is not None:
                return held
        cursor = conn.execute(
            "INSERT INTO runs"
            "(proof_id, how, verdict, note, observed_at, ran_at, ran_by, session_id) "
            "VALUES (?, 'attested', ?, ?, ?, %s, ?, ?)" % STAMP,
            (proof_id, verdict, note, observed_at, agent, session),
        )
        return conn.execute("SELECT * FROM runs WHERE seq = ?", (cursor.lastrowid,)).fetchone()

    def supersede(self, new_claim: str, old_claim: str, agent: str, session: str,
                  reason: str) -> int:
        """Say that a newer Claim replaces an older one.

        A circle would leave every Claim in it replaced and none standing, so
        the check runs inside the write, where no other Agent can add a link.
        """
        if not reason or not reason.strip():
            raise Invalid("a replacement needs its reason in words")
        if new_claim == old_claim:
            raise LedgerError("a claim cannot replace itself")
        self._require_claims(new_claim, old_claim)
        with self._write(agent, session) as conn:
            if old_claim in self._replaced_by(new_claim):
                raise LedgerError(
                    "%s already replaces %s, directly or through others; replacing it back "
                    "would close a circle and leave neither standing" % (old_claim, new_claim)
                )
            conn.execute(
                "INSERT OR IGNORE INTO supersessions"
                "(old_claim_id, new_claim_id, reason, declared_at, declared_by, session_id) "
                "VALUES (?, ?, ?, %s, ?, ?)" % STAMP,
                (old_claim, new_claim, reason, agent, session),
            )
            return conn.execute(
                "SELECT seq FROM supersessions "
                "WHERE old_claim_id = ? AND new_claim_id = ? AND declared_by = ?",
                (old_claim, new_claim, agent),
            ).fetchone()["seq"]

    def _replaced_by(self, claim: str) -> set:
        """Every Claim that replaces this one, directly or through others."""
        found, waiting = set(), [claim]
        while waiting:
            for row in self._conn.execute(
                "SELECT new_claim_id FROM supersessions WHERE old_claim_id = ?", (waiting.pop(),)
            ).fetchall():
                if row["new_claim_id"] not in found:
                    found.add(row["new_claim_id"])
                    waiting.append(row["new_claim_id"])
        return found

    def _require_claims(self, *claims) -> None:
        for claim in claims:
            if self.claim_row(claim) is None:
                raise LedgerError("no claim %s in this ledger" % claim)

    def superseded(self, claim: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM supersessions WHERE old_claim_id = ? LIMIT 1", (claim,)
            ).fetchone()
            is not None
        )

    def run_state(self, seq: int, memo: dict = None) -> dict:
        """Does this Run's verdict still apply?

        `memo` is a dict a caller passes when it asks about many Runs, so one
        read works each out once. Reading a Dossier asked twice for every Run,
        once through the grade and once for the stale list.
        """
        memo = {} if memo is None else memo
        if seq not in memo:
            memo[seq] = self._run_state(seq, memo)
        return memo[seq]

    def _run_state(self, seq: int, memo: dict) -> dict:
        """Does this Run's verdict still apply?

        Each Proof kind ages for its own reason, so each has its own rule and
        none inherits another's.
        """
        run = self.run_row(seq)
        if run is None:
            raise LedgerError("no run %s in this ledger" % seq)
        proof = self.proof(run["proof_id"])
        body = json.loads(proof["body"])
        age = self._conn.execute(
            "SELECT julianday('now') - julianday(?) AS days", (run["ran_at"],)
        ).fetchone()["days"]

        def answer(state, reason=None):
            return {"state": state, "reason": reason, "age_days": age}

        if proof["kind"] == "execution":
            for name in json.loads(run["inputs"] or "[]"):
                problem = self._artifact_problem(name)
                if problem:
                    return answer("stale", problem)

            # The code the Proof ran, checked before the general fingerprint so
            # the reason names the file rather than saying the environment moved.
            captured = json.loads(run["environment"] or "{}")
            execution = captured.get("execution") or {}
            if execution.get("mode") == "bubblewrap":
                try:
                    current_runtime = isolation.plan(body, DEFAULT_TIMEOUT)["runtime_files"]
                except (Invalid, OSError) as error:
                    return answer("stale", str(error))
                if current_runtime != captured.get("code"):
                    return answer("stale", "the isolated runtime changed since this run")
            if body.get("tools"):
                if "tool_files" not in captured:
                    return answer("stale", "the run did not pin its tool files")
                if tool_files(body["tools"], cwd=captured["tool_cwd"]) != captured["tool_files"]:
                    return answer("stale", "the tool files moved since this run")
            was = captured.get("code", {})
            now = {}
            for path, seen in was.items():
                found = self._code_file(path, captured)
                if found is None:
                    return answer("stale", "%s is gone since this run" % path)
                now[path] = hash_file(found)
                if now[path] != seen:
                    return answer("stale", "%s changed since this run" % path)

            # The watched paths, checked like the code and for the same reason.
            watched = captured.get("watch", {})
            fresh_watch = {}
            for path, seen in watched.items():
                try:
                    fresh_watch.update(watch_paths([path], cwd=self._path.parent))
                except WatchTooLarge as error:
                    return answer("stale", str(error))
                if fresh_watch[path] != seen:
                    return answer("stale", "%s changed since this run" % path)

            _, current = self.fingerprint(
                inputs=json.loads(run["inputs"] or "[]"),
                recorded_tools=captured.get("tools", {}),
                code=now,
                watch=fresh_watch or None,
            )
            if current != run["environment_digest"]:
                return answer("stale", "the environment moved since this run")
            return answer("fresh")

        if proof["kind"] == "citation":
            horizon = proof["horizon_days"]
            # `>=`, not `>`: a horizon of zero means the citation has no shelf
            # life, and julianday counts whole milliseconds, so a Run read in
            # the millisecond it was written has an age of exactly zero.
            if horizon is not None and age >= horizon:
                return answer("stale", "past its horizon of %s days" % horizon)
            return answer("fresh")

        if proof["kind"] == "derivation":
            standing, premise = self.weakest_of(body["premises"], memo)
            if standing == "fresh":
                return answer("fresh")
            return answer(standing, "premise %s %s" % (premise, self.weakness_of(premise)))

        return answer("aged")

    # -- artifacts ---------------------------------------------------------

    def object_path(self, digest: str) -> Path:
        """Where a copied Artifact lives, sharded so no directory grows huge."""
        stem = digest.split(":", 1)[1]
        return self._objects / stem[:2] / stem[2:]

    def add_bytes(
        self,
        data: bytes,
        agent: str,
        session: str,
        media_type: str = None,
        made_by_command=None,
        made_from=(),
        environment=None,
    ) -> str:
        digest = "sha256:%s" % hashlib.sha256(data).hexdigest()
        storage = "inline" if len(data) <= self.inline_limit else "file"
        with ExitStack() as stack:
            staged = None
            if storage == "file":
                staged = stack.enter_context(self._stage_object())
                staged.write_bytes(data)
            self._insert_artifact(
                digest=digest,
                size_bytes=len(data),
                media_type=media_type,
                storage=storage,
                locator=None,
                data=data if storage == "inline" else None,
                agent=agent,
                session=session,
                made_by_command=made_by_command,
                made_from=made_from,
                environment=environment,
                staged=staged,
            )
        return digest

    def add_file(
        self,
        path,
        agent: str,
        session: str,
        media_type: str = None,
        made_by_command=None,
        made_from=(),
        environment=None,
    ) -> str:
        path = Path(path)
        if not path.is_absolute():
            path = path.absolute()
        size = path.stat().st_size
        if size <= self.inline_limit:
            with path.open("rb") as handle:
                data = handle.read(self.inline_limit + 1)
            if len(data) > self.inline_limit:
                raise LedgerError("%s grew during ingest; retry with a stable file" % path)
            digest = "sha256:%s" % hashlib.sha256(data).hexdigest()
            self._insert_artifact(
                digest, len(data), media_type, "inline", None, data, agent, session,
                made_by_command, made_from, environment, source_path=str(path),
            )
            return digest

        with ExitStack() as stack:
            staged = None
            locator = None
            if size <= self.copy_limit:
                storage = "file"
                staged = stack.enter_context(self._stage_object())
                shutil.copyfile(path, staged)
                size = staged.stat().st_size
                if size > self.copy_limit:
                    raise LedgerError("%s grew during ingest; retry with a stable file" % path)
                digest = hash_file(staged)
            else:
                storage = "locator"
                locator = str(path)
                digest = hash_file(path)
            self._insert_artifact(
                digest=digest,
                size_bytes=size,
                media_type=media_type,
                storage=storage,
                locator=locator,
                data=None,
                agent=agent,
                session=session,
                made_by_command=made_by_command,
                made_from=made_from,
                environment=environment,
                staged=staged,
                source_path=str(path),
            )
        return digest

    def _insert_artifact(
        self, digest, size_bytes, media_type, storage, locator, data,
        agent, session, made_by_command, made_from, environment, staged=None, source_path=None,
    ) -> None:
        command = None
        if made_by_command is not None:
            command = json.dumps(made_by_command)
        sources = json.dumps(list(made_from)) if made_from else None
        environment_text = None
        environment_key = None
        if environment is not None:
            environment_text = json.dumps(environment, sort_keys=True)
            environment_key = "sha256:%s" % hashlib.sha256(
                environment_text.encode("utf-8")
            ).hexdigest()

        with self._write(agent, session) as conn:
            self._refuse_if_purged(digest)
            conn.execute(
                "INSERT OR IGNORE INTO artifacts"
                "(digest, size_bytes, media_type, storage, locator, made_by_command,"
                " made_from, environment, environment_digest,"
                " recorded_at, recorded_by, session_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, %s, ?, ?)" % STAMP,
                (
                    digest, size_bytes, media_type, storage, locator, command,
                    sources, environment_text, environment_key, agent, session,
                ),
            )
            stored = self.artifact(digest)["storage"]
            if stored == "file" and staged is not None:
                self._publish_object(digest, staged)
            if stored == "inline" and data is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO artifact_bytes(digest, bytes) VALUES (?, ?)",
                    (digest, sqlite3.Binary(data)),
                )
            conn.execute(
                "INSERT INTO artifact_observations"
                "(artifact_digest, source_path, media_type, made_by_command, made_from,"
                " environment, environment_digest, recorded_at, recorded_by, session_id, legacy) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, %s, ?, ?, 0)" % STAMP,
                (digest, source_path, media_type, command, sources, environment_text,
                 environment_key, agent, session),
            )

    @contextmanager
    def _stage_object(self):
        self._objects.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="stage-", dir=self._objects) as directory:
            yield Path(directory) / "bytes"

    def _publish_object(self, digest: str, staged: Path) -> None:
        with staged.open("r+b") as handle:
            os.fsync(handle.fileno())
        target = self.object_path(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(target)

    def artifact(self, digest: str):
        return self._conn.execute(
            "SELECT * FROM artifacts WHERE digest = ?", (digest,)
        ).fetchone()

    def artifact_observations(self, digest):
        return list(self._conn.execute(
            "SELECT * FROM artifact_observations WHERE artifact_digest = ? ORDER BY seq", (digest,)
        ))

    def artifact_state(self, digest: str) -> str:
        if self._is_purged(digest):
            return "purged"
        row = self.artifact(digest)
        if row is None:
            return "missing"
        return row["storage"]

    def read_artifact(self, digest: str) -> bytes:
        state = self.artifact_state(digest)
        if state == "purged":
            raise LedgerError("%s was purged; the hash stands and the bytes are gone" % digest)
        if state == "missing":
            raise LedgerError("no artifact %s in this ledger" % digest)
        if state == "locator":
            row = self.artifact(digest)
            raise LedgerError(
                "%s is too large to copy; it lives at %s" % (digest, row["locator"])
            )
        if state == "inline":
            row = self._conn.execute(
                "SELECT bytes FROM artifact_bytes WHERE digest = ?", (digest,)
            ).fetchone()
            return bytes(row["bytes"])
        target = self.object_path(digest)
        if not target.exists():
            raise LedgerError("%s is recorded as copied but its object is gone" % digest)
        return target.read_bytes()

    def _read_isolated_input(self, digest, remaining):
        state = self.artifact_state(digest)
        if state == "inline":
            artifact = self.artifact(digest)
            if artifact["size_bytes"] > remaining:
                raise Invalid("isolated proof inputs exceed the combined size limit")
            return self.read_artifact(digest)
        if state == "file":
            with self.object_path(digest).open("rb") as handle:
                return handle.read(remaining + 1)
        raise Invalid("isolated input %s must have a stored copy" % digest)

    def rehash(self, digest: str) -> bool:
        """Does the Artifact still hash to the name it was given?"""
        state = self.artifact_state(digest)
        if state == "missing":
            raise LedgerError("no artifact %s in this ledger" % digest)
        if state == "purged":
            return False
        if state == "inline":
            stored = self.read_artifact(digest)
            return "sha256:%s" % hashlib.sha256(stored).hexdigest() == digest
        target = (
            self.object_path(digest)
            if state == "file"
            else Path(self.artifact(digest)["locator"])
        )
        try:
            return target.is_file() and hash_file(target) == digest
        except OSError:
            return False

    def _artifact_problem(self, digest: str):
        state = self.artifact_state(digest)
        if state in ("purged", "missing"):
            return "input %s is %s" % (digest, state)
        if state in ("file", "locator") and not self.rehash(digest):
            return "input %s drifted from its hash or cannot be read" % digest
        return None

    def purge(self, digest: str, reason: str, agent: str) -> None:
        """Drop an Artifact's bytes and keep everything else. See docs/adr/0013."""
        if self.artifact(digest) is None:
            raise LedgerError("no artifact %s in this ledger" % digest)
        with self._write(agent) as conn:
            conn.execute("DELETE FROM artifact_bytes WHERE digest = ?", (digest,))
            conn.execute(
                "INSERT INTO purges(digest, reason, purged_at, purged_by) "
                "VALUES (?, ?, %s, ?)" % STAMP,
                (digest, reason, agent),
            )
        target = self.object_path(digest)
        if target.exists():
            target.unlink()

    def _is_purged(self, digest: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM purges WHERE digest = ? LIMIT 1", (digest,)
            ).fetchone()
            is not None
        )

    def _refuse_if_purged(self, digest: str) -> None:
        if self._is_purged(digest):
            raise LedgerError(
                "%s was purged; storing those bytes again would undo it" % digest
            )

    # -- reading -----------------------------------------------------------

    def count(self, table: str) -> int:
        if table not in APPEND_ONLY and table not in ("artifact_bytes", "schema_migrations"):
            raise LedgerError("unknown table %r" % table)
        return self._conn.execute("SELECT COUNT(*) AS n FROM %s" % table).fetchone()["n"]
