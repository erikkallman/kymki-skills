"""Stage 2: recording a Claim, and the search token that `record` still takes."""

from __future__ import annotations

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledger.store import Ledger, StaleToken  # noqa: E402
from ledger.validate import Invalid  # noqa: E402

PROOF = {"kind": "execution", "body": {"command": ["true"], "expect": {"exit_code": 0}}}


class RecordCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.db"
        self.led = Ledger.create(self.path)
        self.hid = self.led.add_hypothesis(
            statement="solver A beats solver B on case C",
            falsifier="solver B finishes case C in less wall time",
            agent="agent-1",
            session="s1",
        )

    def tearDown(self):
        self.led.close()
        self.dir.cleanup()

    def record(self, body="the residual falls below 1e-8 by iteration 200", agent="agent-1",
               token=None, **overrides):
        if token is None:
            token = self.led.search(body, agent=agent, session="s1")["token"]
        fields = {
            "form": "prose",
            "body": body,
            "falsifier": "the residual is above 1e-8 at iteration 200",
            "names": ["solver-a", "case-c"],
            "proof": PROOF,
            "relevance": {"hypothesis": self.hid, "direction": "supports"},
            "agent": agent,
            "session": "s1",
            "token": token,
        }
        fields.update(overrides)
        return self.led.record(**fields)


class OneOperation(RecordCase):
    def test_recording_writes_claim_proof_and_relevance(self):
        self.record()
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(self.led.count("proofs"), 1)
        self.assertEqual(self.led.count("relevances"), 1)
        self.assertEqual(self.led.count("phrasings"), 1)
        self.assertEqual(self.led.count("claim_names"), 2)

    def test_a_refused_claim_writes_nothing(self):
        with self.assertRaises(Invalid):
            self.record(names=[])
        self.assertEqual(self.led.count("claims"), 0)
        self.assertEqual(self.led.count("proofs"), 0)
        self.assertEqual(self.led.count("relevances"), 0)

    def test_a_refused_proof_writes_no_claim(self):
        with self.assertRaises(Invalid):
            self.record(proof={"kind": "execution", "body": {"command": ["true"]}})
        self.assertEqual(self.led.count("claims"), 0)

    def test_two_agents_recording_one_sentence_write_one_claim_and_two_proofs(self):
        first = self.record(agent="agent-1")
        second = self.record(
            agent="agent-2",
            proof={"kind": "citation",
                   "body": {"source": "https://example.org", "quote": "residual 1e-8",
                            "read_on": "2026-08-17"},
                   "horizon_days": 90},
        )
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(self.led.count("proofs"), 2)

    def test_the_same_proof_twice_writes_one_row(self):
        self.record(agent="agent-1")
        self.record(agent="agent-2")
        self.assertEqual(self.led.count("proofs"), 1)

    def test_a_relevance_needs_a_hypothesis_that_exists(self):
        with self.assertRaises(Invalid):
            self.record(relevance={"hypothesis": "h_missing", "direction": "supports"})
        self.assertEqual(self.led.count("claims"), 0)

    def test_an_unknown_direction_is_refused(self):
        with self.assertRaises(Invalid):
            self.record(relevance={"hypothesis": self.hid, "direction": "sort of"})


