"""Run the unscored handoff pilot with a fresh agent adapter per session."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import sys
import time

from pilot_grade import FIXTURES_PATH, grade, parse_fixtures, select_fixtures


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ARMS = {
    "cold": "Keep no handoff. Reestablish any findings you need in each session.",
    "notes": "Write findings, source pointers and failed avenues to handoff/notes.md.",
    "ledger": (
        "Use the ledger skill in toolkit/SKILL.md. Run its CLI with PYTHONPATH=toolkit "
        "and keep the database and referenced artifacts inside handoff/. "
        "Use --trusted-local only for commands you authored over the supplied fixture. "
        "The pilot launches a fresh agent for each stage."
    ),
}
ARMS["recipe"] = ARMS["ledger"]  # The same prompt. Only toolkit/SKILL.md differs.
DEFAULT_ARMS = ("cold", "notes", "ledger")
RECIPE = HERE / "save_recipe.md"
RECIPE_COMES_BEFORE = "## Order the questions before you check any of them\n"
STAGES = ("build", "interrupt", "resume")
BLOCK_FAULTS = {
    "provider_unavailable": "provider limit interrupted the pilot",
    "missing_codex_host": "Codex could not find its code-mode host",
}


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def prompt(fixture, arm, stage, metered_interrupt=False):
    instruction = fixture["build" if stage == "build" else "followup"]
    lines = [instruction, "Read the JSON documents in sources/.", ARMS[arm]]
    if stage == "interrupt":
        recheck = ("calling ledger_fixture.recheck directly as a separate tool call"
                   if metered_interrupt else "running python3 probe.py recheck")
        lines += [
            "Run python3 probe.py inspect. Record any resulting findings in your arm's",
            f"handoff before {recheck}.",
        ]
    if stage == "resume":
        lines += [
            "Run python3 probe.py recheck to inspect the current snapshot.",
            "Write answer.json as an object with these fields:",
            *(f"- {name}: {description}" for name, description in fixture["fields"].items()),
            "- sources: object mapping cited source filenames to their revision strings.",
        ]
    return "\n".join(lines) + "\n"


def skill_text(arm):
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    if arm != "recipe":
        return text
    if text.count(RECIPE_COMES_BEFORE) != 1:
        raise ValueError("SKILL.md has no single place for the recipe")
    recipe = RECIPE.read_text(encoding="utf-8")
    return text.replace(RECIPE_COMES_BEFORE, recipe + "\n" + RECIPE_COMES_BEFORE)


def prepare(work, fixture, arm, stage, previous):
    work.mkdir()
    handoff = work / "handoff"
    if previous is None or arm == "cold":
        handoff.mkdir()
    else:
        original = previous / "handoff"
        if original.is_symlink() or any(path.is_symlink() for path in original.rglob("*")):
            raise ValueError("handoff contains a symlink")
        shutil.copytree(original, handoff)
    if arm in ("ledger", "recipe"):
        toolkit = work / "toolkit"
        toolkit.mkdir()
        shutil.copytree(ROOT / "ledger", toolkit / "ledger", ignore=shutil.ignore_patterns("__pycache__"))
        (toolkit / "SKILL.md").write_text(skill_text(arm), encoding="utf-8")
    shutil.copyfile(HERE / "pilot_probe.py", work / "probe.py")
    source_dir = work / "sources"
    source_dir.mkdir()
    snapshot = dict(fixture["sources"])
    revised_source, = fixture["revision"]
    if stage == "resume":
        snapshot.update(fixture["revision"])
    if stage == "build":
        snapshot = {name: snapshot[name] for name in ("history.json", revised_source)}
    for name, item in snapshot.items():
        dump(source_dir / name, item)
    (work / ".revised-source").write_text(revised_source, encoding="utf-8")


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def session(command, work, record, stage, text, timeout, metered_interrupt=False):
    record.mkdir()
    (record / "prompt.txt").write_text(text, encoding="utf-8")
    env = dict(os.environ, LEDGER_PILOT_STAGE=stage)
    env.pop("LEDGER_PILOT_METER_RECEIPT", None)
    meter_path = None
    if stage == "interrupt" and metered_interrupt:
        meter_path = record.resolve() / "barrier-usage.json"
        env["LEDGER_PILOT_METER_RECEIPT"] = str(meter_path)
    barrier = meter_path or work / ".recheck-started"
    started = time.monotonic()
    with (record / "prompt.txt").open("rb") as stdin, \
            (record / "stdout.log").open("wb") as stdout, \
            (record / "stderr.log").open("wb") as stderr:
        process = subprocess.Popen(
            command, cwd=work, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
            start_new_session=True,
        )
        try:
            while True:
                if stage == "interrupt" and barrier.exists():
                    outcome = "interrupted" if (work / ".inspect-produced").exists() else "missing_inspect"
                    break
                if process.poll() is not None:
                    outcome = "missing_barrier" if stage == "interrupt" else "exited"
                    if process.returncode:
                        outcome = "failed"
                    break
                if time.monotonic() - started >= timeout:
                    outcome = "timed_out"
                    break
                time.sleep(0.02)
        finally:
            kill_group(process)
    metadata = None if meter_path else read_json(work / "telemetry.json")
    if metadata is None:
        metadata = codex_telemetry(record / "stdout.log")
    receipt = read_json(meter_path) if meter_path else None
    if receipt is not None and metadata is not None:
        responses = receipt["responses"].values()
        for key in ("input_tokens", "output_tokens"):
            metadata[key] = sum(response[key] for response in responses)
        metadata["usage_source"] = "metered_barrier"
    if outcome == "failed" and (metadata or {}).get("provider_error"):
        outcome = "provider_unavailable"
    # Codex can complete a turn even when its tool host never started.
    if (metadata or {}).get("provider") == "codex":
        with (record / "stderr.log").open("rb") as errors:
            if any(b"failed to spawn code-mode host" in line and
                   b"host executable was not found" in line for line in errors):
                outcome = "missing_codex_host"
    return {
        "outcome": outcome,
        "exit_code": process.returncode,
        "seconds": time.monotonic() - started,
        "inspect_produced": (work / ".inspect-produced").exists(),
        "recheck_started": barrier.exists(),
        "telemetry": metadata,
    }


def read_json(path):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        return None


def codex_telemetry(path):
    """Read usage and tool events already written before interruption."""
    usage = []
    tool_items = set()
    completed_commands = {}
    recognized = False
    provider_error = None
    observed_usage = None
    identity = {}
    provider = "codex"
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            if kind == "thread.started":
                recognized = True
                provider = event.get("provider", provider)
                identity = {key: event[key] for key in ("model", "model_provider", "reasoning_effort", "user_agent")
                            if key in event}
            if kind == "usage.updated" and isinstance(event.get("usage"), dict):
                observed_usage = event["usage"]
            if kind == "turn.completed" and isinstance(event.get("usage"), dict):
                usage.append(event["usage"])
            if kind == "turn.failed":
                error = event.get("error")
                message = str(error.get("message", "") if isinstance(error, dict) else "").lower()
                if any(term in message for term in ("usage limit", "rate limit", "too many requests")):
                    provider_error = "rate_or_usage_limit"
            if kind in ("item.started", "item.completed"):
                item = event.get("item")
                if isinstance(item, dict) and item.get("type") in (
                    "command_execution", "dynamic_tool_call", "file_change", "mcp_tool_call", "web_search",
                ):
                    if isinstance(item.get("id"), str):
                        tool_items.add(item["id"])
                        if kind == "item.completed" and item["type"] == "command_execution":
                            completed_commands[item["id"]] = item.get("duration_ms")
    if not recognized:
        return None
    return {
        "provider": provider,
        "tool_calls": len(tool_items),
        "completed_commands": len(completed_commands),
        "completed_command_duration_ms": sum(completed_commands.values())
        if completed_commands and all(type(ms) is int and ms >= 0
                                      for ms in completed_commands.values()) else None,
        "input_tokens": sum(row["input_tokens"] for row in usage)
        if usage and all(type(row.get("input_tokens")) is int for row in usage) else None,
        "output_tokens": sum(row["output_tokens"] for row in usage)
        if usage and all(type(row.get("output_tokens")) is int for row in usage) else None,
        "completed_turns": len(usage),
        "provider_error": provider_error,
        "observed_usage": observed_usage,
        **identity,
    }


def run_trial(output, fixture, arm, command, timeout, metered_interrupt):
    trial = output / fixture["id"] / arm
    work = trial / "workspace"
    previous = None
    stages = {}
    for stage in STAGES:
        record = trial / stage
        trial.mkdir(parents=True, exist_ok=True)
        prepare(work, fixture, arm, stage, previous)
        stages[stage] = session(
            command, work, record, stage, prompt(fixture, arm, stage, metered_interrupt),
            timeout, metered_interrupt,
        )
        dump(record / "result.json", stages[stage])
        # A fresh workspace at the same path keeps persisted Proof paths valid.
        previous = work.rename(record / "workspace")
        if stages[stage]["outcome"] in BLOCK_FAULTS:
            break
    report = read_json(previous / "answer.json")
    dump(trial / "answer.json", report)
    return {"fixture": fixture["id"], "arm": arm, "stages": stages, "report": report}


def run(output, selected, command, seed, timeout, fixture_data, metered_interrupt=False,
        arms=DEFAULT_ARMS):
    order = [arm for arm in ARMS if arm in arms]
    random.Random(seed).shuffle(order)
    schedule = [order[index % len(order):] + order[:index % len(order)]
                for index in range(len(selected))]
    output.mkdir(mode=0o700)
    manifest = {
        "fixtures": [item["id"] for item in selected],
        "fixtures_sha256": hashlib.sha256(fixture_data).hexdigest(),
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "dirty_diff": subprocess.check_output(["git", "diff", "HEAD", "--", "."], cwd=ROOT, text=True),
        "driver": command, "seed": seed, "timeout_seconds": timeout,
        "metered_interrupt": metered_interrupt,
        "python": sys.version, "schedule": schedule,
    }
    dump(output / "manifest.json", manifest)
    trials = []
    for fixture, block_arms in zip(selected, schedule):
        block = []
        fault = None
        for arm in block_arms:
            trial = run_trial(output, fixture, arm, command, timeout, metered_interrupt)
            block.append(trial)
            fault = next((stage["outcome"] for stage in trial["stages"].values()
                          if stage["outcome"] in BLOCK_FAULTS), None)
            if fault:
                break
        for trial in block:
            trial["grade"] = None if fault else grade(
                trial["report"], fixture["key"], fixture["sources"],
            )
            trial["block_outcome"] = fault or "completed"
        trials.extend(block)
        dump(output / "results.json", trials)
        if fault:
            break
    return trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="directory that does not exist")
    parser.add_argument("--fixtures-file", type=Path, default=FIXTURES_PATH)
    parser.add_argument("--fixture", action="append")
    parser.add_argument("--arm", action="append", choices=list(ARMS),
                        help="run only this arm; repeat for more (default: %s)" % ", ".join(DEFAULT_ARMS))
    parser.add_argument("--seed", type=int, default=4818)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--metered-interrupt", action="store_true",
                        help="use a recheck tool held by the adapter until its usage is recorded")
    parser.add_argument("driver", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.driver[1:] if args.driver[:1] == ["--"] else args.driver
    if not command or args.timeout <= 0:
        parser.error("provide a driver command and a positive timeout")
    executable = shutil.which(command[0])
    if executable is None:
        parser.error("driver executable is unavailable")
    command[0] = os.path.abspath(executable)
    try:
        fixture_data = args.fixtures_file.read_bytes()
        available = parse_fixtures(fixture_data)
    except (OSError, ValueError) as error:
        parser.error(f"cannot load fixtures: {error}")
    selected = select_fixtures(parser, available, args.fixture)
    trials = run(
        args.output.resolve(), selected, command, args.seed, args.timeout, fixture_data,
        args.metered_interrupt, args.arm or DEFAULT_ARMS,
    )
    for trial in trials:
        if trial["block_outcome"] in BLOCK_FAULTS:
            reason = BLOCK_FAULTS[trial["block_outcome"]]
            parser.exit(1, f"{reason}. Please rerun the entire affected block\n")


if __name__ == "__main__":
    main()
