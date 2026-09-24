"""The command line an Agent uses.

Every command prints JSON and nothing else, so the caller parses rather than
reads. A refusal prints its reason and exits non-zero: silence would let a
session carry on believing it wrote something.

One key holds one kind of thing, across every command. A key naming a thing
holds that thing's id, always a string: `hypothesis`, `claim`, `proof`,
`artifact`. A row sits under a key naming the row: `status`, `run`. A bare
lifecycle word is a `state`. Nothing is returned bare, because a caller that
has to know which command it ran in order to read the answer is a caller that
will read it wrong. The table in SKILL.md lists every shape.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger.store import Ledger, LedgerError  # noqa: E402
from ledger.validate import Invalid  # noqa: E402


def plain(value):
    if isinstance(value, sqlite3.Row):
        return {key: value[key] for key in value.keys()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return value


def emit(value) -> int:
    print(json.dumps(plain(value), indent=2, sort_keys=True, default=str))
    return 0


def who(args):
    return {"agent": args.agent, "session": args.session}


def command_init(led, args):
    return {"ledger": str(args.db), "schema": "created"}


def command_hypothesis(led, args):
    identifier = led.add_hypothesis(
        statement=args.statement, falsifier=args.falsifier, **who(args)
    )
    return {"hypothesis": identifier, "status": plain(led.status(identifier))}


def command_status(led, args):
    if args.set is None:
        return {"status": plain(led.status(args.hypothesis))}
    parent = args.parent
    if parent is None:
        parent = led.status(args.hypothesis)["seq"]
    led.declare_status(
        args.hypothesis, args.set, parent, args.agent, args.session,
        reason=args.reason, wake_when=args.wake_when, wake_check=args.wake_check,
    )
    # The new row, not the word that was asked for. It carries the seq a later
    # declaration needs as its parent, so the caller never has to read back.
    return {"status": plain(led.status(args.hypothesis))}


def command_search(led, args):
    return led.search(args.query, names=args.name or (), **who(args))


#: What `record --from` reads. Same fields as the flags, one place to look.
RECORD_FIELDS = (
    "form", "body", "falsifier", "names", "hypothesis", "direction",
    "proof_kind", "proof_body", "restatement", "horizon_days", "token",
)


def _one_claim(given, source) -> dict:
    """Check one claim read from a file, and refuse a field name it does not know.

    A field the command drops in silence costs you the field and says nothing,
    which is worse than a refusal you can read.
    """
    unknown = sorted(set(given) - set(RECORD_FIELDS))
    if unknown:
        raise Invalid(
            "%s holds fields this command does not know: %s"
            % (source, ", ".join(unknown))
        )
    missing = [
        name for name in ("form", "body", "falsifier", "names", "hypothesis",
                          "direction", "proof_kind", "proof_body", "token")
        if not given.get(name)
    ]
    if missing:
        raise Invalid("%s is missing %s" % (source, ", ".join(missing)))
    fields = {name: given.get(name) for name in RECORD_FIELDS}
    if isinstance(fields["names"], str):
        fields["names"] = [fields["names"]]
    return fields


def _record_fields(args) -> dict:
    """The claim to write, from a file or from the flags.

    A claim needs nine things and a shell line carrying nine things is one
    typo from a refusal that discards all nine. An agent writes a file more
    reliably than it writes a long command, and the skill asks for a claim
    every time one is made, so the friction was working against the
    instruction.
    """
    if args.source is None:
        fields = {name: getattr(args, name, None) for name in RECORD_FIELDS}
        fields["names"] = args.name
        fields["body"] = args.body if args.form == "prose" else json.loads(args.body)
        fields["proof_body"] = json.loads(args.proof_body)
        return fields

    with open(args.source) as handle:
        given = json.load(handle)
    if isinstance(given, list):
        raise Invalid("%s holds several claims; read it with _record_batch" % args.source)
    return _one_claim(given, args.source)


def _record_batch(args):
    """Every claim in the file, or None when the file holds only one.

    A list is the whole point: python starts once and the claims share one
    commit, instead of paying both per claim.
    """
    if args.source is None:
        return None
    with open(args.source) as handle:
        given = json.load(handle)
    if not isinstance(given, list):
        return None
    return [_one_claim(claim, args.source) for claim in given]


def _as_claim(fields) -> dict:
    proof = {"kind": fields["proof_kind"], "body": fields["proof_body"]}
    if fields.get("horizon_days") is not None:
        proof["horizon_days"] = fields["horizon_days"]
    return {
        "form": fields["form"],
        "body": fields["body"],
        "falsifier": fields["falsifier"],
        "names": fields["names"],
        "proof": proof,
        "relevance": {"hypothesis": fields["hypothesis"], "direction": fields["direction"]},
        "token": fields["token"],
        "restatement": fields.get("restatement"),
    }


def command_record(led, args):
    """One claim gives back `claim`, a list gives back `claims`.

    The shape mirrors what you handed in, so no key ever carries two kinds and
    a caller that passes one claim reads the same key it always did.
    """
    batch = _record_batch(args)
    if batch is not None:
        written = led.record_many([_as_claim(f) for f in batch], **who(args))
        proofs = [row for claim in written for row in plain(led.proofs_of(claim))]
        return {"claims": written, "proofs": proofs}

    fields = _record_fields(args)
    claim = led.record(**dict(_as_claim(fields), **who(args)))
    return {"claim": claim, "proofs": plain(led.proofs_of(claim))}


def command_observe(led, args):
    seen = led.observe(
        cwd=args.cwd,
        timeout=args.timeout,
        **dict(_as_claim(_record_fields(args)), **who(args))
    )
    return {"claim": seen["claim"], "proof": seen["proof"], "run": plain(seen["run"])}


def command_proof(led, args):
    proof = {"kind": args.kind, "body": json.loads(args.body)}
    if args.horizon_days is not None:
        proof["horizon_days"] = args.horizon_days
    return {"proof": led.add_proof(args.claim, proof, args.agent, args.session)}


def command_run(led, args):
    row = led.run(args.proof, cwd=args.cwd, timeout=args.timeout, **who(args))
    return {"run": plain(row)}


def command_attest(led, args):
    seq = led.attest(args.proof, args.verdict, note=args.note, **who(args))
    return {"run": plain(led.run_row(seq))}


def command_dossier(led, args):
    return led.dossier(args.hypothesis, cap=args.cap, agent=args.agent)


def command_wake(led, args):
    # `run` executes shell commands that other agents wrote into the store, so
    # it is asked for rather than assumed.
    return {
        "wake": led.wake_list(cap=args.cap, run=args.run_checks),
        "ran_checks": args.run_checks,
    }


def command_list(led, args):
    if args.cap < 1:
        raise LedgerError("a page holds at least one hypothesis")
    if args.offset < 0:
        raise LedgerError("an offset counts forward from the first hypothesis")
    return led.hypothesis_list(cap=args.cap, offset=args.offset)


def command_readback(led, args):
    seq = led.readback(args.claim, not args.unusable, note=args.note, **who(args))
    return {"readback": seq}


def command_retract(led, args):
    seq = led.retract(
        args.claim, args.because, args.reason, args.agent, args.session,
        run_seq=args.run_seq, other_claim_id=args.other,
    )
    return {"retraction": seq}


def command_artifact(led, args):
    digest = led.add_file(args.path, **who(args))
    return {"artifact": digest, "state": led.artifact_state(digest)}


def command_purge(led, args):
    led.purge(args.digest, reason=args.reason, agent=args.agent)
    return {"artifact": args.digest, "state": led.artifact_state(args.digest)}


def command_merge(led, args):
    return {"merge": led.merge(args.alias, args.survivor, args.reason, args.agent, args.session)}


def command_grade(led, args):
    return led.summary_of(args.claim)


def command_triage(led, args):
    seq = led.triage(
        args.hypothesis, args.cost, args.consequence, args.reason,
        args.agent, args.session,
    )
    return {"triage": seq, "hypothesis": args.hypothesis,
            "cost": args.cost, "consequence": args.consequence}


def command_queue(led, args):
    return led.queue(limit=args.limit)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ledger", description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--agent", default=os.environ.get("LEDGER_AGENT"))
    parser.add_argument("--session", default=os.environ.get("LEDGER_SESSION"))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init").set_defaults(run=command_init)

    hypothesis = sub.add_parser("hypothesis")
    hypothesis.add_argument("--statement", required=True)
    hypothesis.add_argument("--falsifier", required=True)
    hypothesis.set_defaults(run=command_hypothesis)

    status = sub.add_parser("status")
    status.add_argument("hypothesis")
    status.add_argument("--set", choices=("open", "deferred", "supported", "refuted", "withdrawn"))
    status.add_argument("--parent", type=int)
    status.add_argument("--reason")
    status.add_argument("--wake-when", dest="wake_when")
    status.add_argument("--wake-check", dest="wake_check")
    status.set_defaults(run=command_status)

    search = sub.add_parser("search")
    search.add_argument("query")
    search.add_argument("--name", action="append")
    search.set_defaults(run=command_search)

    def claim_arguments(parser):
        """The fields a Claim needs. `record` writes it, `observe` writes and runs it."""
        parser.add_argument("--from", dest="source",
                            help="a JSON file holding the whole claim, instead of the flags")
        parser.add_argument("--form", choices=("prose", "quantity", "relation"))
        parser.add_argument("--body")
        parser.add_argument("--falsifier")
        parser.add_argument("--name", action="append")
        parser.add_argument("--restatement")
        parser.add_argument("--hypothesis")
        parser.add_argument("--direction", choices=("supports", "refutes", "neutral"))
        parser.add_argument("--proof-kind", dest="proof_kind",
                            choices=("execution", "derivation", "citation", "measurement"))
        parser.add_argument("--proof-body", dest="proof_body")
        parser.add_argument("--horizon-days", dest="horizon_days", type=int)
        parser.add_argument("--token")

    record = sub.add_parser("record")
    claim_arguments(record)
    record.set_defaults(run=command_record)

    observe = sub.add_parser("observe")
    claim_arguments(observe)
    observe.add_argument("--timeout", type=int)
    observe.add_argument("--cwd", type=Path)
    observe.set_defaults(run=command_observe)

    proof = sub.add_parser("proof")
    proof.add_argument("--claim", required=True)
    proof.add_argument("--kind", required=True,
                       choices=("execution", "derivation", "citation", "measurement"))
    proof.add_argument("--body", required=True)
    proof.add_argument("--horizon-days", dest="horizon_days", type=int)
    proof.set_defaults(run=command_proof)

    run_parser = sub.add_parser("run")
    run_parser.add_argument("proof")
    run_parser.add_argument("--timeout", type=int)
    run_parser.add_argument("--cwd", type=Path)
    run_parser.set_defaults(run=command_run)

    attest = sub.add_parser("attest")
    attest.add_argument("proof")
    attest.add_argument("--verdict", required=True,
                        choices=("pass", "fail", "error", "inconclusive"))
    attest.add_argument("--note", required=True)
    attest.set_defaults(run=command_attest)

    dossier = sub.add_parser("dossier")
    dossier.add_argument("hypothesis")
    dossier.add_argument("--cap", type=int, default=5)
    dossier.set_defaults(run=command_dossier)

    listing = sub.add_parser("list")
    listing.add_argument("--cap", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0,
                         help="skip this many, to see past the first page")
    listing.set_defaults(run=command_list)

    wake = sub.add_parser("wake")
    # dest is not `run`: the dispatcher keeps each command's function there.
    wake.add_argument("--run", dest="run_checks", action="store_true",
                      help="execute each wake check; without it they are only shown")
    wake.add_argument("--cap", type=int, default=5)
    wake.set_defaults(run=command_wake)

    readback = sub.add_parser("readback")
    readback.add_argument("claim")
    readback.add_argument("--unusable", action="store_true")
    readback.add_argument("--note")
    readback.set_defaults(run=command_readback)

    retract = sub.add_parser("retract")
    retract.add_argument("claim")
    retract.add_argument("--because", required=True,
                         choices=("failing_run", "contradicting_claim", "withdrawn"))
    retract.add_argument("--reason", required=True)
    # dest, because `run` is the subcommand dispatch key that
    # set_defaults writes below, exactly as `wake --run` does.
    retract.add_argument("--run", type=int, dest="run_seq")
    retract.add_argument("--other")
    retract.set_defaults(run=command_retract)

    artifact = sub.add_parser("artifact")
    artifact.add_argument("path", type=Path)
    artifact.set_defaults(run=command_artifact)

    purge = sub.add_parser("purge")
    purge.add_argument("digest")
    purge.add_argument("--reason", required=True)
    purge.set_defaults(run=command_purge)

    merge = sub.add_parser("merge")
    merge.add_argument("alias")
    merge.add_argument("survivor")
    merge.add_argument("--reason", required=True)
    merge.set_defaults(run=command_merge)

    grade = sub.add_parser("grade")
    grade.add_argument("claim")
    grade.set_defaults(run=command_grade)

    triage = sub.add_parser("triage")
    triage.add_argument("hypothesis")
    triage.add_argument("--cost", required=True,
                        choices=("cheap", "moderate", "expensive"))
    triage.add_argument("--consequence", required=True,
                        choices=("decisive", "narrowing", "minor"))
    triage.add_argument("--reason", required=True)
    triage.set_defaults(run=command_triage)

    queue = sub.add_parser("queue")
    queue.add_argument("--limit", type=int, default=20)
    queue.set_defaults(run=command_queue)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        led = Ledger.create(args.db) if args.command == "init" else Ledger.open(args.db)
    except LedgerError as error:
        print(json.dumps({"error": str(error), "refused": "ledger"}))
        return 1
    try:
        return emit(args.run(led, args))
    except Invalid as error:
        print(json.dumps({"error": str(error), "refused": "structure"}))
        return 2
    except LedgerError as error:
        print(json.dumps({"error": str(error), "refused": "state"}))
        return 3
    except sqlite3.DatabaseError as error:
        print(json.dumps({"error": str(error), "refused": "schema"}))
        return 4
    finally:
        led.close()


if __name__ == "__main__":
    sys.exit(main())
