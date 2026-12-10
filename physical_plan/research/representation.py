"""Versioned three-matrix query and physical-plan codec.

All indices are zero-based, except WCOJ positions in U (one-based).
Matrix rows consume their columns. This module has no tensor-library dependency.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter
from math import ceil, isclose, log1p
import re

from query_representation.parser import Parser, TOKEN
from query_representation.definitions import Definitions
from query_representation.syntax import Path, Term


VERSION = "curpq-three-matrix-1"
TYPES = (
    "LABEL",
    "CONCAT",
    "ALT",
    "STAR",
    "NEQ",
    "AND",
    "OUT",
    "PLUS",
    "OPT",
    "EQ",
    "NODE_LABEL",
    "REF",
    "QUERY_VAR",
    "LOCAL_PORT",
    "CONST",
    "WALK",
    "FIX",
    "JOIN",
    "UNION",
    "MAT",
)
STATS = (
    "edge_count",
    "distinct_src",
    "distinct_dst",
    "out_degree_p95",
    "in_degree_p95",
    "self_loop_count",
)
KINDS = {
    "label": "LABEL",
    "/": "CONCAT",
    "|": "ALT",
    "*": "STAR",
    "+": "PLUS",
    "?": "OPT",
    "=": "EQ",
    "≠": "NEQ",
    "node_label": "NODE_LABEL",
}
PREDICATES = {"EQ", "NEQ", "NODE_LABEL"}


class _Parser(Parser):
    """Use the original grammar with an additional inverse postfix on any path."""

    def __init__(self, text):
        tokens = re.compile(r"⁻¹|\^-1|" + TOKEN.pattern)
        self.tokens = []
        end = 0
        for match in tokens.finditer(text):
            if end != match.start():
                raise ValueError(f"Unexpected character at offset {end}")
            if not match.group().isspace():
                self.tokens.append((match.group(), end))
            end = match.end()
        if end != len(text):
            raise ValueError(f"Unexpected character at offset {end}")
        self.tokens.extend([("", end)] * 2)
        self.i = 0

    def factor(self):
        if self.accept("("):
            value = self.path()
            self.expect(")")
        else:
            value = Path("label", name=self.name())
        while self.token in ("*", "+", "?", "⁻¹", "^-1"):
            op = self.take()
            value = Path("inverse" if op in ("⁻¹", "^-1") else op, (value,))
        return value


@dataclass
class Layout:
    source: str
    kinds: list
    labels: list
    inverse: list
    children: list
    endpoints: list
    scopes: list
    predicates: dict
    ports: list
    roots: list
    output: list
    slots: list
    u_rows: list
    X: list
    S: list
    Vs: list
    Vt: list
    label_stats: dict
    version: str = VERSION

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, obj):
        # Reconstruct the trusted fixed query. Even training corpora may contain
        # stale layouts from an earlier compiler version.
        import json

        result = build_layout(
            obj["source"], slots=obj["slots"], label_stats=obj["label_stats"]
        )
        rebuilt = json.loads(json.dumps(result.to_dict()))
        supplied = json.loads(json.dumps(obj))
        # Match the execution-side check. libm can differ by a few ULPs
        # between the GPU host and the training host; rebuild the floats locally.
        actual_features = supplied.pop("X")
        features = rebuilt.pop("X")
        same_features = len(actual_features) == len(features) and all(
            len(actual) == len(expected)
            and all(
                type(value) in (int, float)
                and isclose(value, target, rel_tol=1e-14, abs_tol=1e-15)
                for value, target in zip(actual, expected)
            )
            for actual, expected in zip(actual_features, features)
        )
        if supplied != rebuilt or not same_features:
            raise ValueError(
                "serialized layout differs from the versioned query encoding"
            )
        return result


@dataclass
class HardPlan:
    M: list
    U: list

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, obj):
        if set(obj) != {"M", "U"}:
            raise ValueError("hard plan requires exactly M and U")
        return cls(obj["M"], obj["U"])


def collect_label_stats(edges, labels=()):
    """Compute exact active-endpoint nearest-rank P95 on distinct (u,label,v)."""
    by_label = {label: set() for label in labels}
    for left, label, right in edges:
        by_label.setdefault(label, set()).add((left, right))

    def p95(counts):
        return sorted(counts.values())[ceil(0.95 * len(counts)) - 1] if counts else None

    result = {}
    for label, pairs in by_label.items():
        outgoing = Counter(u for u, _ in pairs)
        incoming = Counter(v for _, v in pairs)
        result[label] = dict(
            zip(
                STATS,
                (
                    len(pairs),
                    len(outgoing),
                    len(incoming),
                    p95(outgoing),
                    p95(incoming),
                    sum(u == v for u, v in pairs),
                ),
            )
        )
    return result


def _feature(kind, values):
    row = [0.0] * 44
    row[TYPES.index(kind)] = 1.0
    for i, value in values.items():
        row[20 + i] = float(value)
        row[32 + i] = 1.0
    return row


def build_layout(source: str, *, slots=None, label_stats=None):
    try:
        query = _Parser(source).query()
    except RecursionError as exc:
        raise ValueError("query exceeds parser nesting limit") from exc
    definitions = Definitions(query)
    stats = {} if label_stats is None else label_stats
    port_ids = {}

    def port(term):
        if term not in port_ids:
            port_ids[term] = len(port_ids)
        return port_ids[term]

    for cond in query.conditions:
        for term in cond.terms:
            port(term)

    def private(role):
        return port(Term("private", f"{role}@{len(port_ids)}"))

    kinds, labels, inverses, children, ends, scopes, predicates, roots, X = (
        [],
        [],
        [],
        [],
        [],
        [],
        {},
        [],
        [],
    )

    def visit(index, src, dst, depth, inverted=False):
        kind, label, subs = definitions.paths[index]
        if kind == "inverse":
            return visit(subs[0], src, dst, depth, not inverted)
        kind = KINDS[kind]
        if kind == "CONCAT":
            mid = private("middle")
            pairs = [(src, mid), (mid, dst)]
            if inverted:
                subs = subs[::-1]
        elif kind in ("STAR", "PLUS"):
            pairs = [(private("iteration_src"), private("iteration_dst"))]
        else:
            pairs = [(src, dst)] * len(subs)
        child = [
            visit(sub, a, b, depth + (kind in ("STAR", "PLUS")), inverted)
            for sub, (a, b) in zip(subs, pairs)
        ]
        i = len(kinds)
        child_rows = [X[j] for j in child]
        if kind == "LABEL":
            nullable, length, unbounded = False, 1, False
        elif kind == "CONCAT":
            nullable = all(x[20] for x in child_rows)
            length = sum(x[21] for x in child_rows)
            unbounded = any(x[22] for x in child_rows)
        elif kind == "ALT":
            nullable = any(x[20] for x in child_rows)
            length = min(x[21] for x in child_rows)
            unbounded = any(x[22] for x in child_rows)
        else:
            nullable = kind != "PLUS" or bool(child_rows[0][20])
            length = child_rows[0][21] if kind == "PLUS" else 0
            unbounded = kind in ("PLUS", "STAR") or bool(child_rows[0][22])
        values = {0: nullable, 1: length, 2: unbounded, 3: depth}
        if kind == "LABEL":
            values[4] = inverted
            for j, key in enumerate(STATS, 5):
                count = stats.get(label, {}).get(key)
                if count is not None:
                    if type(count) != int or count < 0:
                        raise ValueError(f"invalid raw statistic {label}.{key}")
                    values[j] = log1p(count)
        kinds.append(kind)
        labels.append(label)
        inverses.append(kind == "LABEL" and inverted)
        children.append(child)
        ends.append((src, dst))
        X.append(_feature(kind, values))
        scopes.append([])
        return i

    for index, condition in zip(definitions.roots, query.conditions):
        args = [port(t) for t in condition.terms]
        if index is not None:
            roots.append(visit(index, *args, 0))
        else:
            i = len(kinds)
            roots.append(i)
            kinds.append(KINDS[condition.kind])
            labels.append(condition.label)
            children.append([])
            inverses.append(False)
            ends.append(None)
            scopes.append([])
            predicates[i] = args
            X.append(_feature(kinds[i], {}))
    for i in reversed(range(len(kinds))):
        for child_pos, child in enumerate(children[i]):
            boundary = []
            if kinds[i] in ("STAR", "PLUS"):
                boundary = [(i, "body")]
            elif kinds[i] in ("ALT", "OPT"):
                boundary = [(i, ("left", "right")[child_pos])]
            scopes[child] = scopes[i] + boundary

    p, n = len(port_ids), len(kinds)
    ports = [asdict(term) for term in port_ids]
    output = [port_ids[term] for term in query.outputs]
    if slots is None:
        count = Counter(kinds)
        slots = (
            ["WALK"] * max(1, count["LABEL"])
            + ["JOIN"] * max(1, count["CONCAT"] + len(roots) - 1)
            + ["FIX"] * (count["STAR"] + count["PLUS"])
            + ["UNION"] * (count["ALT"] + count["OPT"])
            + ["MAT"] * _shared_slots(kinds, labels, inverses, children)
        )
    slots = list(slots)
    if any(op not in TYPES[15:] for op in slots):
        raise ValueError("unknown physical slot type")
    X += [_feature(op, {}) for op in slots]
    for j, term in enumerate(port_ids):
        kind = {"variable": "QUERY_VAR", "private": "LOCAL_PORT"}.get(
            term.kind, "CONST"
        )
        X.append(_feature(kind, {11: j in output}))
    S = [[0] * n for _ in range(n)]
    vs, vt = [[0] * p for _ in range(n)], [[0] * p for _ in range(n)]
    for i, pair in enumerate(ends):
        for child in children[i]:
            S[i][child] = 1
        if pair:
            vs[i][pair[0]] = vt[i][pair[1]] = 1
    u_rows = [
        (s, t)
        for s, kind in enumerate(slots)
        for t in (range(1, p + 1) if kind == "JOIN" else (0,))
    ]
    return Layout(
        source,
        kinds,
        labels,
        inverses,
        children,
        ends,
        scopes,
        predicates,
        ports,
        roots,
        output,
        slots,
        u_rows,
        X,
        S,
        vs,
        vt,
        stats,
    )


def _fingerprints(kinds, labels, inverses, children):
    """Exact subtree equivalence classes, independent of occurrence and port names."""
    classes = {}
    ids = []
    for kind, label, inv, kids in zip(kinds, labels, inverses, children):
        key = kind, label, inv, tuple(ids[c] for c in kids)
        ids.append(classes.setdefault(key, len(classes)))
    return ids


def _shared_slots(kinds, labels, inverse, children):
    ids = _fingerprints(kinds, labels, inverse, children)
    counts = Counter(k for k, kind in zip(ids, kinds) if kind not in PREDICATES)
    return sum(n - 1 for n in counts.values())


def blank_plan(layout):
    n = len(layout.kinds)
    k = len(layout.slots)
    M = [[0] * (n + k + 1) for _ in range(n + k)]
    for i, row in enumerate(layout.S):
        M[i][:n] = row
    return HardPlan(M, [[0] * len(layout.ports) for _ in layout.u_rows])


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _check_matrix(matrix, rows, cols, name):
    _require(len(matrix) == rows, f"{name}: wrong height")
    for row in matrix:
        _require(
            len(row) == cols
            and all(type(x) in (int, bool) and x in (0, 1) for x in row),
            f"{name}: expected binary rows of width {cols}",
        )


def _normalize_coverage(layout, terms):
    """Existential composition of complete conjuncts at a shared concat port.

    No analogous contraction is legal for a union or iteration without the
    corresponding WALK/UNION/FIX proof. Each child has just one syntax parent.
    """
    result = set(terms)
    for i, child in enumerate(layout.children):
        if layout.kinds[i] == "CONCAT" and set(child) <= result:
            result.difference_update(child)
            result.add(i)
    return result


def _boundary(layout, covered):
    """Bindings outside the proved subgoals plus formal outputs of enclosing calls."""
    needed = set(layout.output)
    touched = set(covered)
    for i, kids in enumerate(layout.children):
        if any(c in touched for c in kids):
            touched.add(i)
    stack = list(layout.roots)
    while stack:
        i = stack.pop()
        if i in covered:
            continue
        if i not in touched:
            needed.update(layout.endpoints[i] or layout.predicates.get(i, ()))
        else:
            stack.extend(layout.children[i])
    for i in covered:
        for ancestor, role in layout.scopes[i]:
            j = 1 if role == "right" else 0
            needed.update(layout.endpoints[layout.children[ancestor][j]])
    return needed


def _walk_route(layout, pieces, entry, needed, bound):
    """Orient a simple chain deterministically; retain a middle anchor explicitly."""
    endpoints = layout.endpoints
    if len(pieces) == 1:
        i = pieces[0]
        s, t = endpoints[i]

        # Interior starts are legal at boundaries on an unconditional concat spine.
        def concat_cuts(node):
            if layout.kinds[node] != "CONCAT":
                return []
            left, right = layout.children[node]
            return concat_cuts(left) + [endpoints[left][1]] + concat_cuts(right)

        _require(
            entry in (s, t) or entry in concat_cuts(i),
            "WALK entry outside its path spine",
        )
        return [(i, -1 if entry == t and entry != s else 1)], (s, t), set()
    incidence = {}
    for i in pieces:
        u, v = endpoints[i]
        _require(u != v, "ambiguous fused self-loop")
        for port_id in (u, v):
            incidence.setdefault(port_id, []).append(i)
    outer = [x for x, edges in incidence.items() if len(edges) == 1]
    closed = not outer and all(len(edges) == 2 for edges in incidence.values())
    _require(
        (closed or len(outer) == 2)
        and all(len(edges) <= 2 for edges in incidence.values()),
        "fused region must be a simple path or anchored cycle",
    )
    _require(entry in incidence, "fused entry not in path")
    hidden = set(incidence) - ({entry} if closed else set(outer))
    _require(
        all(layout.ports[v]["kind"] in ("private", "variable") for v in hidden),
        "fusion would erase an internal constant constraint",
    )
    start = entry if closed or entry in outer else min(outer)
    at = start
    visited = set()
    route = []
    while True:
        options = [i for i in incidence[at] if i not in visited]
        if not options:
            break
        i = options[0]
        u, v = endpoints[i]
        sign = 1 if u == at else -1
        route.append((i, sign))
        visited.add(i)
        at = v if sign == 1 else u
    _require(len(visited) == len(pieces), "disconnected fused region")
    return route, (start, at), hidden.intersection(needed | bound)


def validate_plan(layout: Layout, plan: HardPlan, *, choose_join_order=None):
    """Check a complete hard plan and recover its typed, scoped physical program.

    Coverage identifies original syntax occurrences. A relational conjunction may
    recombine fragments across atom boundaries, provided private join witnesses
    stay live. Only a scoped implementation of an ALT/OPT/FIX can discharge it.
    """
    n, k, p = len(layout.kinds), len(layout.slots), len(layout.ports)
    _check_matrix(plan.M, n + k, n + k + 1, "M")
    _check_matrix(plan.U, len(layout.u_rows), p, "U")
    for i in range(n):
        _require(
            plan.M[i] == layout.S[i] + [0] * (k + 1), "fixed syntax block was edited"
        )
    active = {j for j in range(k) if any(plan.M[n + j])}
    _require(active, "empty hard plan")
    u_by_slot = {}
    for row, (j, t) in zip(plan.U, layout.u_rows):
        if choose_join_order is not None and layout.slots[j] == "JOIN":
            continue
        cols = [v for v, bit in enumerate(row) if bit]
        if not cols:
            continue
        _require(
            j in active and len(cols) == 1,
            "U references idle slot or selects multiple ports",
        )
        u_by_slot.setdefault(j, []).append((t, cols[0]))
    deps = {j: [i for i, b in enumerate(plan.M[n + j][n:-1]) if b] for j in active}
    providers = {i for inputs in deps.values() for i in inputs}
    _require(providers <= active, "reference to an idle physical slot")
    roots = active - providers
    _require(len(roots) == 1, "program needs one output root")
    root = next(iter(roots))
    try:
        sequence = list(
            TopologicalSorter({j: deps[j] for j in sorted(active)}).static_order()
        )
    except CycleError as exc:
        raise ValueError("cyclic physical dependency") from exc

    fingerprints = _fingerprints(
        layout.kinds, layout.labels, layout.inverse, layout.children
    )
    operators = {}
    for j in sequence:
        op = layout.slots[j]
        raw = plan.M[n + j]
        parts = [i for i in range(n) if raw[i]]
        inputs = [operators[d] for d in deps[j]]
        steps = u_by_slot.get(j, [])
        order = [port for _, port in steps]
        if op == "WALK":
            _require(len(steps) == 1 and steps[0][0] == 0, "WALK needs one entry")
        elif op == "JOIN":
            _require(
                [t for t, _ in steps] == list(range(1, len(steps) + 1)),
                "WCOJ binding steps have gaps",
            )
        else:
            _require(not steps, f"{op} has no binding-order row")
        bound = set().union(*(set(i["schema"]) for i in inputs))
        covered = set().union(*(set(i["covered"]) for i in inputs))
        exposed = set(bound)
        route = []
        pair = None
        entry = order[0] if op == "WALK" else None
        access = op.lower()
        retained_ports = set()
        cached_roots = []
        if op == "WALK" and len(parts) == 1 and inputs and layout.endpoints[parts[0]]:
            root_expr = parts[0]
            descendants = set(_descendants(layout, root_expr))
            for inp in inputs:
                terms = inp["covered"]
                if (
                    len(terms) == 1
                    and terms[0] in descendants
                    and inp["materialize"]
                    and inp["full_relation"]
                    and layout.endpoints[terms[0]] is not None
                ):
                    cached_roots.append(terms[0])
        if cached_roots:
            _require(
                len(cached_roots) == len(inputs)
                and len(set(cached_roots)) == len(inputs),
                "every automaton substitution requires one complete cached relation",
            )
            for child in cached_roots:
                s, t = layout.endpoints[child]
                _require(
                    s != t
                    and all(
                        layout.ports[v]["kind"] in ("variable", "private")
                        for v in (s, t)
                    )
                    and not set(cached_roots).intersection(_descendants(layout, child)),
                    "cached transitions need unrestricted, non-overlapping endpoint relations",
                )
                provider = next(inp for inp in inputs if inp["covered"] == [child])
                _require(
                    {s, t} <= set(provider["schema"]),
                    "cache lacks its endpoint columns",
                )
            route, pair, _ = _walk_route(layout, parts, entry, set(), set())
            access = "cached_walk"
            covered, exposed = set(parts), set(pair)
        elif op in ("FIX", "UNION"):
            valid = ("STAR", "PLUS") if op == "FIX" else ("ALT", "OPT")
            _require(
                len(parts) == 1 and layout.kinds[parts[0]] in valid,
                f"{op} needs a matching syntax root",
            )
            target = parts[0]
            kids = layout.children[target]
            _require(
                len(inputs) == len(kids)
                and {tuple(i["covered"]) for i in inputs} == {(c,) for c in kids},
                f"{op}: every body/branch must be computed at its own scope",
            )
            for inp in inputs:
                expected = layout.endpoints[inp["covered"][0]]
                _require(
                    set(expected) <= set(inp["schema"]),
                    f"{op}: missing formal return port",
                )
            if op == "FIX":
                access = (
                    "precomputed_body" if inputs[0]["materialize"] else "frontier_body"
                )
                if access == "frontier_body":
                    _require(
                        sum(deps[j][0] in group for group in deps.values()) == 1,
                        "frontier invocation needs a private body invocation domain",
                    )
            elif layout.kinds[target] == "OPT":
                access = "union_identity"
            covered = {target}
            pair = layout.endpoints[target]
            exposed = set(pair)
        elif op == "MAT":
            _require(len(inputs) == 1 and raw[-1] == 1, "MAT requires a stored result")
            if parts:
                # An explicit alias names the target occurrence; its endpoints provide
                # both sides of the renaming even across scopes/branches.
                source = inputs[0]
                _require(
                    len(parts) == 1 and len(covered) == 1 and source["materialize"],
                    "reuse needs one complete stored path relation",
                )
                old, new = next(iter(covered)), parts[0]
                src, dst = layout.endpoints[old], layout.endpoints[new]
                _require(
                    src and dst and fingerprints[old] == fingerprints[new],
                    "reuse source and request have different path languages",
                )
                _require(
                    src[0] != src[1]
                    and set(src) <= set(source["schema"])
                    and all(
                        layout.ports[v]["kind"] in ("private", "variable") for v in src
                    ),
                    "restricted cached endpoint domain cannot serve the new request",
                )
                _require(
                    source["full_relation"],
                    "cache does not contain full endpoint domain",
                )
                access = "reuse"
                exposed = set(dst)
                pair = dst
                covered = {new}

        else:
            if op == "WALK":
                _require(
                    parts and all(layout.endpoints[i] is not None for i in parts),
                    "WALK requires path fragments",
                )
                _require(
                    len(inputs) <= 1, "WALK needs a single correlated binding stream"
                )
                _require(
                    not set(parts).intersection(covered), "duplicate WALK obligation"
                )
                covered.update(parts)
            else:
                explicit_concat = [i for i in parts if layout.kinds[i] == "CONCAT"]
                direct = [i for i in parts if i not in explicit_concat]
                _require(
                    all(layout.kinds[i] in ({"LABEL"} | PREDICATES) for i in direct),
                    "JOIN direct input needs a base relation, predicate or proved concat",
                )
                _require(
                    all(
                        item["materialize"]
                        or (
                            item["endpoint_pair"] is not None
                            and len(item["schema"]) == 2
                            and set(item["schema"]) == set(item["endpoint_pair"])
                        )
                        for item in inputs
                    ),
                    "WCOJ requires a binary indexed relation or explicit storage",
                )
                covered.update(direct)
                for i in direct:
                    if layout.kinds[i] == "LABEL":
                        exposed.update(layout.endpoints[i])
                    elif layout.kinds[i] == "NODE_LABEL":
                        exposed.update(layout.predicates[i])
                for i in direct:
                    if layout.kinds[i] in ("EQ", "NEQ"):
                        _require(
                            all(
                                v in exposed
                                or layout.ports[v]["kind"] in ("integer", "string")
                                for v in layout.predicates[i]
                            ),
                            "unbound comparison operand",
                        )
                if choose_join_order is not None:
                    order = choose_join_order(j, exposed)
                _require(
                    len(order) == len(set(order)) and set(order) == exposed,
                    f"WCOJ order must bind exactly the input columns {sorted(exposed)}",
                )
            # Combining branch-private outputs as conjunction would change an OR to AND.
            _require(
                len({tuple(layout.scopes[i]) for i in covered}) == 1,
                "ordinary physical region crosses a branch/iteration boundary",
            )
            _require(
                all(
                    not (c in covered) for i in covered for c in _descendants(layout, i)
                ),
                "overlapping parent and child implementations",
            )
            covered = _normalize_coverage(layout, covered)
            if op == "JOIN":
                proved = set(covered)
                for i in covered:
                    proved.update(_concat_descendants(layout, i))
                _require(set(explicit_concat) <= proved, "unproved JOIN concat")
            else:
                route, pair, retained_ports = _walk_route(
                    layout, parts, entry, _boundary(layout, covered), bound
                )
                matched = set(pair).intersection(bound)
                if inputs:
                    _require(
                        matched and entry in matched, "WALK input cannot bind its entry"
                    )
                access = (
                    "verify_pair"
                    if inputs and set(pair) <= bound
                    else "extend"
                    if inputs
                    else "enumerate"
                )
                if len(route) > 1 and pair[0] == pair[1]:
                    access = "closed_loop"
                exposed.update(pair)
                exposed.update(retained_ports)
        # Single complete path results carry both formal return ports. Composed
        # bindings keep exactly the separators required above this region.
        needed = _boundary(layout, covered)
        if len(covered) == 1:
            only = next(iter(covered))
            needed.update(layout.endpoints[only] or ())
        schema = sorted(exposed.intersection(needed))
        operators[j] = dict(
            id=j,
            operator=op,
            components=parts,
            inputs=deps[j],
            entry=entry,
            variable_order=order if op == "JOIN" else [],
            materialize=bool(raw[-1]),
            schema=schema,
            covered=sorted(covered),
            access=access,
            route=route,
            endpoint_pair=pair,
            cached_roots=cached_roots,
            full_relation=(
                len(covered) == 1
                and (
                    op == "WALK"
                    and (not inputs or access == "cached_walk")
                    or op in ("UNION", "FIX")
                    and all(i["full_relation"] for i in inputs)
                    or op == "MAT"
                    and inputs[0]["full_relation"]
                    or op == "JOIN"
                    and all(i["full_relation"] for i in inputs)
                )
            ),
        )
        if retained_ports:
            operators[j]["retained_ports"] = sorted(retained_ports)
    _require(
        set(operators[root]["covered"]) == set(layout.roots),
        "root does not implement every original conjunct",
    )
    _require(
        set(layout.output) <= set(operators[root]["schema"]),
        "missing projected columns",
    )
    from .interfaces import interfaces

    program = list(operators.values())
    return {
        "root": root,
        "operators": program,
        "projection": list(layout.output),
        "interfaces": interfaces(layout, program, root),
        "distinct": True,
    }


def _descendants(layout, root):
    todo = list(layout.children[root])
    while todo:
        i = todo.pop()
        yield i
        todo.extend(layout.children[i])


def _concat_descendants(layout, root):
    todo = [root]
    while todo:
        i = todo.pop()
        if layout.kinds[i] == "CONCAT":
            yield i
            todo.extend(layout.children[i])


def canonical_plan(
    layout, direction="forward", order=None, *, derive_join_storage=False
):
    """Feasible whole-atom entry point for both offline controls and online decoding."""
    _require(direction in ("forward", "reverse"), "invalid traversal direction")
    plan = blank_plan(layout)
    n = len(layout.kinds)
    walkers = iter(j for j, s in enumerate(layout.slots) if s == "WALK")
    joins = [j for j, s in enumerate(layout.slots) if s == "JOIN"]
    multi = len(layout.roots) > 1 or any(i in layout.predicates for i in layout.roots)
    _require(not multi or joins, "slot budget lacks a JOIN")
    join = joins[0] if multi else None
    rows = {address: i for i, address in enumerate(layout.u_rows)}
    bind = set()
    for i in layout.roots:
        pair = layout.endpoints[i]
        if multi and (layout.kinds[i] == "LABEL" or i in layout.predicates):
            plan.M[n + join][i] = 1
            if pair:
                bind.update(pair)
            elif layout.kinds[i] == "NODE_LABEL":
                bind.update(layout.predicates[i])
        else:
            w = next(walkers, None)
            _require(w is not None, "slot budget lacks a WALK")
            plan.M[n + w][i] = 1
            plan.U[rows[w, 0]][pair[direction == "reverse"]] = 1
            if multi:
                plan.M[n + w][-1] = int(not derive_join_storage or pair[0] == pair[1])
                plan.M[n + join][n + w] = 1
                bind.update(pair)
    if multi:
        binding_order = sorted(bind) if order is None else list(order)
        _require(sorted(binding_order) == sorted(bind), "invalid supplied WCOJ order")
        for step, v in enumerate(binding_order, 1):
            plan.U[rows[join, step]][v] = 1
    elif order is not None:
        raise ValueError("WCOJ order supplied to RPQ-only plan")
    validate_plan(layout, plan)
    return plan


def encode_program(layout, program):
    """Recover exactly the hard tables from named physical records and check them."""
    _require(
        set(program) >= {"operators", "root", "projection", "distinct"},
        "decoded program header missing",
    )
    p = blank_plan(layout)
    n = len(layout.kinds)
    rows = {item: row for row, item in enumerate(layout.u_rows)}
    seen = set()
    for record in program["operators"]:
        j = record["id"]
        _require(
            type(j) == int and 0 <= j < len(layout.slots) and j not in seen,
            "invalid slot address",
        )
        seen.add(j)
        _require(record["operator"] == layout.slots[j], "slot type mismatch")
        for i in record["components"]:
            _require(type(i) == int and 0 <= i < n, "invalid syntax address")
            p.M[n + j][i] = 1
        for d in record["inputs"]:
            _require(
                type(d) == int and 0 <= d < len(layout.slots),
                "invalid provider address",
            )
            p.M[n + j][n + d] = 1
        p.M[n + j][-1] = int(record["materialize"])
        position = []
        if record["entry"] is not None:
            position.append((0, record["entry"]))
        position.extend(enumerate(record["variable_order"], 1))
        for t, v in position:
            _require(
                (j, t) in rows and type(v) == int and 0 <= v < len(layout.ports),
                "invalid entry/binding position",
            )
            p.U[rows[j, t]][v] = 1
    import json

    check = validate_plan(layout, p)
    _require(
        json.loads(json.dumps(program)) == json.loads(json.dumps(check)),
        "supplied program metadata differs from matrix decode",
    )
    return p


def assemble(layout, instructions):
    """Write human-selected matrix cells using stable syntax and slot addresses."""
    from collections.abc import Mapping

    plan = blank_plan(layout)
    n = len(layout.kinds)
    row_id = {coord: r for r, coord in enumerate(layout.u_rows)}
    used = set()

    def indices(values, size):
        if (
            not isinstance(values, list)
            or any(type(x) is not int or not 0 <= x < size for x in values)
            or len(set(values)) != len(values)
        ):
            raise ValueError("invalid or duplicate matrix cell address")
        return values

    for item in instructions:
        if not isinstance(item, Mapping) or set(item) - {
            "slot",
            "components",
            "inputs",
            "entry",
            "order",
            "store",
        }:
            raise ValueError("unknown physical instruction field")
        j = indices([item["slot"]], len(layout.slots))[0]
        if j in used:
            raise ValueError("duplicate physical slot")
        used.add(j)
        for i in indices(item.get("components", []), n):
            plan.M[n + j][i] = 1
        for dep in indices(item.get("inputs", []), len(layout.slots)):
            plan.M[n + j][n + dep] = 1
        store = item.get("store", False)
        if type(store) is not bool:
            raise ValueError("store requires a boolean")
        plan.M[n + j][-1] = int(store)
        steps = list(enumerate(indices(item.get("order", []), len(layout.ports)), 1))
        if item.get("entry") is not None:
            steps.append((0, indices([item["entry"]], len(layout.ports))[0]))
        for t, v in steps:
            if (j, t) not in row_id:
                raise ValueError("entry or binding order incompatible with slot type")
            plan.U[row_id[j, t]][v] = 1
    validate_plan(layout, plan)
    return plan