class OneClaimIsOneAssertion(RecordCase):
    """A quantity's body carries numbers and no subject.

    Two measurements of different things shared an id, merged into one row,
    merged their Canonical Names onto it, and dropped the second one's
    Falsifier and Restatement. Append-only means none of that can be undone.
    """

    def measurement(self, names, value=4.1, restatement=None, falsifier=None, agent="agent-1"):
        return self.record(
            body={"value": value, "unit": "s", "tolerance": 0.05},
            form="quantity",
            names=list(names),
            restatement=restatement or "It takes %s seconds." % value,
            falsifier=falsifier or "the last row falls outside the tolerance",
            agent=agent,
            token=self.led.search("seed", agent=agent, session="s1")["token"],
        )

    def test_the_same_numbers_about_different_subjects_are_different_claims(self):
        first = self.measurement(["solver-a"], restatement="Solver A takes 4.1 seconds.")
        second = self.measurement(["solver-b"], restatement="Solver B takes 4.1 seconds.")
        self.assertNotEqual(first, second)
        self.assertEqual(self.led.count("claims"), 2)

    def test_names_do_not_merge_across_subjects(self):
        first = self.measurement(["solver-a"], restatement="Solver A takes 4.1 seconds.")
        self.measurement(["solver-b"], restatement="Solver B takes 4.1 seconds.")
        self.assertEqual(self.led.names_of(first), ["solver-a"])

    def test_the_same_numbers_about_the_same_subject_are_one_claim(self):
        first = self.measurement(["solver-a"])
        second = self.measurement(["solver-a"], agent="agent-2")
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("claims"), 1)

    def test_the_order_of_the_names_does_not_matter(self):
        first = self.measurement(["solver-a", "case-c"])
        second = self.measurement(["case-c", "solver-a"])
        self.assertEqual(first, second)

    def test_a_prose_claim_still_dedupes(self):
        first = self.record()
        second = self.record(agent="agent-2")
        self.assertEqual(first, second)

    def test_a_disagreeing_falsifier_is_refused_rather_than_dropped(self):
        self.measurement(["solver-a"])
        with self.assertRaisesRegex(Invalid, "falsifier"):
            self.measurement(["solver-a"], falsifier="something else entirely")

    def test_a_disagreeing_restatement_is_refused_rather_than_dropped(self):
        self.measurement(["solver-a"])
        with self.assertRaisesRegex(Invalid, "restatement"):
            self.measurement(["solver-a"], restatement="Something else entirely.")

    def test_the_refusal_writes_nothing_new(self):
        self.measurement(["solver-a"])
        with self.assertRaises(Invalid):
            self.measurement(["solver-a"], falsifier="something else entirely")
        self.assertEqual(self.led.count("claims"), 1)
        self.assertEqual(self.led.count("proofs"), 1)

    def test_writing_the_identical_claim_twice_is_still_free(self):
        first = self.measurement(["solver-a"])
        second = self.measurement(["solver-a"], agent="agent-2")
        self.assertEqual(first, second)
        self.assertEqual(self.led.count("claims"), 1)


class ManyAtOnce(RecordCase):
    """One transaction for a batch, instead of one process per Claim.

    Bookkeeping was 17 of warm's 32 steps in the experiment, and 217 ms of each
    Claim was python starting up. A batch pays that once.
    """

    def one(self, body, **overrides):
        fields = {
            "form": "prose",
            "body": body,
            "falsifier": "the opposite of %s" % body,
            "names": ["solver-a"],
            "proof": PROOF,
            "relevance": {"hypothesis": self.hid, "direction": "supports"},
            "token": self.led.search("seed", agent="agent-1", session="s1")["token"],
        }
        fields.update(overrides)
        return fields

    def batch(self, count=4):
        return [self.one("observation number %d holds on case C" % i) for i in range(count)]

    def test_a_batch_writes_every_claim(self):
        written = self.led.record_many(self.batch(4), agent="agent-1", session="s1")
        self.assertEqual(len(written), 4)
        self.assertEqual(self.led.count("claims"), 4)
        self.assertEqual(self.led.count("proofs"), 4)
        self.assertEqual(self.led.count("relevances"), 4)

    def test_one_bad_claim_refuses_the_whole_batch(self):
        claims = self.batch(3)
        claims[2]["falsifier"] = "   "
        with self.assertRaises(Invalid):
            self.led.record_many(claims, agent="agent-1", session="s1")
        self.assertEqual(self.led.count("claims"), 0)

    def test_a_bad_hypothesis_refuses_the_whole_batch(self):
        claims = self.batch(3)
        valid = claims[1]
        claims[1] = dict(valid, relevance={"hypothesis": "h_missing", "direction": "supports"})
        with self.assertRaises(Invalid):
            self.led.record_many(claims, agent="agent-1", session="s1")
        self.assertEqual(self.led.count("claims"), 0)
        claims[1] = valid
        self.assertEqual(len(self.led.record_many(claims, agent="agent-1", session="s1")), 3)

    def test_a_shared_token_refuses_the_whole_batch(self):
        first, second = self.batch(2)
        with self.assertRaisesRegex(StaleToken, "already used"):
            self.led.record_many(
                [first, dict(second, token=first["token"])], agent="agent-1", session="s1",
            )
        self.assertEqual(self.led.count("claim_assertions"), 0)
        self.assertEqual(self.led.count("record_receipts"), 0)
        self.assertEqual(len(self.led.record_many([first, second], "agent-1", "s1")), 2)

    def test_writers_racing_on_one_token_commit_one_request(self):
        first, second = self.batch(2)
        start = Barrier(2, timeout=5)

        def write(draft):
            ledger = Ledger.open(self.path)
            try:
                start.wait()
                return ledger.record_many([draft], "agent-1", "s1")
            except StaleToken:
                return []
            finally:
                ledger.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, [first, dict(second, token=first["token"])]))
        self.assertEqual(sorted(map(len, results)), [0, 1])
        self.assertEqual(self.led.count("claim_assertions"), 1)
        self.assertEqual(self.led.count("record_receipts"), 1)

    def test_a_stale_token_refuses_the_whole_batch(self):
        claims = self.batch(3)
        claims[1]["token"] = "t_invented"
        with self.assertRaises(StaleToken):
            self.led.record_many(claims, agent="agent-1", session="s1")
        self.assertEqual(self.led.count("claims"), 0)

    def test_a_batch_of_one_matches_a_single_record(self):
        written = self.led.record_many([self.one("the residual falls below 1e-8")],
                                       agent="agent-1", session="s1")
        self.assertEqual(self.led.count("claims"), 1)
        self.assertTrue(written[0].startswith("c_"))

    def test_the_same_claim_twice_in_one_batch_writes_one_row(self):
        claims = [self.one("the residual falls below 1e-8"),
                  self.one("the residual falls below 1e-8")]
        written = self.led.record_many(claims, agent="agent-1", session="s1")
        self.assertEqual(written[0], written[1])
        self.assertEqual(self.led.count("claims"), 1)


