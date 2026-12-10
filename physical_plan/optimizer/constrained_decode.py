"""Construct a discrete plan by grammar-constrained projection of matrix logits.

Each production consumes a query subtree or combines already completed bindings.
Slot reservations leave enough space for every outstanding sibling. Slot IDs are
addresses, not an assumed execution order.
"""
from physical_plan.matrix import OPERATORS
from physical_plan.semantics import endpoints
from .matrix_space import ATTRIBUTES, IDLE
from .planning import assemble_bundle, check_backend, decode


class Projection:
    def __init__(self, tree, scores, *, atomic=False, native=False):
        self.tree, self.s = tree, scores
        self.atomic, self.native = atomic, native
        self.k = len(scores["T"])
        self.slots = [None] * self.k
        self.free = set(range(self.k))
        self.edges = []
        self.shared = {}

    def option(self, j, name):
        return ATTRIBUTES[name][
            max(range(len(ATTRIBUTES[name])), key=self.s["pi"][name][j].__getitem__)
        ]

    def preference(self, j, op, owners, providers=(), parent=None):
        t = self.s["T"][j]
        value = t[OPERATORS.index(op)] - t[IDLE]
        if owners:
            value += sum(self.s["B"][i][j] for i in owners) / len(owners)
        if providers:
            value += sum(self.s["A"][p][j] for p in providers) / len(providers)
        if parent is not None:
            value += self.s["A"][j][parent]
        return value

    def best(self, op, owners, providers=(), parent=None):
        return max((self.preference(j, op, owners, providers, parent), -j) for j in self.free)

    def allocate(self, op, owners, cols, providers=(), parent=None, **attrs):
        _, neg = self.best(op, owners, providers, parent)
        j = -neg
        self.free.remove(j)
        self.slots[j] = (op, list(owners), dict(output=list(dict.fromkeys(cols)), **attrs))
        return j

    def connect(self, a, b, port, **fields):
        cols = self.slots[a][2]["output"]
        self.edges.append(
            dict(
                {
                    "from": a,
                    "to": b,
                    "source_port": "result",
                    "target_port": port,
                    "completion": "complete",
                    "kind": "relation",
                    "mapping": [[v, v] for v in cols],
                },
                **fields
            )
        )

    def store(self, a, parent=None, key=None):
        j = self.allocate("MAT", [], self.slots[a][2]["output"], [a], parent)
        cached = key is not None and self.option(j, "mode") == "keyed"
        self.slots[j][2].update(mode="keyed" if cached else "full", keys=[key] if cached else [])
        self.connect(a, j, "store")
        return j

    def path(self, i, budget, parent=None):
        tree = self.tree
        ends = endpoints(tree.q, i)
        region = tree.region(i)
        kind = tree.kind[i]
        children = tree.children[i]
        composite = {"/": "JOIN", "|": "UNION", "*": "FIX", "+": "FIX", "reference": "MAT"}.get(
            kind
        )
        walk_score, _ = self.best("WALK", region, parent=parent)
        required = 1 + len(children)
        if kind == "reference":
            required = 1 if children[0] in self.shared else 3
        split = composite and not (self.native or self.atomic) and budget >= required
        if split and (kind != "reference" or ends[0] != ends[1]):
            split_score, _ = self.best(composite, [i], parent=parent)
            if split_score > walk_score:
                j = self.allocate(composite, [i], ends, parent=parent)
                cfg = self.slots[j][2]
                if kind == "reference":
                    body = children[0]
                    if body not in self.shared:
                        self.shared[body] = self.store(self.path(body, budget - 2), j)
                    cfg.update(mode="full", keys=[])
                    self.connect(
                        self.shared[body],
                        j,
                        "instantiate",
                        mapping=list(map(list, zip(endpoints(tree.q, body), ends))),
                    )
                    return j
                remaining = budget - 1
                if kind == "/":
                    cfg["implementation"] = "binary"
                reverse = self.option(j, "direction") == "reverse"
                for index, child in enumerate(children):
                    allowance = remaining - (len(children) - index - 1)
                    before = len(self.free)
                    child_slot = self.path(child, allowance, j)
                    used = before - len(self.free)
                    u, v = endpoints(tree.q, child)
                    if reverse:
                        u, v = v, u
                    if (
                        used < allowance
                        and self.best("MAT", [], [child_slot], j)[0] > self.s["A"][child_slot][j]
                    ):
                        child_slot = self.store(child_slot, j, u if composite == "FIX" else None)
                        used += 1
                    remaining -= used
                    if composite == "FIX":
                        origin = ends[int(reverse)]
                        cfg.update(seed="all", direction="reverse" if reverse else "forward")
                        self.connect(
                            child_slot,
                            j,
                            "body",
                            kind="correlated_body_call",
                            request=[origin, u],
                            response=[origin, v],
                            carry=[origin],
                            body_key=u,
                        )
                    else:
                        self.connect(child_slot, j, str(index))
                return j
        j = self.allocate(
            "WALK",
            region,
            ends,
            parent=parent,
            path_root=i,
            required=[],
            access="enumerate",
            seed="all",
        )
        cfg = self.slots[j][2]
        cfg["direction"] = self.option(j, "direction")
        if self.native and not self.atomic:
            segments = []
            pending = [i]
            while pending:
                node = pending.pop()
                if tree.kind[node] == "/" and self.s["segment"][j][node] > 0:
                    pending.extend(reversed(tree.children[node]))
                else:
                    segments.append(node)
            if len(segments) > 1:
                start = max(range(len(segments)), key=lambda pos: self.s["start"][j][segments[pos]])
                cfg.update(
                    segments=segments,
                    start_segment=start,
                    direction="mixed" if start else "forward",
                    reuse=[self.s["reuse"][j][sub] > 0 for sub in segments],
                )
        return j

    def combine_walks(self, parts):
        """Carry complete bindings through a connected atom or fuse two traversals."""
        if self.atomic or self.native:
            return
        while len(parts) > 1:
            moves = []
            for a in parts:
                for b in parts:
                    op, _, cfg = self.slots[b]
                    if (
                        a == b
                        or op != "WALK"
                        or cfg.get("access") != "enumerate"
                        or "path_root" not in cfg
                    ):
                        continue
                    if self.tree.kind[cfg["path_root"]] == "node_label":
                        continue
                    source = self.slots[a][2]
                    keys = set(source["output"]) & set(cfg["output"])
                    if not keys:
                        continue
                    access = "verify_pair" if keys == set(cfg["output"]) else "extend"
                    logits = self.s["pi"]["access"][b]
                    gain = (
                        self.s["A"][a][b] + logits[ATTRIBUTES["access"].index(access)] - logits[0]
                    )
                    moves.append((gain, a, b, access, sorted(keys)))
            if not moves:
                break
            gain, a, b, access, keys = max(moves)
            if gain <= 0:
                break
            source, consumer = self.slots[a], self.slots[b]
            cfg = consumer[2]
            cols = list(dict.fromkeys(source[2]["output"] + cfg["output"]))
            can_fuse = (
                source[0] == "WALK"
                and "path_root" in source[2]
                and self.tree.kind[source[2]["path_root"]] != "node_label"
                and source[2]["access"] == "enumerate"
            )
            if can_fuse and sum(self.s["B"][i][b] - self.s["B"][i][a] for i in source[1]) > 0:
                consumer[1].extend(source[1])
                cfg.update(
                    fused_roots=[source[2]["path_root"], cfg.pop("path_root")],
                    directions=[source[2]["direction"], cfg["direction"]],
                    direction="mixed",
                    output=cols,
                )
                self.slots[a] = None
                self.free.add(a)
            else:
                cfg.update(access=access, seed="upstream", required=keys, output=cols)
                self.connect(a, b, "bindings")
            parts.remove(a)

    def build(self):
        t = self.tree
        out = len(t.kind) - 1
        root = t.children[out][0]
        conditions = t.children[root] if t.kind[root] == "AND" else [root]
        filters = [i for i in conditions if t.kind[i] in ("=", "≠")]
        atoms = [i for i in conditions if i not in filters]
        reserved = int(len(atoms) > 1) + (len(atoms) if self.native and len(atoms) > 1 else 0)
        if self.k < max(1, len(atoms)) + reserved:
            raise ValueError("slot budget too small for this grammar's atom and join reservations")
        parts = []
        for pos, i in enumerate(atoms):
            budget = len(self.free) - reserved - (len(atoms) - pos - 1)
            if t.kind[i] == "node_label":
                cols = [t.q["port_matrix"][i].index(5)]
                j = self.allocate(
                    "WALK",
                    [i],
                    cols,
                    path_root=i,
                    seed="all",
                    direction="forward",
                    required=[],
                    access="enumerate",
                )
            else:
                j = self.path(i, budget)
            parts.append(j)
        if not parts:
            parts.append(
                self.allocate(
                    "WALK", [], [], seed="all", direction="forward", access="enumerate", required=[]
                )
            )
        self.combine_walks(parts)
        if self.native and len(parts) > 1:
            parts = [self.store(p) for p in parts]
        while len(parts) > 1:
            _, neg = self.best("JOIN", [root], parts)
            j = -neg
            ranked = sorted(parts, key=lambda p: self.s["A"][p][j], reverse=True)
            binary = (
                not self.native
                and self.option(j, "implementation") == "binary"
                and (len(parts) == 2 or len(self.free) >= len(parts) - 1)
            )
            batch = ranked[:2] if binary else ranked
            cols = sorted(
                {v for p in batch for v in self.slots[p][2]["output"]},
                key=lambda v: (-self.s["order"][j][v], v),
            )
            self.free.remove(j)
            cfg = dict(output=cols, implementation="binary" if binary else "wcoj")
            if not binary:
                cfg["variable_order"] = cols
            self.slots[j] = ("JOIN", [], cfg)
            for pos, p in enumerate(batch):
                self.connect(p, j, str(pos))
                parts.remove(p)
            parts.append(j)
        self.slots[parts[0]][1].extend(filters + ([root] if t.kind[root] == "AND" else []) + [out])
        bundle = assemble_bundle(t, self.slots, self.edges)
        # Retain genuine one-hot decisions for independently chosen attributes.
        # Correlated mappings and inherited schemas have one legal value.
        for key, heads in bundle["catalog"]["slots"].items():
            for field in heads.keys() & ATTRIBUTES.keys():
                selected = heads[field][0]
                options = list(ATTRIBUTES[field])
                if selected not in options:
                    options.append(selected)
                heads[field] = options
                bundle["Pi"]["slots"][key][field] = [int(v == selected) for v in options]
        plan = decode(bundle)
        check_backend(bundle, self.native)
        return bundle, plan
