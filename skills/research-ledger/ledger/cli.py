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


def refuse(category, error, code) -> int:
    print(json.dumps({"error": str(error), "refused": category}))
    return code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise Invalid(message)


def needs_writer(args):
    if args.command == "status":
        return args.set is not None
    if args.command in {"run", "observe"}:
        return bool(args.approve_local or args.approve_isolated or args.trusted_local)
    return args.command not in {"init", "dossier", "list", "wake", "show", "leases", "grade", "queue",
                                "overview"}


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
    current = led.status(args.hypothesis)
    if current is None:
        raise LedgerError("no hypothesis %s in this ledger" % args.hypothesis)
    if args.set is None:
        return {"status": plain(current)}
    parent = args.parent
    if parent is None:
        parent = current["seq"]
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
    "proof_kind", "proof_body", "restatement", "horizon_days", "token", "verdict", "note",
)


def _one_claim(given, source) -> dict:
    """Check one claim read from a file, and refuse a field name it does not know.

    A field the command drops in silence costs you the field and says nothing,
    which is worse than a refusal you can read.
    """
    if not isinstance(given, dict):
        raise Invalid("%s must hold a claim object" % source)
    unknown = sorted(set(given) - set(RECORD_FIELDS))
    if unknown:
        raise Invalid(
            "%s holds fields this command does not know: %s"
            % (source, ", ".join(unknown))
        )
    missing = [
        name for name in ("form", "body", "falsifier", "names", "hypothesis",
                          "direction", "proof_kind", "proof_body")
        if not given.get(name)
    ]
    if missing:
        raise Invalid("%s is missing %s" % (source, ", ".join(missing)))
    fields = {name: given.get(name) for name in RECORD_FIELDS}
    if isinstance(fields["names"], str):
        fields["names"] = [fields["names"]]
    if not isinstance(fields["names"], list):
        raise Invalid("%s needs names as a list" % source)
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
        if args.form is None or args.body is None or args.proof_body is None:
            raise Invalid("provide --form, --body and --proof-body or use --from")
        fields["body"] = args.body if args.form == "prose" else json.loads(args.body)
        fields["proof_body"] = json.loads(args.proof_body)
        return fields

    given = _load_claim_file(args.source)
    if isinstance(given, list):
        raise Invalid("%s holds several claims; use record to write a batch" % args.source)
    return _one_claim(given, args.source)


def _load_claim_file(source):
    try:
        with open(source, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise Invalid("cannot read claims from %s: %s" % (source, error)) from error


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
        "verdict": fields.get("verdict"),
        "note": fields.get("note"),
    }


def command_record(led, args):
    """Save a finding, with its test or its verdict when you have one.

    One claim gives back `claim`, a list gives back `claims`. The shape mirrors
    what you handed in, so no key ever carries two kinds and a caller that
    passes one claim reads the same key it always did.
    """
    running = wants_run(args)
    if not running and (args.cwd is not None or args.timeout is not None):
        raise Invalid("--cwd and --timeout apply to a command that runs; add --run")
    given = _load_claim_file(args.source) if args.source is not None else None
    if isinstance(given, list):
        if running:
            raise Invalid("a list is saved and not run; run each proof after, or save one claim")
        batch = [_as_claim(_one_claim(item, args.source)) for item in given]
        saved = led.save_many(batch, **who(args))
        answer = {"claims": [one["claim"] for one in saved],
                  "runs": [plain(one["run"]) for one in saved if one["run"] is not None]}
    else:
        fields = _record_fields(args) if given is None else _one_claim(given, args.source)
        draft = _as_claim(fields)
        if running:
            if draft["proof"]["kind"] != "execution":
                raise Invalid(
                    "the store runs commands only; give a %s its verdict and note"
                    % draft["proof"]["kind"])
            seen, review = save_and_run(led, args, draft)
            if review is not None:
                return review
            saved = [seen]
        else:
            saved = led.save_many([draft], **who(args))
        answer = {"claim": saved[0]["claim"]}
        if saved[0]["run"] is not None:
            answer["run"] = plain(saved[0]["run"])

    claims = [one["claim"] for one in saved]
    return dict(
        answer,
        proofs=[row for claim in claims for row in plain(led.proofs_of(claim))],
        similar=[row for one in saved for row in one["similar"]],
        # Nobody has tested these yet. A saved claim proves nothing by itself.
        unrun_proofs=[name for claim in claims for name in led.unrun_proofs(claim)],
        unattested_proofs=[name for claim in claims for name in led.unattested_proofs(claim)],
    )


def wants_run(args):
    return (args.run_proof or args.trusted_local or args.approve_local is not None
            or wants_isolation(args))


