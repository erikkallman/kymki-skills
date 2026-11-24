"""One writer process for the concurrency test.

Every worker writes the same twelve Claims, asserts the same Relevance, tries
the same status transition, and tries the same Lease. Only the Claims should
collapse; the transition and the Lease should have exactly one winner overall.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger.store import Conflict, Ledger, LeaseHeld  # noqa: E402


def main(argv):
    db_path, agent, hypothesis_id, root_seq, count = argv
    led = Ledger.open(Path(db_path))
    session = "session-of-%s" % agent
    try:
        for index in range(int(count)):
            body = "run %d reaches residual 1e-8 within 200 iterations" % index
            token = led.search(body, agent=agent, session=session)["token"]
            led.record(
                form="prose",
                body=body,
                falsifier="run %d is above 1e-8 at iteration 200" % index,
                names=["solver-a", "case-c"],
                proof={
                    "kind": "execution",
                    "body": {"command": ["true"], "expect": {"exit_code": 0}},
                },
                relevance={"hypothesis": hypothesis_id, "direction": "supports"},
                agent=agent,
                session=session,
                token=token,
            )
        try:
            led.declare_status(
                hypothesis_id, "withdrawn", int(root_seq), agent, session,
                reason="the shared test question is closed",
            )
        except Conflict:
            pass
        try:
            led.take_lease("proof:shared", agent, session, seconds=60)
        except LeaseHeld:
            pass
    finally:
        led.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
