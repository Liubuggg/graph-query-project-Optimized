"""Set-valued physical operators on PyTorch CPU/CUDA integer tensors."""
from dataclasses import dataclass

import torch

from physical_plan.semantics import endpoints
from .planning import QueryTree, decode, walk_root, fused_sequence


@dataclass
class Relation:
    cols: tuple
    rows: torch.Tensor

    def project(self, cols):
        cols = tuple(cols)
        data = self.rows[:, [self.cols.index(k) for k in cols]]
        if not cols:
            return Relation(cols, data[:1])
        return Relation(cols, data.unique(dim=0))

    def rename(self, cols):
        return Relation(tuple(cols), self.rows)


def natural(left, right):
    """Sort/index equal key groups; expand only matching tuple pairs."""
    a, b = left.rows, right.rows
    common = [v for v in left.cols if v in right.cols]
    extra = [v for v in right.cols if v not in left.cols]
    cols = left.cols + tuple(extra)
    if not len(a) or not len(b):
        return Relation(cols, a.new_empty((0, len(cols))))
    if common:
        ka = a[:, [left.cols.index(v) for v in common]]
        kb = b[:, [right.cols.index(v) for v in common]]
        _, keys = torch.unique(torch.cat((ka, kb)), dim=0, return_inverse=True)
        ids, order = keys[len(a) :].sort()
        lo = torch.searchsorted(ids, keys[: len(a)])
        count = torch.searchsorted(ids, keys[: len(a)], right=True) - lo
        aa = torch.arange(len(a), device=a.device).repeat_interleave(count)
        offsets = (lo - count.cumsum(0) + count).repeat_interleave(count)
        bb = order[offsets + torch.arange(len(aa), device=a.device)]
    else:
        aa = torch.arange(len(a), device=a.device).repeat_interleave(len(b))
        bb = torch.arange(len(b), device=a.device).repeat(len(a))
    return Relation(cols, torch.cat((a[aa], b[bb][:, [right.cols.index(v) for v in extra]]), 1))


def multiway(inputs, order):
    """Extend valid prefixes one column at a time by intersecting projections."""
    prefix = Relation((), inputs[0].rows.new_empty((1, 0)))
    if any(not len(t.rows) for t in inputs):
        return Relation(tuple(order), prefix.rows.new_empty((0, len(order))))
    for i, v in enumerate(order):
        for rel in inputs:
            if v in rel.cols:
                prefix = natural(prefix, rel.project([k for k in order[: i + 1] if k in rel.cols]))
    return prefix.project(order)


def difference(rows, seen):
    if not len(seen):
        return rows.unique(dim=0)
    all_rows, ids = torch.unique(torch.cat((seen, rows)), dim=0, return_inverse=True)
    keep = torch.ones(len(all_rows), dtype=torch.bool, device=rows.device)
    keep[ids[: len(seen)]] = False
    return all_rows[keep]


def chain(a, b):
    return natural(Relation((0, 1), a), Relation((1, 2), b)).project((0, 2)).rows


