"""Client for the checked P0 task entry."""

from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .data import read_json, write_json
import json


PROTOCOL = "pilot-interface-output-ready-v2"


def supports_explicit_plus(executable):
    """Only enable PLUS FIX on a pilot that advertises the closure v2 semantics."""
    try:
        response = subprocess.run(
            [str(Path(executable).resolve()), "capabilities"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        capability = json.loads(response.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError(f"cannot read P0 capabilities: {exc}") from exc
    return (
        capability.get("schema") == "curpq-pilot-capabilities-v4"
        and capability.get("runtime_protocol") == "curpq-pilot-closure-v2"
        and capability.get("fix_closures", {}).get("PLUS", {}).get("supported") is True
    )


def checked_signature(reply):
    program = reply.get("native_program")
    if (
        reply.get("protocol") != PROTOCOL
        or not isinstance(program, str)
        or not program
        or reply.get("physical_signature") != sha256(program.encode()).hexdigest()
    ):
        raise ValueError("invalid P0 native program or signature")
    return reply["physical_signature"]


def execution_matches(preflight, reply):
    """Require the checked commands and native evidence for their key decisions."""
    if checked_signature(preflight) != checked_signature(reply):
        return False
    commands = reply["native_program"].splitlines()
    events = reply.get("statistics_events", [])
    if [e["text"] for e in events if e["event"] == "instruction"] != commands:
        return False
    bodies = {}
    aliases = {}

    def has(event, **facts):
        return any(
            e["event"] == event and all(e.get(k) == v for k, v in facts.items())
            for e in events
        )

    def resolve(producer, ports):
        while producer in aliases:
            producer, mapping = aliases[producer]
            ports = [mapping[p] for p in ports]
        return producer, ports

    for line in commands:
        kind, number, *args = line.split()
        slot = int(number)
        if kind == "WALK" and args[5] == "1":
            bodies[slot] = args[7]
            event, facts = "body_declaration", {
                "operator_id": slot,
                "entry_port": int(args[3]),
                "body_regex": args[7],
            }
        elif kind == "WALK":
            event, facts = "walk", {
                "operator_id": slot,
                "upstream": int(args[0]),
                "entry_port": int(args[3]),
                "requested_regex": args[7],
                "seed": args[6],
                "direction": "reverse" if args[3] == args[2] else "forward",
            }
        elif kind == "JOIN":
            event, facts = "wcoj", {
                "operator_id": slot,
                "variable_order": [int(v) for v in args[1 : 1 + int(args[0])]],
            }
        elif kind == "READ":
            event, facts = "cache_read", {
                "consumer": slot,
                "producer": int(args[0]),
                "occurrence": int(args[1]),
                "direction": args[-1],
            }
        elif kind == "MATERIALIZE":
            event, facts = "materialization", {"producer": slot, "origin": args[2]}
        elif kind in ("FIX", "FIX_PLUS"):
            event, facts = "fix", {
                "operator_id": slot,
                "body_operator": int(args[0]),
                "mode": args[-1],
                "body_regex": bodies[int(args[0])],
            }
        elif kind in ("FIX_READ", "FIX_READ_PLUS"):
            producer, _, _, fs, ft, ps, pt, occurrence = map(int, args[:8])
            owner, _ = resolve(producer, [ps, pt])
            if not has(
                "fix_input",
                consumer=slot,
                producer=producer,
                table_owner=owner,
                producer_ports=[ps, pt],
                formal_ports=[fs, ft],
                body_occurrence=occurrence,
                coverage="full",
                direction="out",
                production="external_read",
            ):
                return False
            materializations = [
                i
                for i, e in enumerate(events)
                if e["event"] == "materialization" and e.get("producer") == owner
            ]
            reads = [
                i
                for i, e in enumerate(events)
                if e["event"] == "fix_input" and e.get("consumer") == slot
            ]
            if (
                len(materializations) != 1
                or len(reads) != 1
                or materializations[0] >= reads[0]
            ):
                return False
            if (
                sum(
                    e["event"] == "walk" and e.get("operator_id") == owner
                    for e in events
                )
                > 1
            ):
                return False
            event, facts = "fix", {
                "operator_id": slot,
                "body_operator": producer,
                "mode": "external_body",
                "production": "external_read",
                "body_regex": args[-1],
            }
        elif kind == "ALIAS":
            producer, ps, pt, x, y = map(int, args)
            aliases[slot] = (producer, {x: ps, y: pt})
            event, facts = "relation_alias", {
                "operator_id": slot,
                "producer": producer,
            }
        elif kind == "UNION":
            for i in range(int(args[2])):
                dep, src, dst = map(int, args[5 + 3 * i : 8 + 3 * i])
                owner, ports = resolve(dep, [src, dst])
                # Earlier pilot releases have no union_input trace for direct branches.
                if (
                    dep in aliases or any(e["event"] == "union_input" for e in events)
                ) and not has(
                    "union_input",
                    consumer=slot,
                    producer=dep,
                    table_owner=owner,
                    producer_ports=[src, dst],
                    owner_ports=ports,
                    physical_copy=False,
                ):
                    return False
            event, facts = "operator_complete", {"operator_id": slot}
        elif kind in ("OUTPUT", "COUNT_OUTPUT"):
            continue
        else:
            return False
        if kind in ("FIX_PLUS", "FIX_READ_PLUS"):
            facts.update(
                closure_kind="PLUS",
                min_body_rounds=1,
                result_initialization="empty",
                first_frontier="identity",
            )
        acceptable = (
            {event, "materialization_reuse"} if kind == "MATERIALIZE" else {event}
        )
        if not any(
            e["event"] in acceptable and all(e.get(k) == v for k, v in facts.items())
            for e in events
        ):
            return False
    return True


def check(executable, task):
    """Return the checked, normalized physical identity for hard-plan rescoring."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        write_json(root / "task.json", task)
        write_json(
            root / "context.json", {"graph_id": "compile-only", "budget_gib": None}
        )
        try:
            subprocess.run(
                [
                    str(Path(executable).resolve()),
                    "check",
                    "--task",
                    str(root / "task.json"),
                    "--context",
                    str(root / "context.json"),
                    "--reply",
                    str(root / "reply.json"),
                    "--rows",
                    str(root / "rows.tsv"),
                ],
                check=True,
                timeout=30,
            )
            reply = read_json(root / "reply.json")
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"P0 check could not run: {exc}") from exc
    if (
        reply.get("plan_id") != task["plan_id"]
        or reply.get("graph_id") != "compile-only"
    ):
        raise ValueError("P0 check identifies a different task")
    if reply.get("status") != "ok":
        raise ValueError(reply.get("reason", "P0 check rejected plan"))
    return checked_signature(reply)
