#!/usr/bin/env python3
"""Run Coordinator tests that support, but do not replace, clean-agent evals."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys


EVALS = Path(__file__).resolve().parent
MANIFEST = EVALS.parent / "coordinator" / "Cargo.toml"

# Each entry is (Cargo target arguments, exact test name). Keep the mapping
# narrow: these tests prove tool invariants, not agent behavior.
SCENARIOS: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "LARGE-PROPOSAL": (
        (("--test", "wp0_regressions"), "large_proposal_and_evidence_never_enter_tool_result_json"),
    ),
    "REASSIGN-01": (
        (("--test", "wp4"), "replacement_revokes_old_credential_and_preserves_logical_assignment"),
        (("--test", "wp4"), "result_wins_while_replacement_stages_and_new_attempt_is_aborted"),
    ),
    "EVIDENCE-MUTATION": (
        (("--test", "wp2"), "rejected_post_package_mutation_consumes_neither_evidence_nor_generation"),
    ),
    "CHECKER-ISOLATION": (
        (("--test", "wp0_regressions"), "checkers_cannot_share_repository_or_ordinary_scratch_paths"),
    ),
    "DIRECTORY-COLLISION": (
        (("--test", "wp0_regressions"), "recovery_preserves_a_forced_unowned_directory_collision"),
        (("--lib",), "repository::tests::forced_owned_collision_rotates_the_durable_claim_without_touching_collision"),
    ),
    "MIGRATION-01": (
        (("--test", "wp0_regressions"), "sanitized_v1_fixture_opens_with_expected_ids_states_and_foreign_keys"),
        (("--lib",), "storage::tests::v1_fixture_migrates_ids_attempts_results_and_plan_once"),
        (("--test", "migration"), "legacy_proposal_snapshot_reconstructs_from_matching_imported_worker"),
    ),
}

CLEAN_AGENT_ONLY = ("INCOMPLETE-CHECK", "TASK-01", "DISC-01")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario",
        action="append",
        choices=sorted((*SCENARIOS, *CLEAN_AGENT_ONLY)),
        help="run one mapped scenario; repeat to select more (default: all mapped)",
    )
    parser.add_argument("--list", action="store_true", help="list mappings and exit")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.list:
        for scenario in sorted(SCENARIOS):
            print(f"{scenario}: {len(SCENARIOS[scenario])} deterministic test(s)")
        for scenario in CLEAN_AGENT_ONLY:
            print(f"{scenario}: clean-agent-only")
        return 0

    requested = args.scenario or sorted(SCENARIOS)
    selected = [scenario for scenario in requested if scenario in SCENARIOS]
    for scenario in requested:
        if scenario in CLEAN_AGENT_ONLY:
            print(f"SKIP {scenario}: requires a true clean-agent run", flush=True)

    environment = os.environ.copy()
    environment["CARGO_TERM_COLOR"] = "never"
    failed = False
    for scenario in selected:
        for target, test_name in SCENARIOS[scenario]:
            command = [
                "cargo",
                "test",
                "--manifest-path",
                str(MANIFEST),
                *target,
                test_name,
                "--",
                "--exact",
            ]
            print(f"RUN {scenario}: {shlex.join(command)}", flush=True)
            result = subprocess.run(command, env=environment, check=False)
            if result.returncode:
                failed = True
                print(
                    f"FAIL {scenario}: {test_name} exited {result.returncode}",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                print(f"PASS {scenario}: {test_name}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