def wants_isolation(args):
    return args.isolated or args.approve_isolated is not None


def review_result(args, review):
    approval = args.approve_isolated if wants_isolation(args) else args.approve_local
    if approval is None:
        return review
    if approval != review["approval"]:
        raise LedgerError("approval does not match the current execution request")
    if not wants_isolation(args):
        args.cwd = Path(review["execution"]["cwd"])
    args.timeout = review["execution"]["timeout_seconds"]
    return None


def save_and_run(led, args, draft):
    """Save a claim and run its command. Without an approval, only show it."""
    prepared = led._prepare(draft)
    if not args.trusted_local:
        review = review_result(args, led.review_execution(
            prepared["kind"], prepared["proof_body"], cwd=args.cwd, timeout=args.timeout,
            operation="observe", draft=draft, isolated=wants_isolation(args),
        ))
        if review is not None:
            return None, dict(review, similar=led.similar_to(draft))
    fields = {key: value for key, value in draft.items() if key not in ("verdict", "note")}
    return led.observe(cwd=args.cwd, timeout=args.timeout, isolated=wants_isolation(args),
                       **dict(fields, **who(args))), None


def command_observe(led, args):
    """The older name for `record --run`. Scripts still call it."""
    seen, review = save_and_run(led, args, _as_claim(_record_fields(args)))
    if review is not None:
        return review
    return {"claim": seen["claim"], "proof": seen["proof"], "run": plain(seen["run"]),
            "similar": seen["similar"]}


def command_proof(led, args):
    proof = {"kind": args.kind, "body": json.loads(args.body)}
    if args.horizon_days is not None:
        proof["horizon_days"] = args.horizon_days
    return {"proof": led.add_proof(args.claim, proof, args.agent, args.session)}


def command_run(led, args):
    if not args.trusted_local:
        proof = led.proof(args.proof)
        if proof is None:
            raise LedgerError("no proof %s in this ledger" % args.proof)
        review = review_result(args, led.review_execution(
            proof["kind"], json.loads(proof["body"]), cwd=args.cwd, timeout=args.timeout,
            operation="run", proof=proof["id"], author=proof["added_by"], isolated=wants_isolation(args),
        ))
        if review is not None:
            return review
    row = led.run(args.proof, cwd=args.cwd, timeout=args.timeout, isolated=wants_isolation(args),
                  **who(args))
    return {"run": plain(row)}


def command_attest(led, args):
    seq = led.attest(args.proof, args.verdict, note=args.note, **who(args))
    return {"run": plain(led.run_row(seq))}


def command_dossier(led, args):
    return led.dossier(args.hypothesis, cap=args.cap, agent=args.agent)


def command_wake(led, args):
    if args.run_checks != bool(args.approve_local or args.trusted_local):
        raise Invalid("execute wake checks with --run and --approve-local or --trusted-local")
    return {
        "wake": led.wake_list(cap=args.cap, run=args.run_checks, approval=args.approve_local),
        "ran_checks": args.run_checks,
    }


def command_list(led, args):
    if args.cap < 1:
        raise LedgerError("a page holds at least one hypothesis")
    if args.offset < 0:
        raise LedgerError("an offset counts forward from the first hypothesis")
    return led.hypothesis_list(cap=args.cap, offset=args.offset)


def command_overview(led, args):
    if args.limit < 1 or args.cap < 1:
        raise LedgerError("a page holds at least one hypothesis")
    if args.offset < 0:
        raise LedgerError("an offset counts forward from the first settled hypothesis")
    return led.overview(limit=args.limit, cap=args.cap, offset=args.offset)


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
    if args.retract is not None:
        led.retract_merge(args.retract, args.reason, args.agent)
        return {"merge": args.retract, "state": "retracted"}
    if not args.alias or not args.survivor:
        raise Invalid("name the alias and the surviving name, or pass --retract")
    if not args.reason:
        raise Invalid("say why the two names mean one thing")
    return {"merge": led.merge(args.alias, args.survivor, args.reason,
                               args.agent, args.session)}


def command_bears(led, args):
    """Attach an existing claim to another hypothesis.

    `record` sets one hypothesis per claim. Without this an agent that measured
    something bearing on an older hypothesis had nowhere to put the connection,
    which happened during the experiment in RESULT.md.
    """
    led.add_relevance(args.claim, args.hypothesis, args.direction, args.agent, args.session)
    return {"claim": args.claim, "hypothesis": args.hypothesis, "direction": args.direction}


def command_rephrase(led, args):
    parent = args.parent
    if parent is None:
        held = led.phrasings(args.claim)
        if not held:
            raise LedgerError("no claim %s in this ledger" % args.claim)
        parent = held[-1]["seq"]
    seq = led.add_phrasing(args.claim, args.body, parent, args.agent, args.session, args.reason)
    return {"claim": args.claim, "phrasing": seq}


