"""Small-graph correctness oracles. Timings from these functions are never GPU labels.

The logical oracle evaluates each entire atom using Thompson transitions in a
vertex/state product graph. The physical checker interprets the independently
decoded regions using endpoint relations, projection, joins and fixed points.
"""
from collections import defaultdict

from .representation import PREDICATES, validate_plan


def _compose(left, right):
    index = defaultdict(set)
    for middle, end in right:
        index[middle].add(end)
    return {(start, end) for start, middle in left for end in index[middle]}


def _closure(body, vertices, zero):
    reached = {(v, v) for v in vertices} if zero else set(body)
    frontier = set(reached)
    while frontier:
        frontier = _compose(frontier, body) - reached
        reached.update(frontier)
    return reached


def _relational_path(l, i, g, cache=None):
    if cache and i in cache:
        return cache[i]
    k, c = l.kinds[i], l.children[i]
    if k == "LABEL":
        edges = g.edges.get(l.labels[i], ())
        return {(v, u) if l.inverse[i] else (u, v) for u, v in edges}
    args = [_relational_path(l, j, g, cache) for j in c]
    if k == "CONCAT":
        return _compose(*args)
    if k == "ALT":
        return args[0] | args[1]
    if k == "OPT":
        return args[0] | {(v, v) for v in g.vertices}
    return _closure(args[0], g.vertices, k == "STAR")


def _automaton_pairs(l, root, graph):
    transitions = defaultdict(list)
    by_label = defaultdict(lambda: defaultdict(set))
    for label, pairs in graph.edges.items():
        for a, b in pairs:
            by_label[label, False][a].add(b)
            by_label[label, True][b].add(a)

    def compile_node(i):
        kind = l.kinds[i]
        start, end = 2 * i, 2 * i + 1
        if kind == "LABEL":
            transitions[start].append(((l.labels[i], l.inverse[i]), end))
            return start, end
        child = [compile_node(j) for j in l.children[i]]
        arcs = []
        if kind == "CONCAT":
            arcs.extend(
                ((start, child[0][0]), (child[0][1], child[1][0]), (child[1][1], end))
            )
        else:
            for a, b in child:
                arcs.extend(((start, a), (b, end)))
            if kind in ("STAR", "OPT"):
                arcs.append((start, end))
            if kind in ("STAR", "PLUS"):
                arcs.append((child[0][1], child[0][0]))
        for a, b in arcs:
            transitions[a].append((None, b))
        return start, end

    start, accept = compile_node(root)
    answers = set()
    for source in graph.vertices:
        pending, seen = [(source, start)], set()
        while pending:
            vertex, state = pending.pop()
            if (vertex, state) in seen:
                continue
            seen.add((vertex, state))
            if state == accept:
                answers.add((source, vertex))
            for symbol, dest in transitions[state]:
                targets = (
                    (vertex,) if symbol is None else by_label[symbol].get(vertex, ())
                )
                pending.extend((target, dest) for target in targets)
    return answers


def _assign(l, columns, values):
    out = {}
    for col, value in zip(columns, values):
        if col in out and out[col] != value:
            return None
        term = l.ports[col]
        if term["kind"] in ("integer", "string") and term["value"] != value:
            return None
        out[col] = value
    return out


def _relation(l, cols, rows):
    return [d for r in rows if (d := _assign(l, cols, r)) is not None]


def _join(tables):
    rows = [{}]
    for table in tables:
        if not table or not rows:
            return []
        keys = tuple(sorted(set(rows[0]) & set(table[0])))
        index = defaultdict(list)
        for right in table:
            index[tuple(right[k] for k in keys)].append(right)
        rows = [
            left | right
            for left in rows
            for right in index[tuple(left[k] for k in keys)]
        ]
    return rows


def _predicate(l, i, row):
    def value(v):
        return row[v] if v in row else l.ports[v]["value"]

    a, b = l.predicates[i]
    return (value(a) == value(b)) == (l.kinds[i] == "EQ")


def logical_result(layout, graph):
    """Distinct bindings in the query head's order (including the Boolean empty head)."""
    tables, checks = [], []
    for i in layout.roots:
        kind = layout.kinds[i]
        if kind in ("EQ", "NEQ"):
            checks.append(i)
        elif kind == "NODE_LABEL":
            tables.append(
                _relation(
                    layout,
                    layout.predicates[i],
                    ((v,) for v in graph.labels.get(layout.labels[i], ())),
                )
            )
        else:
            pairs = _automaton_pairs(layout, i, graph)
            tables.append(_relation(layout, layout.endpoints[i], pairs))
    return {
        tuple(r[v] for v in layout.output)
        for r in _join(tables)
        if all(_predicate(layout, i, r) for i in checks)
    }


def physical_result(layout, plan, graph):
    program = validate_plan(layout, plan)
    tables = {}
    ops = {r["id"]: r for r in program["operators"]}
    for record in program["operators"]:
        kind = record["operator"]
        parts, deps = record["components"], record["inputs"]
        inputs = [tables[j] for j in deps]
        if record["access"] == "cached_walk":
            cached = {}
            for dep, root in zip(deps, record["cached_roots"]):
                a, b = layout.endpoints[root]
                cached[root] = {(r[a], r[b]) for r in tables[dep]}
            expr = parts[0]
            rows = _relation(
                layout,
                layout.endpoints[expr],
                _relational_path(layout, expr, graph, cached),
            )
        elif kind in ("WALK", "JOIN"):
            checks = []
            for i in parts:
                if layout.kinds[i] in ("EQ", "NEQ"):
                    checks.append(i)
                elif layout.kinds[i] == "NODE_LABEL":
                    inputs.append(
                        _relation(
                            layout,
                            layout.predicates[i],
                            ((v,) for v in graph.labels.get(layout.labels[i], ())),
                        )
                    )
                elif kind == "WALK" or layout.kinds[i] == "LABEL":
                    inputs.append(
                        _relation(
                            layout,
                            layout.endpoints[i],
                            _relational_path(layout, i, graph),
                        )
                    )
            rows = [
                r
                for r in _join(inputs)
                if all(_predicate(layout, i, r) for i in checks)
            ]
        elif kind == "FIX":
            child = layout.children[parts[0]][0]
            s, t = layout.endpoints[child]
            body = {(r[s], r[t]) for r in inputs[0]}
            pairs = _closure(body, graph.vertices, layout.kinds[parts[0]] == "STAR")
            rows = _relation(layout, layout.endpoints[parts[0]], pairs)
        elif kind == "UNION":
            rows = [r for table in inputs for r in table]
            if record["access"] == "union_identity":
                rows += _relation(
                    layout, layout.endpoints[parts[0]], ((v, v) for v in graph.vertices)
                )
        elif record["access"] == "reuse":
            s, t = layout.endpoints[ops[deps[0]]["covered"][0]]
            rows = _relation(
                layout, layout.endpoints[parts[0]], ((r[s], r[t]) for r in inputs[0])
            )
        else:
            rows = inputs[0]
        columns = record["schema"]
        unique = {tuple(r[v] for v in columns) for r in rows}
        tables[record["id"]] = [dict(zip(columns, key)) for key in unique]
    return {tuple(r[v] for v in layout.output) for r in tables[program["root"]]}
