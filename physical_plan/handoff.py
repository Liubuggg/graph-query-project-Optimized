"""Export the selected discrete plan, retaining its original slot and column IDs."""
import hashlib
import json
from collections import defaultdict

from query_representation import compile_query
from .decoder import decode_plan
from .matrix import require
from .optimizer.planning import QueryTree, fused_sequence, walk_root
from .semantics import endpoints


def _canonical(value):
    # JSON round-trip normalizes integer keys (e.g. logical definition aliases).
    return json.dumps(json.loads(json.dumps(value)), sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _syntax(tree):
    q = tree.q
    positions = {(i, j): k for i, j, k in q["child_positions"]}
    comparisons = {i: [a, b] for i, a, b in q["comparison_order"]}
    rows = []
    for i, kind in enumerate(tree.kind):
        children = sorted(tree.children[i], key=lambda j: positions.get((i, j), 0))
        row = {"id": i, "kind": kind, "children": children}
        if kind in ("label", "node_label"):
            row["label"] = tree.labels[q["node_features"][i][1]]
        if kind == "node_label":
            row["subject"] = q["port_matrix"][i].index(5)
        elif kind in ("=", "≠"):
            row["arguments"] = comparisons[i]
        elif kind not in ("AND", "OUT"):
            row["endpoints"] = list(endpoints(q, i))
        rows.append(row)
    return rows


def _segment_contract(tree, root, cfg):
    segments, start, reuse = (cfg.get(k) for k in ("segments", "start_segment", "reuse"))
    require(isinstance(segments, list) and segments and
            all(type(i) is int and 0 <= i < len(tree.kind) for i in segments),
            "invalid segment roots")
    require(type(start) is int and 0 <= start < len(segments) and
            isinstance(reuse, list) and len(reuse) == len(segments) and
            all(type(bit) is bool for bit in reuse), "invalid start_segment or reuse")
    # A cut partitions only concatenation nodes and preserves their operand order.
    pending, frontier, cut = [root], [], set(segments)
    while pending:
        i = pending.pop()
        if i in cut:
            frontier.append(i)
        else:
            require(i is not None and tree.kind[i] == "/", "segments do not partition WALK")
            pending.extend(reversed(tree.children[i]))
    require(frontier == segments and len(cut) == len(segments), "invalid segment order")
    require(cfg["direction"] == ("mixed" if start else "forward"), "inconsistent segment direction")
    return [{"root": i, "direction": "reverse" if pos < start else "forward",
             "reuse": reuse[pos]} for pos, i in enumerate(segments)]


def _contracts(plan, tree):
    incoming = defaultdict(list)
    for edge in plan["channels"]:
        incoming[edge["to"]].append(edge)
    available = {}
    operators = {op["id"]: op for op in plan["operators"]}
    for slot in plan["dependency_order"]:
        op = operators[slot]
        cfg, kind = op["attributes"], op["operator"]
        inputs = incoming[slot]
        schemas = [{b for _, b in e["mapping"]} for e in inputs]
        cols = set().union(*schemas)
        contract = {"input_columns": sorted(cols)}
        if kind == "WALK":
            roots = fused_sequence(tree, op)
            root = None if roots else walk_root(tree, op)
            roots = roots or ([] if root is None else [root])
            contract["roots"] = roots
            for i in roots:
                cols.update(j for j, role in enumerate(tree.q["port_matrix"][i]) if role)
            for edge, schema in zip(inputs, schemas):
                # A producer cannot project away a binding reused by this atom:
                # doing so would turn pair verification into independent expansion.
                upstream = {v for i in available[edge["from"]]
                            for v, role in enumerate(tree.q["port_matrix"][i])
                            if role in (1, 2, 5, 6) and
                            tree.q["port_columns"][v]["kind"] == "variable"}
                for i in roots:
                    shared = {v for v, role in enumerate(tree.q["port_matrix"][i]) if role} & upstream
                    require(shared <= schema, f"WALK {slot}: dropped shared input binding")
            # Node-label predicates can themselves supply their subject.
            for i in op["components"]:
                if tree.kind[i] == "node_label":
                    cols.add(tree.q["port_matrix"][i].index(5))
            require(set(cfg["output"]) <= cols, f"WALK {slot}: internal port escapes path")
            if any(k in cfg for k in ("segments", "reuse", "start_segment")):
                require(root is not None, "segmentation needs a single path")
                contract["segments"] = _segment_contract(tree, root, cfg)
            if cfg["access"] in ("extend", "verify_pair"):
                require(cfg["required"] and cfg["seed"] == "upstream" and
                        any(set(cfg["required"]) <= schema for schema in schemas),
                        f"WALK {slot}: missing correlated input")
        elif kind == "MAT":
            contract["read_keys"] = cfg["keys"] or "auto"
            contract["coverage"] = "all" if cfg["mode"] == "full" else "per_key"
        elif kind == "JOIN":
            contract["shared_columns"] = sorted(v for v in cols if sum(v in s for s in schemas) > 1)
            for i in op["components"]:
                if tree.kind[i] == "/":
                    left, right = tree.children[i]
                    middle = endpoints(tree.q, left)[1]
                    require(any(left in available[e["from"]] and middle in s
                                for e, s in zip(inputs, schemas)) and
                            any(right in available[e["from"]] and middle in s
                                for e, s in zip(inputs, schemas)) and
                            middle in contract["shared_columns"], "missing concatenation join key")
        elif kind == "FIX":
            i = next(i for i in op["components"] if tree.kind[i] in ("*", "+"))
            body = next(e for e in inputs if e["kind"] == "correlated_body_call")
            contract.update(body_slot=body["from"], include_identity=tree.kind[i] == "*",
                            visited_columns=body["response"], termination="empty_delta")
            require(set(cfg["output"]) <= set(endpoints(tree.q, i)) |
                    set().union(*(s for e, s in zip(inputs, schemas) if e is not body)),
                    f"FIX {slot}: iteration-local column escapes closure")
        elif kind == "UNION":
            contract["merge"] = "set_union"
        op["contract"] = contract
        available[slot] = set(op["components"]).union(*(available[e["from"]] for e in inputs))


def export_plan(bundle, *, source=None, query_id=None, result_mode=None):
    """Decode a bundle, verify source/column identity and return the wire JSON object."""
    plan = decode_plan(bundle["query"], bundle["M"], bundle["Pi"], bundle["catalog"])
    query = plan["query_input"]
    if source is None:
        source = bundle.get("source")
    if query_id is None:
        query_id = bundle.get("query_id")
    if result_mode is None:
        result_mode = bundle.get("result_mode", "rows")
    if source is None and isinstance(bundle["query"], str):
        source = bundle["query"]
    if source is not None:
        expected = compile_query(source, numeric=True, label_ids=query["codebook"]["label_ids"])
        require(_canonical(expected) == _canonical(query), "source disagrees with selected X_Q")
    tree = QueryTree(query)
    syntax = _syntax(tree)
    _contracts(plan, tree)
    root = next(op for op in plan["operators"] if op["id"] == plan["root"])
    variables = [i for i, col in enumerate(query["port_columns"]) if col["kind"] == "variable"]
    require(result_mode in ("rows", "count_projected_distinct", "count_full_bindings"),
            "unknown result_mode")
    full = result_mode == "count_full_bindings"
    columns = variables if full else plan["projection"]
    require(set(columns) <= set(root["attributes"]["output"]), "result needs missing bindings")
    plan["result"] = dict(mode=result_mode, columns=columns,
                          stages=["slot_filters", "project", "distinct"] +
                                 ([] if result_mode == "rows" else ["count"]))
    plan["version"] = 1
    plan["source"] = source
    plan["syntax"] = syntax
    body = syntax[-1]["children"][0]
    plan["conditions"] = syntax[body]["children"] if syntax[body]["kind"] == "AND" else [body]
    require(query_id is None or isinstance(query_id, str) and query_id.strip(), "invalid query_id")
    plan["query_id"] = query_id or hashlib.sha256(_canonical(query).encode()).hexdigest()
    plan["plan_id"] = hashlib.sha256(_canonical(plan).encode()).hexdigest()
    return plan