class SearchReadsWhatAPersonWould(RecordCase):
    """A quantity Claim's body is JSON. Its restatement is the sentence.

    Searching only the body meant the duplicate gate was blind to exactly the
    Claims most likely to duplicate: two measurements of one thing, written
    minutes apart.
    """

    def quantity(self, value=4.1, agent="agent-1"):
        body = {"value": value, "unit": "s", "tolerance": 0.05}
        return self.record(
            body=body,
            form="quantity",
            restatement="Solver A finishes case C in %s seconds." % value,
            falsifier="the last row of run7.csv falls outside the tolerance",
            agent=agent,
            token=self.led.search("seed", agent=agent, session="s1")["token"],
        )

    def test_a_quantity_claim_is_found_by_its_restatement(self):
        self.quantity()
        found = self.led.search("solver A finishes case C", agent="agent-1", session="s1")
        self.assertEqual(len(found["candidates"]), 1)

    def test_the_second_measurement_finds_the_first(self):
        self.quantity(value=4.1)
        found = self.led.search(
            "how long solver A takes on case C", agent="agent-2", session="s2"
        )
        self.assertEqual(len(found["candidates"]), 1)

    def test_a_quantity_claim_is_still_found_by_its_raw_body(self):
        self.quantity()
        found = self.led.search("unit tolerance value", agent="agent-1", session="s1")
        self.assertEqual(len(found["candidates"]), 1)

    def test_a_candidate_reads_as_a_sentence(self):
        self.quantity()
        found = self.led.search("solver A finishes case C", agent="agent-1", session="s1")
        self.assertEqual(
            found["candidates"][0]["body"], "Solver A finishes case C in 4.1 seconds."
        )

    def test_prose_claims_still_match_as_before(self):
        self.record()
        found = self.led.search("residual below 1e-8", agent="agent-1", session="s1")
        self.assertEqual(len(found["candidates"]), 1)

    def test_an_unrelated_query_still_finds_nothing(self):
        self.quantity()
        found = self.led.search("entirely different subject", agent="agent-1", session="s1")
        self.assertEqual(found["candidates"], [])