def command_contradict(led, args):
    return {
        "contradiction": led.declare_contradiction(
            args.claim, args.other, args.reason, args.agent, args.session
        )
    }


def command_supersede(led, args):
    return {
        "supersession": led.supersede(
            args.claim, args.replaces, args.agent, args.session, args.reason
        )
    }


def command_leases(led, args):
    """Who holds what, and who died holding it.

    An expired lease nobody released is the record of an agent that stopped
    mid-run, and the work it held is free again.
    """
    return {"live": plain(led.live_leases()), "abandoned": plain(led.abandoned_leases())}


def command_show(led, args):
    """Read one record, whatever kind it is.

    The id says which kind: `c_` a claim, `p_` a proof, `h_` a hypothesis,
    `sha256:` an artifact, and a number a run. Anything else is a file or a
    source that a proof names. One command rather than six, because an agent
    holds a smaller protocol that way.
    """
    given = args.id
    if given.startswith("c_"):
        row = led.claim_row(given)
        if row is None:
            raise LedgerError("no claim %s in this ledger" % given)
        return {
            "kind": "claim",
            "claim": given,
            "subject": plain(row),
            "body": led.reads_as(given),
            "stated": led.current_phrasing(given),
            "names": led.names_of(given),
            "grade": led.grade(given),
            "state": led.claim_state(given),
            "phrasings": plain(led.phrasings(given)),
            "proofs": plain(led.proofs_of(given)),
            "relevances": plain(led.relevances_of(given)),
            "assertions": plain(led.claim_assertions(given)),
            "unrun_proofs": led.unrun_proofs(given),
            "unattested_proofs": led.unattested_proofs(given),
            "complaints": led.complaints([given]),
            "dependents": led.dependents(claim=given),
        }
    if given.startswith("p_"):
        row = led.proof(given)
        if row is None:
            raise LedgerError("no proof %s in this ledger" % given)
        return {
            "kind": "proof",
            "proof": given,
            "claim": row["claim_id"],
            "subject": plain(row),
            "runs": plain(led.runs(given)),
        }
    if given.startswith("h_"):
        if led.hypothesis_row(given) is None:
            raise LedgerError("no hypothesis %s in this ledger" % given)
        status = led.status(given)
        answer = led.dossier(given, cap=args.cap, agent=args.agent)
        if answer["readback_due"] is None:
            del answer["readback_due"]
        return dict(answer, kind="hypothesis", state=status["status"], status=plain(status))
    if given.startswith("sha256:"):
        row = led.artifact(given)
        if row is None:
            raise LedgerError("no artifact %s in this ledger" % given)
        return {
            "kind": "artifact",
            "artifact": given,
            "subject": plain(row),
            "state": led.artifact_state(given),
            "matches_hash": led.rehash(given),
            "observations": plain(led.artifact_observations(given)),
            "dependents": led.dependents(source=given),
        }
    if given.isdigit():
        row = led.run_row(int(given))
        if row is None:
            raise LedgerError("no run %s in this ledger" % given)
        state = led.run_state(int(given))
        answer = {
            "kind": "run",
            "run": plain(row),
            "proof": row["proof_id"],
            "state": state["state"],
            "age_days": state["age_days"],
        }
        details = json.loads(row["environment"] or "{}").get("execution")
        if details is not None:
            answer["execution"] = details
        if state["reason"]:
            answer["reason"] = state["reason"]
        return answer
    dependents = led.dependents(source=given)
    if not dependents:
        raise LedgerError(
            "cannot place %r: a claim starts c_, a proof p_, a hypothesis h_, "
            "an artifact sha256:, and a run is a number. No proof names it as a "
            "file or a source either" % given
        )
    return {"kind": "source", "source": given, "dependents": dependents}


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
    parser = JsonArgumentParser(prog="ledger", description=__doc__)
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
        parser.add_argument("--token", help="a token from `search`; the ledger searches anyway")
        parser.add_argument("--verdict", choices=("pass", "fail", "error", "inconclusive"),
                            help="your judgement of a citation, derivation or measurement")
        parser.add_argument("--note", help="why you judged it so")

    def local_execution_flags(parser, isolated=False):
        choices = parser.add_mutually_exclusive_group()
        choices.add_argument("--approve-local", metavar="APPROVAL",
                             help="run the reviewed request with local user privileges")
        choices.add_argument("--trusted-local", action="store_true",
                             help="run commands from a locally trusted caller")
        if isolated:
            choices.add_argument("--isolated", action="store_true",
                                 help="preview a Linux Bubblewrap execution")
            choices.add_argument("--approve-isolated", metavar="APPROVAL",
                                 help="run the reviewed request inside Linux Bubblewrap")

    record = sub.add_parser("record")
    claim_arguments(record)
    # dest is not `run`: the dispatcher keeps each command's function there.
    record.add_argument("--run", dest="run_proof", action="store_true",
                        help="show the command, and with an approval save the claim and run it")
    record.add_argument("--timeout", type=int)
    record.add_argument("--cwd", type=Path)
    local_execution_flags(record, isolated=True)
    record.set_defaults(run=command_record)

    observe = sub.add_parser("observe")
    claim_arguments(observe)
    observe.add_argument("--timeout", type=int)
    observe.add_argument("--cwd", type=Path)
    local_execution_flags(observe, isolated=True)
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
    local_execution_flags(run_parser, isolated=True)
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

    overview = sub.add_parser("overview")
    overview.add_argument("--limit", type=int, default=20,
                          help="how many open, unjudged and waiting questions to show")
    overview.add_argument("--cap", type=int, default=50, help="how many settled questions to show")
    overview.add_argument("--offset", type=int, default=0,
                          help="skip this many settled questions, to see past the first page")
    overview.set_defaults(run=command_overview)

    listing = sub.add_parser("list")
    listing.add_argument("--cap", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0,
                         help="skip this many, to see past the first page")
    listing.set_defaults(run=command_list)

    wake = sub.add_parser("wake")
    local_execution_flags(wake)
    # dest is not `run`: the dispatcher keeps each command's function there.
    wake.add_argument("--run", dest="run_checks", action="store_true",
                      help="execute each wake check; without it they are only shown")
    wake.add_argument("--cap", type=int, default=5)
    wake.set_defaults(run=command_wake)

    readback = sub.add_parser("readback")
    readback.add_argument("claim")
    verdict = readback.add_mutually_exclusive_group()
    verdict.add_argument("--usable", action="store_true", help="the default")
    verdict.add_argument("--unusable", action="store_true")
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
    merge.add_argument("alias", nargs="?")
    merge.add_argument("survivor", nargs="?")
    merge.add_argument("--reason")
    merge.add_argument("--retract", type=int,
                       help="undo the merge with this seq, instead of making one")
    merge.set_defaults(run=command_merge)

    bears = sub.add_parser("bears")
    bears.add_argument("--claim", required=True)
    bears.add_argument("--hypothesis", required=True)
    # No argparse `choices` here on purpose. A choices error prints usage text
    # to stderr and exits 2, which breaks the rule that every refusal comes back
    # as JSON an agent can read. The store checks the direction and says so.
    bears.add_argument("--direction", required=True)
    bears.set_defaults(run=command_bears)

    rephrase = sub.add_parser("rephrase")
    rephrase.add_argument("--claim", required=True)
    rephrase.add_argument("--body", required=True)
    rephrase.add_argument("--reason", required=True)
    rephrase.add_argument("--parent", type=int,
                          help="the phrasing this one follows; the newest by default")
    rephrase.set_defaults(run=command_rephrase)

    contradict = sub.add_parser("contradict")
    contradict.add_argument("--claim", required=True)
    contradict.add_argument("--with", dest="other", required=True)
    contradict.add_argument("--reason", required=True)
    contradict.set_defaults(run=command_contradict)

    supersede = sub.add_parser("supersede")
    supersede.add_argument("--claim", required=True)
    supersede.add_argument("--replaces", required=True)
    supersede.add_argument("--reason", required=True)
    supersede.set_defaults(run=command_supersede)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.add_argument("--cap", type=int, default=5, help="the length of each list on a question")
    show.set_defaults(run=command_show)

    sub.add_parser("leases").set_defaults(run=command_leases)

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
    try:
        args = build_parser().parse_args(argv)
        if needs_writer(args) and not all((value or "").strip() for value in (args.agent, args.session)):
            raise Invalid("this command needs nonblank --agent and --session")
    except Invalid as error:
        return refuse("structure", error, 2)
    try:
        led = Ledger.create(args.db) if args.command == "init" else Ledger.open(args.db)
    except LedgerError as error:
        return refuse("ledger", error, 1)
    except sqlite3.DatabaseError as error:
        return refuse("schema", error, 4)
    try:
        return emit(args.run(led, args))
    except (Invalid, json.JSONDecodeError) as error:
        return refuse("structure", error, 2)
    except (LedgerError, LookupError, OSError) as error:
        return refuse("state", error, 3)
    except sqlite3.DatabaseError as error:
        return refuse("schema", error, 4)
    finally:
        led.close()


if __name__ == "__main__":
    sys.exit(main())
