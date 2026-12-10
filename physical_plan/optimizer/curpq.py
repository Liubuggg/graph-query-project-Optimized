"""Lower generated native candidates to the repository's cuRPQ PlanIR v1."""
from physical_plan.semantics import endpoints
from .planning import QueryTree, decode, walk_root


def lower(bundle):
    return lower_decoded(decode(bundle))


def lower_decoded(plan):
    q = plan["query_input"]
    tree = QueryTree(q)
    ops = {s["id"]: s for s in plan["operators"]}
    root = ops[plan["root"]]
    edges = plan["channels"]

    def sources(j):
        return [ops[e["from"]] for e in edges if e["to"] == j]

    if root["operator"] == "WALK" and len(ops) == 1:
        walkers = [root]
        rpq = True
    elif root["operator"] == "JOIN" and root["attributes"]["implementation"] == "wcoj":
        walkers = []
        for mat in sources(root["id"]):
            if (
                mat["operator"] != "MAT"
                or mat["attributes"]["mode"] != "full"
                or len(sources(mat["id"])) != 1
            ):
                raise ValueError("cuRPQ WCOJ needs full atom materializations")
            walkers.extend(sources(mat["id"]))
        rpq = False
    else:
        raise ValueError("unsupported native plan shape")
    if any(
        e["mapping"] != [[v, v] for v in ops[e["from"]]["attributes"]["output"]]
        or e["kind"] != "relation"
        or e["completion"] != "complete"
        for e in edges
    ):
        raise ValueError("unsupported native delivery protocol")

    expressions = {}
    for i, kind in enumerate(tree.kind):
        c = tree.children[i]
        if kind == "label":
            expressions[i] = "[" + tree.labels[q["node_features"][i][1]] + "]"
        elif kind in ("/", "|"):
            expressions[i] = (
                "(" + ("" if kind == "/" else "|").join(expressions[j] for j in c) + ")"
            )
        elif kind in ("+", "?", "*"):
            expressions[i] = "(" + expressions[c[0]] + ")" + kind
        elif kind == "reference":
            expressions[i] = expressions[c[0]]

    lines = [["planir", "1"], ["type", "rpq" if rpq else "crpq"], ["output", "collect"]]
    order = root["attributes"].get("variable_order", root["attributes"]["output"])

    def var(v):
        return f"v{v}"

    if not rpq:
        lines += [
            ["variables", ",".join(map(var, sorted(order)))],
            ["order", ",".join(map(var, order))],
        ]
    for walker in walkers:
        cfg = walker["attributes"]
        i = walk_root(tree, walker)
        if (
            walker["operator"] != "WALK"
            or cfg.get("access") != "enumerate"
            or cfg.get("seed") != "all"
        ):
            raise ValueError("unsupported native WALK protocol")
        if i not in expressions:
            if not rpq and i is not None and tree.kind[i] == "node_label":
                col = cfg["output"][0]
                lines.append(["label", var(col), tree.labels[q["node_features"][i][1]]])
                continue
            raise ValueError("cuRPQ needs at least one path atom")
        u, v = endpoints(q, i)
        atom = f"a{walker['id']}"
        mode = cfg["direction"]
        segments = cfg.get("segments")
        if rpq:
            order = [u, v]
            lines += [["regex", expressions[i]], ["plan", "segments" if segments else mode]]
        else:
            lines.append(
                [
                    "atom",
                    atom,
                    atom,
                    var(u),
                    var(v),
                    expressions[i],
                    "forward" if segments else mode,
                ]
            )
            lines.append(["materialize", atom, "out" if order.index(u) <= order.index(v) else "in"])
        if segments:
            start = cfg["start_segment"]
            lines.append((["start-segment"] if rpq else ["wave-start", atom]) + [str(start)])
            for j, (sub, reuse) in enumerate(zip(segments, cfg["reuse"])):
                lines.append(
                    (["segment"] if rpq else ["wave-segment", atom])
                    + [
                        f"s{j}",
                        expressions[sub],
                        "in" if j < start else "out",
                        "reuse" if reuse else "inline",
                    ]
                )
    if not rpq and not any(row[0] == "atom" for row in lines):
        raise ValueError("native CRPQ requires a binary path atom")
    if not rpq:
        for row, a, b in q["comparison_order"]:
            if q["node_features"][row][0] == 5 and a in order and b in order and a != b:
                lines.append(["distinct", var(a), var(b)])
    return "\n".join("\t".join(row) for row in lines) + "\n", order


def project(q, order, raw):
    """cuRPQ emits all bindings; apply constant, repeated-port and final set semantics."""
    table = dict(zip(order, raw))
    if len(raw) != len(order) or any(table[k] != v for k, v in zip(order, raw)):
        return None

    def value(k):
        term = q["port_columns"][k]
        return term["value"] if term["kind"] in ("integer", "string") else table[k]

    for k, val in table.items():
        if val != value(k):
            return None
    for i, a, b in q["comparison_order"]:
        if (value(a) == value(b)) != (q["node_features"][i][0] == 10):
            return None
    return tuple(value(k) for k in q["output_order"])
