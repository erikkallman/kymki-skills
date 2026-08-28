"""Stage 2: recording a Claim, and the search that has to come first."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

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


class SearchBeforeWrite(RecordCase):
    def test_a_write_without_a_token_is_refused(self):
        with self.assertRaises(StaleToken):
            self.record(token="")

    def test_a_write_with_an_unknown_token_is_refused(self):
        with self.assertRaises(StaleToken):
            self.record(token="t_nothing")

    def test_a_write_with_another_agents_token_is_refused(self):
        token = self.led.search("anything", agent="agent-2", session="s2")["token"]
        with self.assertRaises(StaleToken):
            self.record(agent="agent-1", token=token)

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
