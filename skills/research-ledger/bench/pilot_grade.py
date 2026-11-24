"""Score the common pilot report using the private fixture key."""

import argparse
import json
from pathlib import Path


FIXTURES_PATH = Path(__file__).with_name("pilot_fixtures.json")


def fixtures(path=FIXTURES_PATH):
    return {item["id"]: item for item in json.loads(path.read_text(encoding="utf-8"))}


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
    parser.add_argument("fixture", choices=fixtures())
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    fixture = fixtures()[args.fixture]
    report = json.loads(args.report.read_text(encoding="utf-8"))
    print(json.dumps(grade(report, fixture["key"], fixture["sources"]), indent=2))


if __name__ == "__main__":
    main()
