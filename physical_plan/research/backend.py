"""Lossless hard-plan handoff to cuRPQ (native-atom-boundaries, a165624).

Every legal research plan has a complete, versioned task. A lowering either
implements the selected operators or identifies an unsupported capability.
"""
from hashlib import sha256
import json

from .representation import validate_plan
from .interfaces import pilot_interfaces, required_join_materializations

CAPABILITY = "curpq-a165624-three-matrix-1"


def fingerprint(obj):
    return sha256(
        json.dumps(
            json.loads(json.dumps(obj, allow_nan=False)),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


class Unsupported(ValueError):
    """The selected operation cannot be lowered under this backend contract."""


def _path(l, i, reverse=False):
    kind, children = l.kinds[i], l.children[i]
    if kind == "LABEL":
        label = l.labels[i]
        if (
            not label
            or any(ch in label for ch in "[]\t\r\n")
            or label.startswith(("<~", "<%"))
        ):
            raise Unsupported("reserved or unrepresentable native label")
        return (
            "[<~" + label + ">]" if bool(l.inverse[i]) != reverse else "[" + label + "]"
        )
    if kind in ("CONCAT", "ALT"):
        order = reversed(children) if reverse and kind == "CONCAT" else children
        return (
            "("
            + ("|" if kind == "ALT" else "").join(_path(l, j, reverse) for j in order)
            + ")"
        )
    return (
        "("
        + _path(l, children[0], reverse)
        + ")"
        + {"OPT": "?", "STAR": "*", "PLUS": "+"}[kind]
    )


def _spine(l, i):
    if l.kinds[i] != "CONCAT":
        return [i]
    return [leaf for child in l.children[i] for leaf in _spine(l, child)]


def _walk(l, op):
    pieces = op["route"]
    src, dst = op["endpoint_pair"]
    entry = op["entry"]
    if len(pieces) == 1:
        i = pieces[0][0]
        regex = _path(l, i)
        stops = _spine(l, i)
        oriented = [(l.endpoints[j], _path(l, j)) for j in stops]
    else:
        oriented = [
            (
                l.endpoints[j] if sign == 1 else l.endpoints[j][::-1],
                _path(l, j, sign == -1),
            )
            for j, sign in pieces
        ]
        regex = "".join(exp for _, exp in oriented)
    if entry in (src, dst):
        return src, dst, regex, "forward" if entry == src else "reverse", []
    split = next(
        (j for j, (ends, _) in enumerate(oriented) if j and ends[0] == entry), None
    )
    if split is None:
        raise Unsupported("interior entry lacks a native concatenation cut")
    return (
        src,
        dst,
        regex,
        "start-middle",
        [
            "".join(exp for _, exp in oriented[:split]),
            "".join(exp for _, exp in oriented[split:]),
        ],
    )


def _native(l, program, output):
    if output not in ("collect", "count"):
        raise ValueError("output must be count or collect")
    ops = program["operators"]
    if any(op.get("retained_ports") for op in ops):
        raise Unsupported(
            "fused WALK must preserve correlated interior witness columns"
        )
    by_id = {o["id"]: o for o in ops}
    root = by_id[program["root"]]
    if any(t["kind"] in ("integer", "string") for t in l.ports):
        raise Unsupported("native constant-bound ports and constant predicates")
    if root["materialize"]:
        raise Unsupported("explicit reusable materialization of the final result")
    atoms, predicates, materializations = [], [], []
    rows, special = [], None
    if root["operator"] == "WALK":
        kind = "rpq"
        src, dst, expr, mode, pieces = _walk(l, root)
        columns = [src, dst]
        if root["access"] == "closed_loop" and len(ops) == 1:
            special = ["--regex", expr, "--diagonal-only"]
        elif len(ops) == 2 and root["access"] == "verify_pair":
            driver = by_id[root["inputs"][0]]
            if driver["operator"] != "WALK":
                raise Unsupported("verification driver is not a single WALK")
            a, b, drv, drmode, _ = _walk(l, driver)
            if (
                (a, b) != (src, dst)
                or src == dst
                or a == b
                or l.output != [src]
                or mode != "forward"
                or drmode != "forward"
                or driver["access"] != "enumerate"
                or driver["materialize"]
                or "<~" in drv
            ):
                raise Unsupported(
                    "native verify requires a forward unrestricted driver, correlated pairs and DISTINCT source"
                )
            special = ["--regex", expr, "--candidate-driver", drv]
            columns = [src, src]
        elif root["access"] == "cached_walk":
            i = root["components"][0]
            if len(ops) != 2 or l.kinds[i] != "CONCAT":
                raise Unsupported(
                    "native cached transition substitution inside a general automaton"
                )
            left, right = l.children[i]
            driver = by_id[root["inputs"][0]]
            if (
                root["cached_roots"] != [right]
                or src == dst
                or driver["access"] != "enumerate"
                or _walk(l, driver)[3] != "forward"
                or root["entry"] != src
            ):
                raise Unsupported(
                    "native loop-cache requires a complete forward right relation"
                )
            rows = [
                ["regex", expr],
                ["plan", "loop-cache"],
                ["start-segment", "0"],
                ["segment", "left", _path(l, left), "out", "inline"],
                ["segment", "cache", _path(l, right), "out", "reuse"],
            ]
        elif len(ops) == 2 and root["access"] == "extend":
            driver = by_id[root["inputs"][0]]
            if driver["operator"] != "WALK" or driver["access"] != "enumerate":
                raise Unsupported(
                    "native extension requires an independently computed left WALK"
                )
            a, b, drv, drmode, _ = _walk(l, driver)
            if (
                not driver["materialize"]
                or b != src
                or a == b
                or src == dst
                or a == dst
                or drmode != "forward"
                or mode != "forward"
                or set(l.output) - {a, dst}
                or set(driver["schema"]) != {a, b}
            ):
                raise Unsupported(
                    "native pipeline needs one stored left path then forward extension"
                )
            columns = [a, dst]
            rows = [
                ["regex", drv + expr],
                ["plan", "left-first-pipeline"],
                ["start-segment", "0"],
                ["segment", "left", drv, "out", "reuse"],
                ["segment", "right", expr, "out", "inline"],
            ]
        elif len(ops) != 1 or root["access"] != "enumerate":
            raise Unsupported("correlated WALK DAG or scoped body invocation")
        else:
            if src == dst:
                raise Unsupported("RPQ self-endpoint needs native diagonal selection")
            rows = [["regex", expr], ["plan", mode]]
            if pieces:
                rows += [
                    ["start-segment", "1"],
                    ["segment", "left", pieces[0], "in", "inline"],
                    ["segment", "right", pieces[1], "out", "reuse"],
                ]
        if special:
            if output != "collect":
                raise Unsupported(
                    "boundary protocol uses collect with a projected answer"
                )
            if l.output != [src]:
                raise Unsupported("boundary protocol projects only the entry vertex")
            return {
                "format": "curpq-boundary-argv-v1",
                "kind": kind,
                "arguments": special,
                "columns": columns,
                "output_mode": output,
            }
        if output == "collect" and any("<~" in field for row in rows for field in row):
            raise Unsupported(
                "standalone PlanIR collect forces built-in oracle for inverse labels"
            )
    elif root["operator"] == "JOIN":
        kind = "crpq"
        columns = root["variable_order"]
        var = lambda v: "v" + str(v)
        rows = [
            ["variables", ",".join(map(var, columns))],
            ["order", ",".join(map(var, columns))],
        ]
        keys = {}
        used = {root["id"]}
        for slot in root["inputs"]:
            item = by_id[slot]
            shared = item["access"] == "reuse"
            w = by_id[item["inputs"][0]] if shared else item
            if (
                w["operator"] != "WALK"
                or w["inputs"]
                or w["access"] != "enumerate"
                or not w["materialize"]
            ):
                raise Unsupported(
                    "WCOJ requires independently prepared indexed binary relations"
                )
            if (
                len(w["components"]) == 1
                and l.kinds[w["components"][0]] == "LABEL"
                and not l.inverse[w["components"][0]]
            ):
                raise Unsupported(
                    "explicit single-edge WALK collapses to an index read in this backend"
                )
            key = "w" + str(w["id"])
            name = "reuse" + str(slot) if shared else key
            src, dst, expr, mode, pieces = _walk(l, w)
            if shared:
                # An alias renames logical columns. A fused producer can store
                # its regex with the destination as its first physical column.
                source_ports = l.endpoints[w["covered"][0]]
                target_ports = l.endpoints[item["components"][0]]
                renaming = dict(zip(source_ports, target_ports))
                src, dst = renaming[src], renaming[dst]
            atoms.append((name, src, dst, expr, mode, pieces))
            keys[name] = key
            used.update((slot, w["id"]))
        if used != set(by_id):
            raise Unsupported("multi-stage WCOJ or reusable subplan")
        required_labels = {}
        for i in root["components"]:
            k = l.kinds[i]
            if k == "LABEL":
                a, b = l.endpoints[i]
                atoms.append(("r" + str(i), a, b, _path(l, i), "forward", []))
            elif k == "NEQ":
                a, b = l.predicates[i]
                predicates.append(["distinct", var(a), var(b)])
            elif k == "NODE_LABEL":
                variable, label = var(l.predicates[i][0]), l.labels[i]
                if variable in required_labels:
                    if required_labels[variable] != label:
                        raise Unsupported(
                            "native vertex-label filter allows one label per variable"
                        )
                else:
                    required_labels[variable] = label
                    predicates.append(["label", variable, label])
            elif k != "CONCAT":
                raise Unsupported(
                    "explicit equality filter requires a backend predicate"
                )
        if not atoms:
            raise Unsupported("native WCOJ requires a binary indexed relation")
        rank = {v: i for i, v in enumerate(columns)}
        indexes = {}
        for name, a, b, expr, mode, pieces in atoms:
            key = keys.get(name, name)
            if a not in rank or b not in rank:
                raise Unsupported("native WCOJ must bind both atom endpoints")
            rows.append(["atom", name, key, var(a), var(b), expr, mode, *pieces])
            indexes.setdefault(key, set()).add("out" if rank[a] <= rank[b] else "in")
        materializations = [
            ["materialize", k, "both" if len(d) == 2 else next(iter(d))]
            for k, d in indexes.items()
        ]
        rows += predicates + sorted(materializations)
    else:
        raise Unsupported(f"native dispatch for explicit {root['operator']} root")
    if output == "count" and set(columns) != set(l.output):
        raise Unsupported(
            "native count includes existential witnesses; use collect plus DISTINCT projection"
        )
    rows = [["planir", "1"], ["type", kind], ["output", output], *rows]
    return {
        "format": "curpq-native-request-v1",
        "kind": kind,
        "output_mode": output,
        "columns": columns,
        "planir": "".join("\t".join(row) + "\n" for row in rows),
    }


def make_task(layout, plan, output="collect", *, pilot=False):
    program = validate_plan(layout, plan)
    encoded = plan.to_dict()
    plan_id = fingerprint(
        [layout.version, layout.source, layout.slots, encoded, output]
    )
    task = dict(
        format="three-matrix-task-v1",
        capability=CAPABILITY,
        plan_id=plan_id,
        layout=layout.to_dict(),
        plan=encoded,
        program=program,
        output=output,
    )
    if pilot:
        task["execution_interfaces"] = pilot_interfaces(layout, program)
    required = required_join_materializations(program["operators"])
    native_program = {
        **program,
        "operators": [
            {**op, "materialize": True} if op["id"] in required else op
            for op in program["operators"]
        ],
    }
    try:
        native = _native(layout, native_program, output)
    except Unsupported as exc:
        task.update(native=None, unsupported=str(exc))
    else:
        task["native"] = {**native, "plan_id": plan_id}
    return task


def reload_task(task):
    from .representation import Layout, HardPlan

    layout = Layout.from_dict(task["layout"])
    plan = HardPlan.from_dict(task["plan"])
    canonical = make_task(
        layout, plan, task["output"], pilot="execution_interfaces" in task
    )
    # Layout.from_dict already checked the saved X against the locally rebuilt
    # feature matrix. Preserve the accepted bytes when verifying task identity.
    canonical["layout"]["X"] = task["layout"]["X"]
    if "execution_interfaces" in task:
        actual = task["execution_interfaces"]
        expected = canonical["execution_interfaces"]
        if isinstance(actual, dict):
            # v1 permits omission of derived WCOJ declarations and empty reads.
            if "materializations" not in actual:
                expected.pop("materializations")
            if "cache_reads" not in actual and not expected["cache_reads"]:
                expected.pop("cache_reads")
            # Archived tasks preserve their original scheduling at replay.
            # Fresh export derives the external scheduling from the same DAG.
            if "fix_reads" not in actual:
                expected.pop("fix_reads", None)
    if fingerprint(canonical) != fingerprint(task):
        raise ValueError(
            "task payload disagrees with its matrix-derived program or native request"
        )
    return layout, plan
