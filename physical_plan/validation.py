"""Local operator and binding contracts for the decoded provider graph."""
from collections import defaultdict

from query_representation.encoding import NODE
from .matrix import require
from .semantics import check_iteration, check_union, check_walk, endpoints


def validate_interfaces(query, slots, edges, capabilities, order):
    n = len(query["port_columns"])
    features = query["node_features"]
    incoming = defaultdict(list)
    targets = set()
    needed = set()
    public = {i for i, col in enumerate(query["port_columns"]) if col["kind"] == "variable"}

    def columns(value, name):
        require(isinstance(value, list) and all(type(i) is int and 0 <= i < n for i in value),
                f"{name}: invalid port columns")
        require(len(value) == len(set(value)), f"{name}: repeated schema column")
        return set(value)

    for s in slots.values():
        cfg = s["attributes"]
        columns(cfg.get("output"), "operator.output")
        needed.add(s["operator"])

    for e in edges:
        a, b = e["from"], e["to"]
        for field in ("source_port", "target_port", "kind", "completion"):
            require(isinstance(e.get(field), str) and e[field], f"channel {a}->{b}: missing {field}")
        require(e["source_port"] == "result", "unknown source port")
        require(e["kind"] in ("relation", "correlated_body_call", "candidate", "verifier",
                              "index", "batch", "seed"), "unknown channel kind")
        require(e["completion"] in ("complete", "batch", "per_key", "per_request",
                                    "both_union_branches_done_for_request"), "unknown completion protocol")
        if e["kind"] == "correlated_body_call":
            require(slots[b]["operator"] == "FIX" and e["completion"] != "batch",
                    "body service requires request completion at FIX")
        key = (b, e["target_port"])
        require(key not in targets, f"duplicate input port {key}")
        targets.add(key)
        pairs = e.get("mapping")
        require(isinstance(pairs, list) and all(isinstance(p, list) and len(p) == 2 for p in pairs),
                "column mapping requires [source, target] pairs")
        source = slots[a]["attributes"]["output"]
        mapped = columns([p[1] for p in pairs], "channel target")
        require(all(type(i) is int and i in source for i, _ in pairs), "unavailable source column")
        for i, j in pairs:
            if query["port_columns"][i]["kind"] != "private" and query["port_columns"][j]["kind"] != "private":
                require(i == j, "channel renames a public query binding")
        incoming[b].append((e, mapped))

    type_name = {v: k for k, v in NODE.items()}
    ancestry = {}
    for j in order:
        s = slots[j]
        op, cfg = s["operator"], s["attributes"]
        inputs = incoming[j]
        ancestry[j] = set(s["components"]).union(*(ancestry[e["from"]] for e, _ in inputs))
        if op in ("WALK", "FIX"):
            require(cfg.get("seed") in ("all", "upstream", "constant", "node_label", "frontier"),
                    "unknown seed protocol")
        available = set().union(*(cols for _, cols in inputs))
        output = set(cfg["output"])
        kinds = [type_name[features[i][0]] for i in s["components"]]
        allowed = {"FIX": {"*","+"}, "MAT": {"reference"}, "JOIN": {"AND","/"},
                   "UNION": {"|","?"}, "WALK": set(NODE)}
        attached = {"OUT", "=", "≠", "node_label"}
        require(set(kinds) <= allowed[op] | attached, f"slot {j}: incompatible component for {op}")

        if op == "WALK":
            check_walk(query, s["components"])
            for field in ("direction", "seed", "access"):
                require(isinstance(cfg.get(field), str) and cfg[field], f"WALK {j}: missing {field}")
            needed.update("WALK." + cfg[f] for f in ("access", "direction"))
            require(cfg["direction"] in ("forward", "reverse", "mixed", "bidirectional"),
                    "unknown WALK direction")
            require(cfg["access"] in ("enumerate", "verify_pair", "prefix", "extend"),
                    "unknown WALK access")
            bindings = columns(cfg.get("required"), "WALK.required")
            require(bindings <= available, f"WALK {j}: required binding missing")
            if cfg["seed"] == "upstream":
                require(inputs and bindings, "upstream WALK requires input keys")
            if cfg["access"] == "verify_pair":
                require(any(bindings <= cols for _, cols in inputs) and bindings,
                        "pair verification needs correlated candidate bindings")
                path_parts = [i for i in s["components"] if type_name[features[i][0]] not in attached]
                roots = [i for i in path_parts if not any(query["structure_matrix"][p][i]
                                                          for p in path_parts)]
                for i in roots:
                    endpoint_cols = {v for v, role in enumerate(query["port_matrix"][i])
                                 if role in (1, 2, 6) and query["port_columns"][v]["kind"] != "integer"
                                 and query["port_columns"][v]["kind"] != "string"}
                    require(endpoint_cols <= bindings, "verify_pair needs both path endpoints")
            own = {v for i in s["components"] if type_name[features[i][0]] not in attached - {"node_label"}
                   for v, role in enumerate(query["port_matrix"][i]) if role}
            require(output <= own | available, f"WALK {j}: unbound output")
        elif op == "MAT":
            require(len(inputs) == 1 and output <= available, f"MAT {j}: invalid source schema")
            for i in s["components"]:
                if type_name[features[i][0]] == "reference":
                    definition = query["structure_matrix"][i].index(7)
                    edge = inputs[0][0]
                    require(definition in ancestry[edge["from"]] and all(
                            [a,b] in edge["mapping"] for a,b in zip(endpoints(query,definition),
                                                                    endpoints(query,i))),
                            "MAT reference must instantiate its definition endpoints")
            require(cfg.get("mode") in ("full", "keyed"), "MAT needs full or keyed mode")
            needed.add("MAT." + cfg["mode"])
            keys = columns(cfg.get("keys"), "MAT.keys")
            require(keys <= output and (cfg["mode"] != "keyed" or keys), "invalid materialization keys")
        elif op == "UNION":
            check_union(query, s["components"], inputs, ancestry)
            require(len(inputs) >= 2 and all(cols == output for _, cols in inputs),
                    f"UNION {j}: branch schema mismatch")
        elif op == "FIX":
            bodies = [(e, cols) for e, cols in inputs if e["kind"] == "correlated_body_call"]
            require(len(bodies) == 1 and sum(k in ("*", "+") for k in kinds) == 1, "FIX needs one body and closure")
            e, body_cols = bodies[0]
            for field in ("request", "response", "carry"):
                columns(e.get(field), "FIX." + field)
            key = e.get("body_key")
            require(type(key) is int and key in e["request"] and key in body_cols,
                    "FIX body key missing from request or body")
            require(set(e["carry"]) <= set(e["request"]) & set(e["response"])
                    and set(e["response"]) - set(e["carry"]) <= body_cols, "invalid FIX response")
            require(isinstance(cfg.get("seed"), str) and cfg["seed"], "FIX seed missing")
            closure = next(i for i in s["components"] if type_name[features[i][0]] in ("*","+"))
            direction = cfg.get("direction", "forward")
            require(direction in ("forward", "reverse"), "unknown FIX direction")
            check_iteration(query, closure, e, ancestry, direction)
            closure_ports = {v for v, role in enumerate(query["port_matrix"][closure]) if role}
            require(output <= closure_ports | available | set(e["carry"]), "unbound FIX output")
        elif op == "JOIN":
            impl = cfg.get("implementation")
            require(impl in ("binary", "wcoj", "candidate_verify"), "unknown join implementation")
            require(len(inputs) >= 2 and (impl != "binary" or len(inputs) == 2), "invalid join arity")
            # Each input must carry every public join key it shares with another
            # input. Dropping y on just one side of H(x,y) AND d(x,y) is unsound.
            if impl == "candidate_verify":
                require(any(e["kind"] == "candidate" for e, _ in inputs) and
                        any(e["kind"] == "verifier" and slots[e["from"]]["attributes"].get("access")
                            == "verify_pair" for e, _ in inputs), "missing candidate or verifier")
            schemas = [{v for i in ancestry[e["from"]] for v, role in enumerate(query["port_matrix"][i])
                        if role in (1, 2, 5, 6)} for e, _ in inputs]
            for idx, (e, _) in enumerate(inputs):
                others = set().union(*(schema for k, schema in enumerate(schemas) if k != idx))
                keys = schemas[idx] & others & public
                require(keys <= {i for i, v in e["mapping"] if i == v},
                        "JOIN input drops a shared query variable")
            require(output <= available, "unbound JOIN output")
            if impl == "wcoj":
                require(columns(cfg.get("variable_order"), "JOIN.variable_order") == available,
                        "WCOJ needs an order over all input variables")
            needed.add("JOIN." + impl)

        predicates = []
        for i in s["components"]:
            if type_name[features[i][0]] in attached:
                required = {v for v, role in enumerate(query["port_matrix"][i]) if role and
                            query["port_columns"][v]["kind"] not in ("integer", "string")}
                require(required <= output, f"slot {j}: attached action needs unavailable columns")
                if type_name[features[i][0]] != "OUT":
                    predicates.append(i)
        s["filters"] = predicates  # Apply to the operator result before final projection.

    if capabilities is not None:
        require(isinstance(capabilities, (list, set, tuple)) and all(isinstance(c, str) for c in capabilities),
                "capabilities must be a list of feature names")
        require(needed <= set(capabilities), f"unsupported capabilities: {sorted(needed-set(capabilities))}")
