"""Reading the store.

Entry has to cost the same on day one and in year two, so every list here is
capped and the counts that are not capped are aggregates. The store computes and
never decides: a broken Claim is reported, not retracted, and a contradiction it
worked out for itself is a candidate, not a fact. See Q11, Q16, Q17 and Q18.
"""

from __future__ import annotations

import json
from collections import defaultdict

from ledger.environment import execution_review
from ledger.runner import cannot_start, execute
from ledger.sources import uses


def readable(form, restatement, phrasing):
    """What a reader with no memory of the session sees.

    A quantity's body is a mapping and a relation's is an expression, so
    neither reads as a sentence. The Standalone Restatement is the sentence.
    One rule, used by the Dossier and by search, so the two cannot drift.
    """
    if form == "prose" or not restatement:
        return phrasing
    return restatement

#: Ordered weakest to strongest. A grade names the strongest kind that holds a
#: fresh passing Run.
KIND_STRENGTH = ("measurement", "citation", "derivation", "execution")

#: What a passing Run can still be worth, worst first.
STANDINGS = ("stale", "aged", "fresh")

WAKE_TIMEOUT = 15


class Projections:
    """Read-side of the ledger. Mixed into `Ledger`."""

    # -- claims ------------------------------------------------------------

    def current_phrasing(self, claim: str) -> str:
        row = self._conn.execute(
            "SELECT body FROM phrasings WHERE claim_id = ? ORDER BY seq DESC LIMIT 1",
            (claim,),
        ).fetchone()
        return row["body"] if row else ""

    def reads_as(self, claim: str) -> str:
        row = self._conn.execute(
            "SELECT form, restatement FROM claims WHERE id = ?", (claim,)
        ).fetchone()
        phrasing = self.current_phrasing(claim)
        if row is None:
            return phrasing
        return readable(row["form"], row["restatement"], phrasing)

    def names_of(self, claim: str):
        return [
            row["name"]
            for row in self._conn.execute(
                "SELECT name FROM claim_names WHERE claim_id = ? ORDER BY name", (claim,)
            )
        ]

    def claim_row(self, claim: str):
        return self._conn.execute("SELECT * FROM claims WHERE id = ?", (claim,)).fetchone()

    def hypothesis_row(self, hypothesis: str):
        return self._conn.execute(
            "SELECT * FROM hypotheses WHERE id = ?", (hypothesis,)
        ).fetchone()

    def relevances_of(self, claim: str):
        return list(
            self._conn.execute(
                "SELECT * FROM relevances WHERE claim_id = ? ORDER BY seq", (claim,)
            )
        )

    def claim_state(self, claim: str) -> str:
        """One word for where a Claim stands.

        Retraction outranks supersession. A withdrawn Claim is withdrawn whether
        or not something replaced it.
        """
        if self.is_retracted(claim):
            return "retracted"
        if self.superseded(claim):
            return "superseded"
        return "current"

    def is_retracted(self, claim: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM retractions WHERE claim_id = ? LIMIT 1", (claim,)
            ).fetchone()
            is not None
        )

    def _proof_history(self, claim):
        return [(proof, self.runs(proof["id"])) for proof in self.proofs_of(claim)]

    @staticmethod
    def _has_regression(history):
        for _, runs in history:
            verdicts = [run["verdict"] for run in runs if run["verdict"] in ("pass", "fail")]
            if verdicts and verdicts[-1] == "fail" and "pass" in verdicts:
                return True
        return False

    def is_broken(self, claim: str) -> bool:
        """Did a previously passing Proof fail without a later pass?"""
        return self._has_regression(self._proof_history(claim))

    @staticmethod
    def _standing_passes(runs):
        """The passes that no later failure overturned, newest first."""
        for run in reversed(runs):
            if run["verdict"] == "fail":
                return
            if run["verdict"] == "pass":
                yield run

    def weakest_of(self, premises, memo: dict):
        """The standing of the weakest premise, and which one it is.

        A Claim stands as well as its best Proof. A derivation stands as well as
        its weakest premise. Every Claim starts out stale and rises only on
        Proofs that already stand, so two Claims that rest on each other never
        hold each other up. `memo` keeps each standing under the Claim's id,
        beside the Run states it holds already.
        """
        routes, waiting = {}, list(premises)
        while waiting:
            claim = waiting.pop()
            if claim in memo or claim in routes:
                continue
            routes[claim] = []
            if self.claim_state(claim) != "current":
                continue
            for proof, runs in self._proof_history(claim):
                for run in self._standing_passes(runs):
                    if proof["kind"] == "derivation":
                        below = json.loads(proof["body"])["premises"]
                        routes[claim].append(below)
                        waiting.extend(below)
                        break
                    routes[claim].append(self.run_state(run["seq"], memo)["state"])

        rank = STANDINGS.index
        memo.update(dict.fromkeys(routes, "stale"))
        rising = True
        while rising:
            rising = False
            for claim, found in routes.items():
                best = max(
                    (route if isinstance(route, str) else min((memo[name] for name in route), key=rank)
                     for route in found),
                    key=rank, default="stale",
                )
                if best != memo[claim]:
                    memo[claim] = best
                    rising = True
        weakest = min(premises, key=lambda name: rank(memo[name]))
        return memo[weakest], weakest

    def weakness_of(self, claim: str) -> str:
        """Why a premise no longer carries what rests on it."""
        if self.claim_row(claim) is None:
            return "is not in this ledger"
        if self.claim_state(claim) != "current":
            return "was %s" % self.claim_state(claim)
        return "has no fresh passing run"

    def grade(self, claim: str, memo: dict = None) -> dict:
        """Three facts, never one score. See docs/adr for why a score would lie."""
        history = self._proof_history(claim) if self.claim_state(claim) == "current" else ()
        return self._grade_history(history, memo)

    def _grade_history(self, history, memo):
        agents = set()
        kinds = set()
        for proof, runs in history:
            for run in self._standing_passes(runs):
                if self.run_state(run["seq"], memo)["state"] != "fresh":
                    continue
                agents.add(run["ran_by"])
                kinds.add(proof["kind"])
        strongest = None
        for kind in KIND_STRENGTH:
            if kind in kinds:
                strongest = kind
        return {"strongest": strongest, "agents": len(agents), "kinds": len(kinds)}

    def summary_of(self, claim: str, memo: dict = None, *, grade=None) -> dict:
        return {
            "claim": claim,
            "body": self.reads_as(claim),
            "stated": self.current_phrasing(claim),
            "names": self.names_of(claim),
            "grade": grade if grade is not None else self.grade(claim, memo),
            # An execution proof nobody has run establishes nothing, so a claim
            # carrying only those grades at zero. That is right and it reads
            # exactly like failure. This says which it is, and what to do.
            "unrun_proofs": self.unrun_proofs(claim),
        }

    def unrun_proofs(self, claim: str) -> list:
        """Execution proofs on this claim that have never been run."""
        return [
            row["id"]
            for row in self._conn.execute(
                "SELECT id FROM proofs WHERE claim_id = ? AND kind = 'execution' "
                "AND id NOT IN (SELECT proof_id FROM runs) ORDER BY id",
                (claim,),
            )
        ]

    def users_of(self, source: str) -> list:
        """The Claims with a Proof that uses this Artifact, file or cited source."""
        found = []
        for proof in self._conn.execute("SELECT * FROM proofs ORDER BY claim_id"):
            if proof["claim_id"] not in found and uses(
                json.loads(proof["body"]), self.runs(proof["id"]), source, self._path.parent,
            ):
                found.append(proof["claim_id"])
        return found

    def dependents(self, *, claim: str = None, source: str = None) -> list:
        """Every Claim that rests on this Claim or this source, nearest first.

        The list has no cap. A reader asks this to learn what falls, and a list
        cut short would say that the rest is safe.
        """
        above = defaultdict(list)
        for proof in self._conn.execute(
            "SELECT claim_id, body FROM proofs WHERE kind = 'derivation' ORDER BY claim_id"
        ):
            for premise in json.loads(proof["body"])["premises"]:
                above[premise].append(proof["claim_id"])

        direct = list(above[claim]) if claim else self.users_of(source)
        found = [name for name in dict.fromkeys(direct) if name != claim]
        nearest = set(found)
        for name in found:
            found += [other for other in dict.fromkeys(above[name])
                      if other != claim and other not in found]
        memo = {}
        return [
            {"claim": name, "body": self.reads_as(name), "state": self.claim_state(name),
             "supported": self.grade(name, memo)["agents"] > 0, "direct": name in nearest}
            for name in found
        ]

    def unattested_proofs(self, claim: str) -> list:
        """Proofs no machine can run, on which no Agent has given a verdict."""
        return [
            row["id"]
            for row in self._conn.execute(
                "SELECT id FROM proofs WHERE claim_id = ? AND kind <> 'execution' "
                "AND id NOT IN (SELECT proof_id FROM runs) ORDER BY id",
                (claim,),
            )
        ]

    def complaints(self, claims, cap: int = None) -> list:
        """What a later reader could not act on. The wording signal (ADR 0011).

        A complaint closes when somebody rewords the Claim after it. A Claim
        that no longer stands needs no better wording.
        """
        found = []
        for claim in claims:
            if self.claim_state(claim) != "current":
                continue
            for row in self._conn.execute(
                "SELECT * FROM readbacks r WHERE claim_id = ? AND usable = 0 AND NOT EXISTS "
                "(SELECT 1 FROM phrasings p WHERE p.claim_id = r.claim_id "
                "AND p.parent_seq <> 0 AND p.written_at >= r.read_at) ORDER BY seq",
                (claim,),
            ):
                found.append({"claim": claim, "body": self.reads_as(claim), "note": row["note"],
                              "read_by": row["read_by"], "read_at": row["read_at"]})
        return found[:cap]

    # -- names -------------------------------------------------------------

    def resolve_name(self, name: str) -> str:
        """Follow live Merges to the surviving name."""
        seen = {name}
        while True:
            row = self._conn.execute(
                "SELECT m.survivor FROM merges m "
                "LEFT JOIN merge_retractions r ON r.merge_seq = m.seq "
                "WHERE m.alias = ? AND r.merge_seq IS NULL "
                "ORDER BY m.seq DESC LIMIT 1",
                (name,),
            ).fetchone()
            if row is None or row["survivor"] in seen:
                return name
            name = row["survivor"]
            seen.add(name)

    def resolved_names_of(self, claim: str):
        return {self.resolve_name(name) for name in self.names_of(claim)}

    # -- one hypothesis ----------------------------------------------------

    def claims_bearing_on(self, hypothesis: str):
        return [
            row["claim_id"]
            for row in self._conn.execute(
                "SELECT DISTINCT claim_id FROM relevances WHERE hypothesis_id = ? "
                "ORDER BY claim_id",
                (hypothesis,),
            )
        ]

    def directions_on(self, claim: str, hypothesis: str):
        return {
            row["direction"]
            for row in self._conn.execute(
                "SELECT DISTINCT direction FROM relevances "
                "WHERE claim_id = ? AND hypothesis_id = ?",
                (claim, hypothesis),
            )
        }

    def _quantity_interval(self, claim: str):
        try:
            body = json.loads(self.current_phrasing(claim))
        except ValueError:
            return None
        if not isinstance(body, dict) or "value" not in body:
            return None
        span = body.get("tolerance", 0)
        return body.get("unit"), body["value"] - span, body["value"] + span

    def contradiction_candidates(self, claims, cap: int = 5):
        """Quantities that share a name and a unit and cannot both be right.

        Comparing every pair cost the square of the Claims, and a store of 800
        quantity Claims spent thirteen seconds on it before slicing the answer
        down to five. Sorting finds better candidates for less: within each
        name, the Claim with the largest lower bound is the outlier, and the
        Claims whose upper bound falls below it are the ones it contradicts.
        Those are the widest disagreements, which are the ones worth reading.

        Two Claims pulling opposite ways on one Hypothesis are ordinary
        research, not a contradiction, so nothing here looks at direction.
        """
        declared = {
            frozenset((row["claim_a"], row["claim_b"]))
            for row in self._conn.execute("SELECT claim_a, claim_b FROM contradictions")
        }

        groups = defaultdict(list)
        for claim in claims:
            interval = self._quantity_interval(claim)
            if interval is None:
                continue
            unit, low, high = interval
            for name in self.resolved_names_of(claim):
                groups[(name, unit)].append((low, high, claim))

        found = []
        for key in sorted(groups, key=lambda pair: (str(pair[0]), str(pair[1]))):
            members = groups[key]
            if len(members) < 2:
                continue
            outlier = max(members, key=lambda member: (member[0], member[2]))
            for member in sorted(members, key=lambda member: (member[1], member[2])):
                if len(found) >= cap:
                    break
                if member[2] == outlier[2] or member[1] >= outlier[0]:
                    # Nothing below this upper bound can clear the outlier's
                    # lower bound either, so the rest of this group is overlap.
                    break
                if frozenset((member[2], outlier[2])) in declared:
                    continue
                found.append(
                    {
                        "claims": [member[2], outlier[2]],
                        "shared": [key[0]],
                        "reason": "%s and %s cannot both hold"
                        % (self.reads_as(member[2]), self.reads_as(outlier[2])),
                    }
                )
            if len(found) >= cap:
                break
        return found[:cap]

    def computed_status(self, counts: dict) -> str:
        """Read this from `evidence`, never from asserted counts."""
        if counts["supports"] > counts["refutes"] and counts["supports"] > 0:
            return "supported"
        if counts["refutes"] > counts["supports"]:
            return "refuted"
        return "open"

    def dossier(self, hypothesis: str, cap: int = 5, agent: str = None) -> dict:
        row = self._conn.execute(
            "SELECT * FROM hypotheses WHERE id = ?", (hypothesis,)
        ).fetchone()
        if row is None:
            raise LookupError("no hypothesis %s in this ledger" % hypothesis)
        status_row = self.status(hypothesis)

        # One memo for the whole read, so a Run's state is worked out once.
        states = {}
        counts = {"supports": 0, "refutes": 0, "neutral": 0, "disputed": 0}
        # Assertion counts describe the record. The evidence view uses grades.
        evidence = {"supports": 0, "refutes": 0, "neutral": 0, "disputed": 0}
        asserted = {direction: [] for direction in counts}
        inactive, failed, aged = [], [], []
        supporting, refuting, disputed, unproven, broken, stale = [], [], [], [], [], []

        claims = self.claims_bearing_on(hypothesis)
        for claim in claims:
            directions = self.directions_on(claim, hypothesis)
            direction = "disputed" if len(directions) > 1 else next(iter(directions))
            counts[direction] += 1
            lifecycle = self.claim_state(claim)
            history = self._proof_history(claim) if lifecycle == "current" else ()
            grade = self._grade_history(history, states)
            summary = dict(self.summary_of(claim, grade=grade), directions=sorted(directions))
            if lifecycle != "current":
                if len(inactive) < cap:
                    inactive.append(dict(summary, state=lifecycle))
                continue
            if len(asserted[direction]) < cap:
                asserted[direction].append(summary)
            if grade["agents"]:
                evidence[direction] += 1
                if direction == "supports":
                    supporting.append(summary)
                elif direction == "refutes":
                    refuting.append(summary)
            if direction == "disputed":
                disputed.append(summary)
            if not any(runs for _, runs in history):
                unproven.append(summary)
            if self._has_regression(history):
                broken.append(summary)
            for proof, runs in history:
                for run in runs:
                    state = self.run_state(run["seq"], states)
                    item = {"claim": claim, "run": run["seq"], "kind": proof["kind"],
                            "reason": state["reason"]}
                    if run["verdict"] in ("fail", "error", "inconclusive") and len(failed) < cap:
                        failed.append(dict(item, verdict=run["verdict"], reason=run["note"]))
                    if state["state"] == "stale" and len(stale) < cap:
                        stale.append(item)
                    if state["state"] == "aged" and len(aged) < cap:
                        aged.append(dict(item, age_days=state["age_days"]))

        def by_strength(item):
            grade = item["grade"]
            rank = KIND_STRENGTH.index(grade["strongest"]) if grade["strongest"] else -1
            return (-rank, -grade["agents"], item["claim"])

        supporting.sort(key=by_strength)
        refuting.sort(key=by_strength)

        declared = status_row["status"] if status_row else "open"
        computed = self.computed_status(evidence)

        return {
            # `hypothesis` is an id everywhere in this codebase, so the row it
            # names sits under its own key. One key, one kind of thing: a
            # reader who has seen `hypothesis` once should not have to check
            # which command produced it.
            "hypothesis": row["id"],
            "subject": row,
            # `status` is a status row everywhere, so these bare lifecycle
            # words are states, matching the word already used for artifacts.
            "declared_state": declared,
            "computed_state": computed,
            "declaration_disagrees": declared in ("supported", "refuted") and declared != computed,
            "counts": counts,
            "evidence": evidence,
            "asserted": asserted,
            "inactive": inactive,
            "failed": failed,
            "aged": aged,
            "supporting": supporting[:cap],
            "refuting": refuting[:cap],
            "disputed": disputed[:cap],
            "unproven": unproven[:cap],
            "broken": broken[:cap],
            "stale": stale[:cap],
            "contradictions": {
                "declared": [
                    dict(found)
                    for found in self._conn.execute(
                        "SELECT * FROM contradictions WHERE claim_a IN "
                        "(SELECT claim_id FROM relevances WHERE hypothesis_id = ?) "
                        "ORDER BY seq LIMIT ?",
                        (hypothesis, cap),
                    )
                ],
                "candidates": self.contradiction_candidates(
                    claims, cap=cap
                ),
            },
            "complaints": self.complaints(claims, cap=cap),
            "readback_due": self.readback_due(hypothesis, agent) if agent else None,
        }

    def readback_due(self, hypothesis: str, agent: str):
        """One ageing Claim this Agent has not read back. Nobody volunteers."""
        row = self._conn.execute(
            "SELECT c.id FROM claims c "
            "WHERE c.id IN (SELECT claim_id FROM relevances WHERE hypothesis_id = ?) "
            "AND NOT EXISTS (SELECT 1 FROM readbacks r WHERE r.claim_id = c.id "
            "AND r.read_by = ?) "
            "ORDER BY c.created_at LIMIT 1",
            (hypothesis, agent),
        ).fetchone()
        return self.summary_of(row["id"]) if row else None

    # -- across the store --------------------------------------------------

    def _standing_counts(self) -> dict:
        """How many Claims bear on each Hypothesis, by what they say and whether they stand."""
        found = defaultdict(lambda: {"supports": 0, "refutes": 0, "neutral": 0, "inactive": 0})
        for row in self._conn.execute(
            "SELECT hypothesis_id, claim_id IN (SELECT claim_id FROM retractions UNION "
            "SELECT old_claim_id FROM supersessions) AS gone, direction, "
            "COUNT(DISTINCT claim_id) AS n FROM relevances GROUP BY hypothesis_id, gone, direction"
        ):
            # Retracted or replaced, so it says nothing either way any more.
            found[row["hypothesis_id"]]["inactive" if row["gone"] else row["direction"]] += row["n"]
        return found

    def overview(self, limit: int = 20, cap: int = 50, offset: int = 0) -> dict:
        """Everything a returning Agent needs to choose what to do.

        Each Hypothesis sits under what it needs: an order, a judgement, an
        event, or nothing more. The judged keep their reasons, and the unjudged
        stay apart, for the reason in `queue`. Nothing here runs a command.
        """
        counts = self._standing_counts()

        def with_counts(entry):
            return dict(entry, **counts[entry["hypothesis"]])

        waiting_for = {
            row["hypothesis_id"]: row
            for row in self._conn.execute(
                "SELECT s.* FROM hypothesis_status s WHERE s.status = 'deferred' "
                "AND s.seq = (SELECT MAX(seq) FROM hypothesis_status "
                "WHERE hypothesis_id = s.hypothesis_id)"
            )
        }
        ranked, unjudged = self._unsettled()
        parts = {"next": [], "unjudged": [], "waiting": []}
        for part, entries in (("next", ranked), ("unjudged", unjudged)):
            for entry in entries:
                entry = with_counts(entry)
                # The list it sits in says this already.
                del entry["status"]
                row = waiting_for.get(entry["hypothesis"])
                if row is None:
                    parts[part].append(entry)
                else:
                    parts["waiting"].append(dict(
                        entry, wake_when=row["wake_when"], deferred_because=row["reason"]))

        settled = [
            with_counts({"hypothesis": row["id"], "statement": row["statement"],
                         "state": row["status"]})
            for row in self._conn.execute(
                "SELECT h.id, h.statement, s.status FROM hypotheses h "
                "JOIN hypothesis_status s ON s.seq = ("
                "  SELECT MAX(seq) FROM hypothesis_status WHERE hypothesis_id = h.id) "
                "WHERE s.status NOT IN ('open', 'deferred') ORDER BY s.seq DESC"
            )
        ]
        answer = {part: entries[:limit] for part, entries in parts.items()}
        answer["settled"] = settled[offset:offset + cap]
        answer["totals"] = dict({part: len(entries) for part, entries in parts.items()},
                                settled=len(settled))
        answer["offset"] = offset
        for name, leases in (("live", self.live_leases()), ("abandoned", self.abandoned_leases())):
            if leases:
                answer[name] = leases[:limit]
        return answer

    def hypothesis_list(self, cap: int = 50, offset: int = 0) -> dict:
        """Every hypothesis, with its state and how much bears on it.

        `cap` and `offset` page through it, and `total` is the size of the
        store rather than the size of the page.

        The dossier is the documented way in, and it needs an id. Before this
        existed, a returning agent had no way to learn one: `wake` shows only
        deferred hypotheses whose check now passes, and `queue` shows only the
        unsettled. So a session could not find what had already been refuted,
        and would ask it again. That is the failure this store is for.
        """
        rows = self._conn.execute(
            "SELECT h.id AS id, h.statement AS statement, h.created_at AS created_at, "
            "       s.status AS state "
            "FROM hypotheses h "
            "JOIN hypothesis_status s ON s.seq = ("
            "  SELECT seq FROM hypothesis_status WHERE hypothesis_id = h.id"
            "  ORDER BY seq DESC LIMIT 1) "
            "ORDER BY h.created_at, h.id LIMIT ? OFFSET ?",
            (cap, offset),
        ).fetchall()

        counts = self._standing_counts()
        out = [
            dict({"hypothesis": row["id"], "statement": row["statement"], "state": row["state"]},
                 **counts[row["id"]])
            for row in rows
        ]
        # The size of the store, not the size of this page. Returning the page
        # length told an Agent it had seen everything when it had seen fifty.
        return {
            "hypotheses": out,
            "total": self._conn.execute(
                "SELECT COUNT(*) AS n FROM hypotheses"
            ).fetchone()["n"],
            "offset": offset,
        }

    def wake_list(self, cap: int = 5, run: bool = False, approval: str = None):
        """Deferred Hypotheses and their Wake Checks.

        A Wake Check is a shell command held as data. Running one is running a
        string another agent wrote, and this store is built for several agents
        writing to one file, so running them is not the default. Without `run`
        this reports what would be executed and by whom. With it, the checks
        run and only the woken are returned.
        """
        awake = []
        matched = False
        for row in self._conn.execute(
            "SELECT s.* FROM hypothesis_status s WHERE s.status = 'deferred' "
            "AND s.seq = (SELECT MAX(seq) FROM hypothesis_status "
            "WHERE hypothesis_id = s.hypothesis_id) ORDER BY s.seq"
        ):
            entry = {
                "hypothesis": row["hypothesis_id"],
                "wake_when": row["wake_when"],
                "deferred_because": row["reason"],
                "wake_check": row["wake_check"],
                "deferred_by": row["declared_by"],
            }
            problem = cannot_start(row["wake_check"], self._path.parent)
            if problem:
                if not run:
                    awake.append(dict(entry, cannot_start=problem))
                continue
            review = execution_review(
                row["wake_check"], self._path.parent, WAKE_TIMEOUT,
                database=str(self._path.resolve()), hypothesis=row["hypothesis_id"],
                status_seq=row["seq"], author=row["declared_by"],
            )
            if not run:
                awake.append(dict(entry, **review))
                continue
            if approval is not None and approval != review["approval"]:
                continue
            matched = True
            result = execute(row["wake_check"], cwd=self._path.parent, timeout=WAKE_TIMEOUT)
            if result["exit_code"] == 0 and not result["error"]:
                awake.append(entry)
            if approval is not None or len(awake) == cap:
                break
        if run and approval is not None and not matched:
            raise LookupError("wake approval does not match any current wake check")
        return awake
