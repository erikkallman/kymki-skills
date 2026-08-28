"""A session that does not choose when it ends.

Started by the acceptance test and killed part way through, so the test can ask
what survived. It prints each Claim id as it commits, so the parent knows
exactly how far the session got before it died.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger.store import Ledger  # noqa: E402


def main(argv):
    db_path, hypothesis, agent, count = argv
    led = Ledger.open(Path(db_path))
    session = "session-of-%s" % agent
    for index in range(int(count)):
        body = "probe %d leaves the residual above 1e-8 on case C" % index
        token = led.search(body, agent=agent, session=session)["token"]
        claim = led.record(
            form="prose",
            body=body,
            falsifier="probe %d reaches 1e-8 on case C" % index,
            names=["solver-a", "case-c"],
            proof={"kind": "execution",
                   "body": {"command": ["true"], "expect": {"exit_code": 0}}},
            relevance={"hypothesis": hypothesis, "direction": "refutes"},
            agent=agent,
            session=session,
            token=token,
        )
        print(claim, flush=True)
        time.sleep(0.05)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
