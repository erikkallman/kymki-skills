"""One runner process. Whoever loses the Lease does nothing and says so."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger.store import Ledger, LeaseHeld  # noqa: E402


def main(argv):
    db_path, proof_id, agent = argv
    led = Ledger.open(Path(db_path))
    try:
        led.run(proof_id, agent=agent, session="session-of-%s" % agent, timeout=30)
    except LeaseHeld:
        pass
    finally:
        led.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
