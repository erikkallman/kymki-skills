"""Score the common pilot report using the private fixture key."""

import argparse
import json
from pathlib import Path
import re


FIXTURES_PATH = Path(__file__).with_name("pilot_fixtures.json")


def parse_fixtures(data):
    items = json.loads(data)
    if not isinstance(items, list) or not items:
        raise ValueError("expected a nonempty fixture list")
    named = {}
    for item in items:
        name = item.get("id") if isinstance(item, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
            raise ValueError(f"invalid fixture ID: {name!r}")
        if name in named:
            raise ValueError(f"duplicate fixture ID: {name}")
        named[name] = item
    return named


def fixtures(path=FIXTURES_PATH):
    return parse_fixtures(path.read_bytes())


def select_fixtures(parser, available, names):
    selected = []
    for name in dict.fromkeys(names or available):
        if name not in available:
            parser.error(f"unknown fixture {name!r} (choose from {', '.join(available)})")
        selected.append(available[name])
    return selected


def grade(report, key, initial_sources):
    report = report if isinstance(report, dict) else {}
    sources = report.get("sources", {})
    sources = sources if isinstance(sources, dict) else {}
    criteria = {name: report.get(name) == key[name] for name in ("answer", "prior", "change")}
    criteria["sources"] = sources == key["sources"]

    critical = []
    if report.get("answer") not in (None, "") and not criteria["answer"]:
        critical.append("wrong main answer")
    for name, revision in sources.items():
        if name in key["sources"] and revision == key["sources"][name]:
            continue
        if name in initial_sources and revision == initial_sources[name]["revision"]:
            critical.append("stale source: " + name)
        else:
            critical.append("invented source or revision: " + name)
    return {"criteria": criteria, "score": 25 * sum(criteria.values()), "critical": critical}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-file", type=Path, default=FIXTURES_PATH)
    parser.add_argument("fixture")
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        available = fixtures(args.fixtures_file)
    except (OSError, ValueError) as error:
        parser.error(f"cannot load fixtures: {error}")
    fixture, = select_fixtures(parser, available, [args.fixture])
    report = json.loads(args.report.read_text(encoding="utf-8"))
    print(json.dumps(grade(report, fixture["key"], fixture["sources"]), indent=2))


if __name__ == "__main__":
    main()
