"""Finite-graph reference execution for the rule-generated operator plans."""
from collections import Counter, defaultdict

from physical_plan.semantics import endpoints
from .planning import QueryTree, decode, walk_root, fused_sequence


def compose(left, right):
    index = defaultdict(set)
    for v, w in right:
        index[v].add(w)
    return {(u, w) for u, v in left for w in index[v]}


def closure(body, vertices, zero):
    reached = {(v, v) for v in vertices} if zero else set(body)
    delta = reached
    while delta:
        delta = compose(delta, body) - reached
        reached |= delta
    return reached


class Graph:
    def __init__(self, edges, vertices=(), labels=None):
        self.vertices = set(vertices)
        self.labels = {k: set(v) for k, v in (labels or {}).items()}
        self.edges = defaultdict(set)
        for nodes in self.labels.values():
            self.vertices.update(nodes)
        for u, label, v in edges:
            self.vertices.update((u, v))
            self.edges[label].add((u, v))

    def stats(self):
        return {
            "vertices": len(self.vertices),
            "edges": sum(map(len, self.edges.values())),
            "edge_labels": len(self.edges),
            "vertex_labels": len(self.labels),
            "label_edges": {label: len(rows) for label, rows in self.edges.items()},
            "label_vertices": {label: len(nodes) for label, nodes in self.labels.items()},
        }


def evaluate_path(tree, i, graph, reverse):
    values = {}
    for j in tree.region(i):
        kind = tree.kind[j]
        children = [values[c] for c in tree.children[j]]
        if kind == "label":
            pairs = graph.edges.get(tree.labels[tree.q["node_features"][j][1]], set())
            result = {(v, u) for u, v in pairs} if reverse else pairs
        elif kind == "/":
            result = compose(*reversed(children)) if reverse else compose(*children)
        elif kind == "|":
            result = set.union(*children)
        elif kind == "?":
            result = children[0] | {(v, v) for v in graph.vertices}
        elif kind in ("*", "+"):
            result = closure(children[0], graph.vertices, kind == "*")
        elif kind == "reference":
            result = children[0]
        else:
            raise ValueError(f"unexpected path construct {kind}")
        values[j] = result
    return {(v, u) for u, v in values[i]} if reverse else values[i]


def join(tables):
    rows = [{}]
    for table in tables:
        if not table or not rows:
            return []
        keys = sorted(table[0].keys() & rows[0].keys())
        index = defaultdict(list)
        for right in table:
            index[tuple(right[k] for k in keys)].append(right)
        rows = [left | right for left in rows for right in index[tuple(left[k] for k in keys)]]
    return rows


def execute(bundle, graph):
    plan = decode(bundle)
    q = plan["query_input"]
    t = QueryTree(q)
    tables = {}
    operators = {s["id"]: s for s in plan["operators"]}
    incoming = defaultdict(list)
    for e in plan["channels"]:
        incoming[e["to"]].append(e)
    for j in plan["dependency_order"]:
        slot = operators[j]
        cfg = slot["attributes"]
        op = slot["operator"]
        inputs = [
            [{b: r[a] for a, b in e["mapping"]} for r in tables[e["from"]]] for e in incoming[j]
        ]
        if op == "WALK":
            if cfg["access"] not in ("enumerate", "extend", "verify_pair"):
                raise ValueError("unsupported reference WALK access")
            fused = fused_sequence(t, slot)
            i = None if fused else walk_root(t, slot)
            if fused:
                sequence = []
                for atom, direction in zip(fused, cfg["directions"]):
                    u, v = endpoints(q, atom)
                    sequence.append(
                        [
                            {u: x, v: y}
                            for x, y in evaluate_path(t, atom, graph, direction == "reverse")
                            if u != v or x == y
                        ]
                    )
                rows = join(sequence)
            elif i is None and all(
                t.kind[i] in ("=", "≠", "OUT", "AND") for i in slot["components"]
            ):
                rows = [{}]
            elif i is not None and t.kind[i] == "node_label":
                col = cfg["output"][0]
                label = t.labels[q["node_features"][i][1]]
                rows = [{col: v} for v in graph.labels.get(label, ())]
            else:
                u, v = endpoints(q, i)
                rows = [
                    {u: a, v: b}
                    for a, b in evaluate_path(t, i, graph, cfg["direction"] == "reverse")
                    if u != v or a == b
                ]
            if inputs:
                rows = join(inputs + [rows])
        elif op == "JOIN":
            rows = join(inputs)
        elif op == "UNION":
            rows = [r for table in inputs for r in table]
        elif op == "MAT":
            rows = inputs[0]
        elif op == "FIX":
            i = next(i for i in slot["components"] if t.kind[i] in ("*", "+"))
            u, v = endpoints(q, t.children[i][0])
            a, b = endpoints(q, i)
            pairs = closure({(r[u], r[v]) for r in inputs[0]}, graph.vertices, t.kind[i] == "*")
            rows = [{a: x, b: y} for x, y in pairs if a != b or x == y]
        for col in cfg["output"]:
            term = q["port_columns"][col]
            if term["kind"] in ("integer", "string"):
                rows = [r for r in rows if r[col] == term["value"]]
        for i in slot["filters"]:
            if t.kind[i] == "node_label":
                col = q["port_matrix"][i].index(5)
                label = t.labels[q["node_features"][i][1]]
                term = q["port_columns"][col]
                rows = [r for r in rows if r.get(col, term["value"]) in graph.labels.get(label, ())]
                continue
            _, a, b = next(pair for pair in q["comparison_order"] if pair[0] == i)

            def value(r, k):
                c = q["port_columns"][k]
                return c["value"] if c["kind"] in ("integer", "string") else r[k]

            rows = [r for r in rows if (value(r, a) == value(r, b)) == (t.kind[i] == "=")]
        cols = cfg["output"]
        tables[j] = [dict(zip(cols, row)) for row in {tuple(r[k] for k in cols) for r in rows}]
    return {tuple(r[k] for k in plan["projection"]) for r in tables[plan["root"]]}