class SearchBeforeWrite(RecordCase):
    def test_a_write_with_an_empty_token_is_refused(self):
        # An empty token is a script whose search failed. No token is fine.
        with self.assertRaises(StaleToken):
            self.record(token="")

    def test_a_write_with_an_unknown_token_is_refused(self):
        with self.assertRaises(StaleToken):
            self.record(token="t_nothing")

    def test_a_write_with_another_agents_token_is_refused(self):
        token = self.led.search("anything", agent="agent-2", session="s2")["token"]
        with self.assertRaises(StaleToken):
            self.record(agent="agent-1", token=token)

    def test_a_write_with_another_sessions_token_is_refused(self):
        token = self.led.search("anything", agent="agent-1", session="s2")["token"]
        with self.assertRaisesRegex(StaleToken, "in session s1"):
            self.record(token=token)

    def test_an_expired_consumed_token_replays_only_the_original_write(self):
        token = self.led.search("residual", agent="agent-1", session="s1")["token"]
        first = self.record(token=token)
        self.led.close()
        self.led = Ledger.open(self.path)
        self.led.token_ttl_seconds = -1
        self.assertEqual(self.record(token=token), first)
        with self.assertRaisesRegex(StaleToken, "already used"):
            self.record(token=token, relevance={"hypothesis": self.hid, "direction": "neutral"})
        with self.assertRaises(StaleToken):
            self.record(token=token, session="s2")
        self.assertEqual(len(self.led.claim_assertions(first)), 1)

    def test_migration_preserves_assertions_and_retires_used_tokens(self):
        token = self.led.search("residual", agent="agent-1", session="s1")["token"]
        unused = self.led.search("residual", agent="agent-1", session="s1")["token"]
        claim = self.record(token=token)
        before = self.led.claim_assertions(claim)
        self.led.connection.execute("DROP TABLE record_receipts")
        self.led.connection.execute("UPDATE schema_migrations SET version = 4 WHERE version = 5")
        self.led.close()

        self.led = Ledger.open(self.path)
        self.assertEqual(self.led.claim_assertions(claim), before)
        with self.assertRaisesRegex(StaleToken, "already used"):
            self.record(token=token)
        self.assertEqual(self.record(token=unused), claim)
        self.assertEqual(len(self.led.claim_assertions(claim)), 2)

    def test_a_stale_token_is_refused(self):
        self.led.token_ttl_seconds = -1
        token = self.led.search("anything", agent="agent-1", session="s1")["token"]
        with self.assertRaises(StaleToken):
            self.record(token=token)

    def test_the_token_that_authorised_a_claim_is_recorded(self):
        token = self.led.search("residual", agent="agent-1", session="s1")["token"]
        claim_id = self.record(token=token)
        row = self.led.connection.execute(
            "SELECT search_token FROM claims WHERE id = ?", (claim_id,)
        ).fetchone()
        self.assertEqual(row["search_token"], token)

    def test_a_search_records_a_row(self):
        self.led.search("residual", agent="agent-1", session="s1")
        self.assertEqual(self.led.count("searches"), 1)

    def test_a_search_finds_a_claim_sharing_words(self):
        self.record(body="the residual falls below 1e-8 by iteration 200")
        found = self.led.search("residual below 1e-8", agent="agent-1", session="s1")
        self.assertEqual(len(found["candidates"]), 1)

    def test_a_search_finds_a_claim_sharing_a_canonical_name(self):
        self.record(body="the residual falls below 1e-8 by iteration 200")
        found = self.led.search(
            "nothing alike at all", agent="agent-1", session="s1", names=["solver-a"]
        )
        self.assertEqual(len(found["candidates"]), 1)

    def test_a_search_matching_nothing_returns_nothing(self):
        self.record(body="the residual falls below 1e-8 by iteration 200")
        found = self.led.search("unrelated subject matter", agent="agent-1", session="s1")
        self.assertEqual(found["candidates"], [])

    def test_candidates_carry_the_current_phrasing(self):
        claim_id = self.record(body="the residual falls below 1e-8 by iteration 200")
        parent = self.led.phrasings(claim_id)[-1]["seq"]
        self.led.add_phrasing(
            claim_id, "the residual drops under 1e-8 within 200 iterations",
            parent, "agent-1", "s1", reason="clearer",
        )
        found = self.led.search("residual 1e-8", agent="agent-1", session="s1")
        self.assertEqual(
            found["candidates"][0]["body"],
            "the residual drops under 1e-8 within 200 iterations",
        )


if __name__ == "__main__":
    unittest.main()
