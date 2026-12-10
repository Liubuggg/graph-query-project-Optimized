"""Deterministic executor interfaces derived from the proof-checked, scoped DAG."""

from collections import Counter


def required_join_materializations(operators):
    by_id = {op["id"]: op for op in operators}
    required = {}
    for op in operators:
        if op["operator"] != "JOIN":
            continue
        for source in op["inputs"]:
            producer = by_id[source]
            pair = producer["endpoint_pair"]
            if (
                pair
                and len(producer["schema"]) == 2
                and set(pair) == set(producer["schema"])
            ):
                required.setdefault(source, []).append(op["id"])
    return required


def interfaces(layout, operators, root):
    by_id = {o["id"]: o for o in operators}
    required = required_join_materializations(operators)
    edges = []
    loops = []
    for op in operators:
        kind = op["operator"]
        if kind == "FIX":
            body = by_id[op["inputs"][0]]
            target = op["components"][0]
            formal = list(layout.endpoints[layout.children[target][0]])
            loops.append(
                dict(
                    owner=op["id"],
                    mode=op["access"],
                    parameters=["original_source", "frontier_vertex"],
                    body_slot=body["id"],
                    formal=formal,
                    outer=list(layout.endpoints[target]),
                    include_identity=layout.kinds[target] == "STAR",
                    visited_key=["original_source", "reached_vertex"],
                    termination="empty_delta",
                    feedback="next_input_is_new_output_minus_seen",
                )
            )
        for position, source in enumerate(op["inputs"]):
            producer = by_id[source]
            role = "relation"
            keys = []
            remap = []
            if kind == "FIX":
                role = (
                    "frontier_call"
                    if op["access"] == "frontier_body"
                    else "complete_body_relation"
                )
                keys = [formal[0]] if role == "frontier_call" else []
                remap = list(zip(formal, layout.endpoints[target]))
            elif kind == "UNION":
                role = "branch"
                branch = producer["covered"][0]
                remap = list(
                    zip(layout.endpoints[branch], layout.endpoints[op["components"][0]])
                )
            elif op["access"] == "reuse":
                role = "read_complete_cache"
                remap = list(
                    zip(layout.endpoints[producer["covered"][0]], op["endpoint_pair"])
                )
            elif op["access"] == "cached_walk":
                role = "cached_transition"
                keys = list(layout.endpoints[op["cached_roots"][position]])
            elif kind == "WALK":
                role = op["access"]
                keys = [op["entry"]]
                if role == "verify_pair":
                    keys = list(op["endpoint_pair"])
                keys = list(
                    dict.fromkeys(
                        keys
                        + [
                            v
                            for v in op.get("retained_ports", ())
                            if v in producer["schema"]
                        ]
                    )
                )
            indexed = producer["materialize"] or source in required
            edges.append(
                dict(
                    source=source,
                    target=op["id"],
                    role=role,
                    columns=list(producer["schema"]),
                    keys=keys,
                    remap=remap,
                    delivery="indexed" if indexed else "direct",
                    keep_correlation=True,
                )
            )
    return dict(
        version=1,
        root=root,
        edges=edges,
        closures=loops,
        output_columns=layout.output,
        distinct=True,
    )


def pilot_interfaces(layout, program):
    """Serialize only facts derived from the validated program, in P0 v1 format."""
    ops = program["operators"]
    by_id = {op["id"]: op for op in ops}
    materializations = []
    for source, consumers in required_join_materializations(ops).items():
        start, end = by_id[source]["endpoint_pair"]
        materializations.append(
            dict(
                producer=source,
                consumers=[
                    dict(consumer=c, ports=[[start, start], [end, end]])
                    for c in consumers
                ],
                origin="required_wcoj",
                coverage={"kind": "full"},
            )
        )

    def contains(node, occurrence):
        return node == occurrence or any(
            contains(child, occurrence) for child in layout.children[node]
        )

    reads = []
    for op in ops:
        if op["access"] != "cached_walk":
            continue
        for dep, occurrence in zip(op["inputs"], op["cached_roots"], strict=True):
            producer = by_id[dep]
            # A MAT rename proves the consumer occurrence in its own coordinates.
            # P0 reads the owning relation by its original producer ID.
            while producer["operator"] == "MAT" and producer["access"] == "reuse":
                producer = by_id[producer["inputs"][0]]
            (sign,) = (sign for node, sign in op["route"] if contains(node, occurrence))
            reads.append(
                dict(
                    producer=producer["id"],
                    consumer=op["id"],
                    occurrence=occurrence,
                    port_mapping=[
                        list(ports)
                        for ports in zip(
                            producer["endpoint_pair"],
                            layout.endpoints[occurrence],
                            strict=True,
                        )
                    ],
                    direction="in" if sign == -1 else "out",
                    coverage={"kind": "full"},
                )
            )
    result = dict(version=1, materializations=materializations, cache_reads=reads)
    consumers = Counter(dep for op in ops for dep in op["inputs"])
    fix_reads = []
    for closure in program["interfaces"]["closures"]:
        body = by_id[closure["body_slot"]]
        # A shared WALK must be produced before any reader. A private WALK can
        # still use FIX's internal precompute. MAT/UNION already produce a relation.
        external = body["operator"] in ("MAT", "UNION") or (
            body["operator"] == "WALK"
            and not body["inputs"]
            and consumers[body["id"]] > 1
        )
        if (
            not external
            or closure["mode"] != "precomputed_body"
            or not body["full_relation"]
            or len(body["schema"]) != 2
        ):
            continue
        fix_reads.append(
            dict(
                consumer=closure["owner"],
                producer=body["id"],
                body_occurrence=body["covered"][0],
                port_mapping=[
                    list(ports)
                    for ports in zip(
                        body["endpoint_pair"], closure["formal"], strict=True
                    )
                ],
                direction="out",
                coverage={"kind": "full"},
            )
        )
    if fix_reads:
        result["fix_reads"] = fix_reads
    return result