class TensorGraph:
    def __init__(self, graph, device):
        self.device = device
        self.values = list(graph.vertices)
        self.ids = {v: i for i, v in enumerate(self.values)}
        self.vertices = torch.arange(len(self.values), device=device)
        self.empty = self.vertices.new_empty((0, 2))
        self.edges = {
            label: self.vertices.new_tensor([(self.ids[u], self.ids[v]) for u, v in rows]).reshape(
                -1, 2
            )
            for label, rows in graph.edges.items()
        }
        self.labels = {
            label: self.vertices.new_tensor([self.ids[v] for v in nodes])
            for label, nodes in graph.labels.items()
        }

    def walk(self, t, root, seeds, reverse):
        # Construct an epsilon-NFA, allocating independent states per invocation
        # of a shared definition. The worklist carries (seed, current vertex).
        arcs = []

        def compile_state(i):
            start = len(arcs)
            arcs.extend([[], []])
            end = start + 1
            kind = t.kind[i]
            children = t.children[i]
            if kind == "label":
                arcs[start].append((t.labels[t.q["node_features"][i][1]], end))
            else:
                parts = [
                    compile_state(j)
                    for j in (children[::-1] if reverse and kind == "/" else children)
                ]
                if kind == "/":
                    (a, b), (c, d) = parts
                    arcs[start].append((None, a))
                    arcs[b].append((None, c))
                    arcs[d].append((None, end))
                else:
                    for a, b in parts:
                        arcs[start].append((None, a))
                        arcs[b].append((None, end))
                        if kind in ("*", "+"):
                            arcs[b].append((None, a))
                    if kind in ("?", "*"):
                        arcs[start].append((None, end))
            return start, end

        start, end = compile_state(root)
        reached = [self.empty for _ in arcs]
        front = {start: torch.stack((seeds, seeds), 1)}
        while front:
            next_round = {}
            for state, rows in front.items():
                delta = difference(rows, reached[state])
                if not len(delta):
                    continue
                reached[state] = torch.cat((reached[state], delta))
                for label, target in arcs[state]:
                    output = delta
                    if label is not None:
                        edges = self.edges.get(label, self.empty)
                        output = chain(delta, edges.flip([1]) if reverse else edges)
                    next_round.setdefault(target, []).append(output)
            front = {s: torch.cat(parts) for s, parts in next_round.items()}
        return reached[end].flip([1]) if reverse else reached[end]

    def execute(self, bundle):
        plan = decode(bundle)
        q = plan["query_input"]
        t = QueryTree(q)
        ops = {s["id"]: s for s in plan["operators"]}
        tables = {}
        keyed = {}
        incoming = {j: [] for j in ops}
        for edge in plan["channels"]:
            incoming[edge["to"]].append(edge)

        def literal(v):
            term = q["port_columns"][v]
            return (
                self.ids.get(term["value"], -1) if term["kind"] in ("integer", "string") else None
            )

        def pairs(cols, data):
            if cols[0] == cols[1]:
                return Relation((cols[0],), data[data[:, 0] == data[:, 1], :1])
            return Relation(tuple(cols), data)

        def evaluate(j, request=None):
            s = ops[j]
            op, cfg = s["operator"], s["attributes"]
            if cfg.get("segments"):
                raise ValueError("native WavePlan segments must execute on the cuRPQ backend")
            if op == "WALK" and (
                cfg["access"] not in ("enumerate", "extend", "verify_pair")
                or cfg["seed"] not in ("all", "upstream")
                or len(incoming[j]) > 1
            ):
                raise ValueError("unsupported tensor WALK input protocol")
            if op == "JOIN" and cfg["implementation"] not in ("wcoj", "binary"):
                raise ValueError("tensor candidate verification uses a bound WALK")
            if request is not None and request[0] not in cfg["output"]:
                request = None

            def restrict(rel):
                if request is None:
                    return rel
                col, keys = request
                return Relation(
                    rel.cols, rel.rows[torch.isin(rel.rows[:, rel.cols.index(col)], keys)]
                )

            if j in tables:
                return restrict(tables[j])
            if op == "MAT" and cfg["mode"] == "full" and request is not None:
                return restrict(evaluate(j))

            def read_edge(edge, demand):
                mapping = edge["mapping"]
                source_key = next(
                    (src for src, dst in mapping if demand and dst == demand[0]), None
                )
                upstream = (source_key, demand[1]) if source_key is not None else None
                source = evaluate(edge["from"], upstream)
                return source.project([a for a, _ in mapping]).rename([b for _, b in mapping])

            if op == "MAT" and cfg["mode"] == "keyed" and request is not None:
                key, keys = request
                if cfg["keys"] != [key]:
                    raise ValueError(
                        "keyed MAT invocation requires its declared single frontier key"
                    )
                done, cached = keyed.get(
                    j,
                    (
                        self.vertices[:0],
                        Relation(
                            tuple(cfg["output"]), self.vertices.new_empty((0, len(cfg["output"])))
                        ),
                    ),
                )
                missing = keys[~torch.isin(keys, done)].unique()
                if len(missing):
                    part = read_edge(incoming[j][0], (key, missing)).project(cfg["output"])
                    cached = Relation(cached.cols, torch.cat((cached.rows, part.rows)))
                    keyed[j] = torch.cat((done, missing)), cached
                return restrict(cached)
            inputs = [] if op == "FIX" else [read_edge(e, request) for e in incoming[j]]
            if op == "WALK":
                fused = fused_sequence(t, s)
                i = None if fused else walk_root(t, s)
                if fused:
                    rel = inputs[0] if inputs else Relation((), self.vertices.new_empty((1, 0)))
                    for atom, direction in zip(fused, cfg["directions"]):
                        uv = endpoints(q, atom)
                        # Enter at a bound endpoint when possible. Retain origin
                        # bindings while the NFA advances from distinct seed keys.
                        reverse = direction == "reverse"
                        key = uv[int(reverse)]
                        seeds = (
                            rel.project([key]).rows.flatten() if key in rel.cols else self.vertices
                        )
                        rel = natural(rel, pairs(uv, self.walk(t, atom, seeds, reverse)))
                elif i is None:
                    rel = Relation((), self.vertices.new_empty((1, 0)))
                elif t.kind[i] == "node_label":
                    col = cfg["output"][0]
                    label = t.labels[q["node_features"][i][1]]
                    rel = Relation((col,), self.labels.get(label, self.vertices[:0]).reshape(-1, 1))
                else:
                    uv = endpoints(q, i)
                    reverse = cfg["direction"] == "reverse"
                    seed_col = uv[1 if reverse else 0]
                    seeds = self.vertices
                    if request and request[0] == seed_col:
                        seeds = request[1]
                    if inputs and seed_col in inputs[0].cols:
                        seeds = inputs[0].project([seed_col]).rows.flatten()
                    data = self.walk(t, i, seeds, reverse)
                    rel = pairs(uv, data)
                    if inputs:
                        rel = natural(inputs[0], rel)
            elif op == "MAT":
                rel = Relation(inputs[0].cols, inputs[0].rows.contiguous().clone())
            elif op == "UNION":
                cols = cfg["output"]
                rel = Relation(tuple(cols), torch.cat([r.project(cols).rows for r in inputs]))
            elif op == "FIX":
                i = next(i for i in s["components"] if t.kind[i] in ("*", "+"))
                if len(incoming[j]) != 1 or cfg["seed"] != "all":
                    raise ValueError("explicit FIX seed relation requires a backend seed adapter")
                edge = incoming[j][0]
                uv = endpoints(q, t.children[i][0])
                outer = endpoints(q, i)
                rev = cfg.get("direction") == "reverse"
                u, v = uv[::-1] if rev else uv
                seeds = request[1] if request and request[0] == outer[int(rev)] else self.vertices
                delta = torch.stack((seeds, seeds), 1)
                reached = delta if t.kind[i] == "*" else self.empty
                while len(delta):
                    body = read_edge(edge, (u, delta[:, 1].unique())).project([u, v])
                    delta = difference(chain(delta, body.rows), reached)
                    reached = torch.cat((reached, delta))
                rel = pairs(outer, reached.flip([1]) if rev else reached)
            elif cfg["implementation"] == "wcoj":
                rel = multiway(inputs, cfg["variable_order"])
            else:
                rel = natural(*inputs)
            for k in rel.cols:
                value = literal(k)
                if value is not None:
                    rel = Relation(rel.cols, rel.rows[rel.rows[:, rel.cols.index(k)] == value])
            for i in s["filters"]:
                if t.kind[i] == "node_label":
                    col = q["port_matrix"][i].index(5)
                    label = t.labels[q["node_features"][i][1]]
                    labels = self.labels.get(label, self.vertices[:0])
                    if col in rel.cols:
                        rel = Relation(
                            rel.cols, rel.rows[torch.isin(rel.rows[:, rel.cols.index(col)], labels)]
                        )
                    elif literal(col) not in labels:
                        rel = Relation(rel.cols, rel.rows[:0])
                    continue
                _, a, b = next(x for x in q["comparison_order"] if x[0] == i)

                def operand(v):
                    term = q["port_columns"][v]
                    if term["kind"] in ("integer", "string"):
                        return literal(v)
                    return rel.rows[:, rel.cols.index(v)]

                # Distinct constants absent from the graph still compare by value.
                if literal(a) is not None and literal(b) is not None:
                    equal = q["port_columns"][a] == q["port_columns"][b]
                    if equal != (t.kind[i] == "="):
                        rel = Relation(rel.cols, rel.rows[:0])
                else:
                    keep = (operand(a) == operand(b)) == (t.kind[i] == "=")
                    rel = Relation(rel.cols, rel.rows[keep])
            result = restrict(rel.project(cfg["output"]))
            if request is None:
                tables[j] = result
            return result

        rows = evaluate(plan["root"]).project(plan["projection"]).rows.cpu().tolist()
        return {tuple(self.values[i] for i in row) for row in rows}
