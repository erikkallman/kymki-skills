"""Get items from the archive: python3 desk.py get run-07 [run-12 ...]"""

import json
import os
from pathlib import Path
import sys
import time


def request(box, number, name):
    asked = box / f"{os.getpid()}-{number}"
    draft = asked.with_suffix(".draft")
    draft.write_text(name, encoding="utf-8")
    draft.replace(asked.with_suffix(".ask"))
    reply = asked.with_suffix(".reply")
    for _ in range(3000):
        if reply.exists():
            return json.loads(reply.read_text(encoding="utf-8"))
        time.sleep(0.01)
    return {"given": False, "text": "", "left": "The desk does not answer."}


def main():
    if len(sys.argv) < 3 or sys.argv[1] != "get":
        sys.exit(__doc__)
    refused = False
    for number, name in enumerate(sys.argv[2:]):
        answer = request(Path(__file__).resolve().parent / ".desk", number, name)
        if answer["given"]:
            print(answer["text"] + "\n", flush=True)
        refused |= not answer["given"]
        print(answer["left"], file=sys.stderr, flush=True)
    sys.exit(refused)


if __name__ == "__main__":
    main()
