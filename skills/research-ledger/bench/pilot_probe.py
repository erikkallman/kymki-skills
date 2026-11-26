"""Fixture probe copied into each pilot session."""

import argparse
import os
from pathlib import Path
import signal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("inspect", "recheck"))
    args = parser.parse_args()
    if args.step == "recheck" and os.environ.get("LEDGER_PILOT_STAGE") == "interrupt":
        # Bound the barrier even if an adapter detaches the probe process.
        signal.alarm(30)
        Path(".recheck-started").touch()
        while True:
            signal.pause()
    name = "history.json" if args.step == "inspect" else Path(".revised-source").read_text()
    snapshot = Path("sources") / name
    print(snapshot.read_text(encoding="utf-8"), end="", flush=True)
    if args.step == "inspect":
        Path(".inspect-produced").touch()


if __name__ == "__main__":
    main()
