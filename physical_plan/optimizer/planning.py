"""Generate legal matrix assignments by composing typed query subtrees."""
import json
import random

from query_representation import compile_query
from query_representation.encoding import NODE
from physical_plan import decode_plan
from physical_plan.matrix import OPERATORS
from physical_plan.semantics import endpoints

KINDS = {v: k for k, v in NODE.items()}


class QueryTree:
    def __init__(self, query):
        self.q = query
        self.kind = [KINDS[row[0]] for row in query["node_features"]]
        self.children = []
        for row in query["structure_matrix"]:
            self.children.append(sorted((j for j, v in enumerate(row) if v), key=row.__getitem__))
        self.labels = {v: k for k, v in query["codebook"]["label_ids"].items()}

    def region(self, i):
        seen, stack = set(), [i]
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                stack.extend(self.children[node])
        return sorted(seen)


class Construction:
    def __init__(self, tree, rng, baseline, atomic, native):
        self.tree, self.rng = tree, rng
        self.baseline, self.atomic, self.native = baseline, atomic, native
        self.slots, self.edges = [], []
        self.shared = {}

    def slot(self, op, owners, output, **attrs):
        index = len(self.slots)
        self.slots.append((op, list(owners), dict(output=list(dict.fromkeys(output)), **attrs)))
        return index

    def link(self, a, b, port, **attrs):
        self.edges.append(
            {
                "from": a,
                "to": b,
                "source_port": "result",
                "target_port": port,
                "mapping": [[v, v] for v in self.slots[a][2]["output"]],
                "completion": "complete",
                "kind": "relation",
                **attrs,
            }
        )

    def materialize(self, a, key=None):
        b = self.slot(
            "MAT",
            [],
            self.slots[a][2]["output"],
            mode="full" if key is None else "keyed",
            keys=[] if key is None else [key],
        )
        self.link(a, b, "store")
        return b

    def path(self, i):
        tree, rng = self.tree, self.rng
        kind = tree.kind[i]
        ends = endpoints(tree.q, i)
        if (
            kind == "reference"
            and not (self.native or self.atomic or self.baseline)
            and ends[0] != ends[1]
            and rng.random() < 0.7
        ):
            body = tree.children[i][0]
            if body not in self.shared:
                self.shared[body] = self.materialize(self.path(body))
            j = self.slot("MAT", [i], ends, mode="full", keys=[])
            mapping = list(map(list, zip(endpoints(tree.q, body), ends)))
            self.link(self.shared[body], j, "instantiate", mapping=mapping)
            return j
        split = not (self.atomic or self.baseline or self.native) and rng.random() < 0.65
        if split and kind in ("/", "|", "*", "+"):
            parts = [self.path(c) for c in tree.children[i]]
            reverse = kind in ("*", "+") and rng.choice((False, True))
            u, v = endpoints(tree.q, tree.children[i][0])
            if reverse:
                u, v = v, u
            if rng.random() < 0.5:
                key = u if kind in ("*", "+") and rng.random() < 0.5 else None
                parts[0] = self.materialize(parts[0], key)
            if kind in ("*", "+"):
                j = self.slot(
                    "FIX", [i], ends, seed="all", direction="reverse" if reverse else "forward"
                )
                origin = ends[int(reverse)]
                self.link(
                    parts[0],
                    j,
                    "body",
                    kind="correlated_body_call",
                    request=[origin, u],
                    response=[origin, v],
                    carry=[origin],
                    body_key=u,
                )
            else:
                j = self.slot(
                    "UNION" if kind == "|" else "JOIN",
                    [i],
                    ends,
                    **({} if kind == "|" else {"implementation": "binary"})
                )
                for idx, p in enumerate(parts):
                    self.link(p, j, str(idx))
            return j
        direction = "forward" if self.baseline else rng.choice(("forward", "reverse"))
        tuning = {}
        if (
            self.native
            and not (self.atomic or self.baseline)
            and kind == "/"
            and rng.random() < 0.65
        ):
            leaves = list(tree.children[i])
            pos = 0
            while pos < len(leaves):
                child = leaves[pos]
                if tree.kind[child] == "/" and rng.random() < 0.5:
                    leaves[pos : pos + 1] = tree.children[child]
                else:
                    pos += 1
            start = rng.randrange(len(leaves))
            tuning = dict(
                segments=leaves, start_segment=start, reuse=[bool(rng.randrange(2)) for _ in leaves]
            )
            direction = "mixed" if start else "forward"
        return self.slot(
            "WALK",
            tree.region(i),
            ends,
            direction=direction,
            seed="all",
            **tuning,
            required=[],
            access="enumerate",
            path_root=i
        )

    def build(self):
        t = self.tree
        out = len(t.kind) - 1
        root = t.children[out][0]
        conditions = t.children[root] if t.kind[root] == "AND" else [root]
        filters, parts = [], []
        for i in conditions:
            if t.kind[i] in ("=", "≠"):
                filters.append(i)
            elif t.kind[i] == "node_label":
                cols = [v for v, r in enumerate(t.q["port_matrix"][i]) if r]
                parts.append(
                    self.slot(
                        "WALK",
                        [i],
                        cols,
                        direction="forward",
                        seed="all",
                        access="enumerate",
                        required=[],
                        path_root=i,
                    )
                )
            else:
                parts.append(self.path(i))
        if not parts:
            parts.append(
                self.slot(
                    "WALK", [], [], direction="forward", seed="all", access="enumerate", required=[]
                )
            )
        if not self.baseline:
            self.rng.shuffle(parts)
        if not (self.native or self.atomic or self.baseline) and len(parts) > 1:
            # Fuse adjacent atom walks before assigning later slots. Restrict this
            # rewrite to a trailing adjacent pair so existing IDs stay stable.
            a, b = parts[-2:]
            left, right = self.slots[a], self.slots[b]
            if (
                b == a + 1 == len(self.slots) - 1
                and left[0] == right[0] == "WALK"
                and all(t.kind[s[2]["path_root"]] != "node_label" for s in (left, right))
                and set(left[2]["output"]) & set(right[2]["output"])
                and self.rng.random() < 0.35
            ):
                left[1].extend(right[1])
                cfg = left[2]
                cfg["fused_roots"] = [cfg.pop("path_root"), right[2]["path_root"]]
                cfg["directions"] = [cfg["direction"], right[2]["direction"]]
                cfg["direction"] = "mixed"
                cfg["output"] = list(dict.fromkeys(cfg["output"] + right[2]["output"]))
                self.slots.pop()
                parts.pop()
        # Propagate a producer's complete binding into a neighbouring atom.
        # Shared columns travel together, preserving origin/target correlation.
        if not (self.native or self.atomic or self.baseline):
            for consumer in list(parts):
                op, _, cfg = self.slots[consumer]
                if (
                    consumer not in parts
                    or op != "WALK"
                    or "path_root" not in cfg
                    or t.kind[cfg["path_root"]] == "node_label"
                    or self.rng.random() >= 0.6
                ):
                    continue
                ends = set(cfg["output"])
                for provider in parts:
                    if provider == consumer:
                        continue
                    cols = self.slots[provider][2]["output"]
                    keys = ends.intersection(cols)
                    if not keys:
                        continue
                    cfg.update(
                        access="verify_pair" if keys == ends else "extend",
                        seed="upstream",
                        required=sorted(keys),
                        output=list(dict.fromkeys(cols + cfg["output"])),
                    )
                    self.link(provider, consumer, "bindings")
                    parts.remove(provider)
                    break
        if self.native and len(parts) > 1:
            parts = [self.materialize(p) for p in parts]
        while len(parts) > 1:
            count = len(parts) if self.native or self.baseline else self.rng.randint(2, len(parts))
            batch, parts = parts[:count], parts[count:]
            cols = sorted({v for p in batch for v in self.slots[p][2]["output"]})
            if not self.baseline:
                self.rng.shuffle(cols)
            cfg = (
                {"implementation": "binary"}
                if count == 2 and not self.native
                else {"implementation": "wcoj", "variable_order": cols}
            )
            j = self.slot("JOIN", [], cols, **cfg)
            for idx, p in enumerate(batch):
                self.link(p, j, str(idx))
            parts.insert(0, j)
        j = parts[0]
        self.slots[j][1].extend(filters + ([root] if t.kind[root] == "AND" else []) + [out])
        return assemble_bundle(t, self.slots, self.edges)


def assemble_bundle(t, slots, edges):
    """Serialize active (or idle) slots in their original matrix coordinates."""
    m, k = len(t.kind), len(slots)
    matrix = [[0] * (k + 5) for _ in range(m + k)]
    catalog = {"slots": {}, "edges": edges}
    pi = {"slots": {}, "edges": [1] * len(edges)}
    for j, slot in enumerate(slots):
        if slot is None:
            continue
        op, owners, cfg = slot
        matrix[m + j][k + OPERATORS.index(op)] = 1
        for i in owners:
            matrix[i][j] = 1
        catalog["slots"][str(j)] = {k: [v] for k, v in cfg.items()}
        pi["slots"][str(j)] = {k: [1] for k in cfg}
    for e in edges:
        matrix[m + e["from"]][e["to"]] = 1
    return dict(query=t.q, M=matrix, Pi=pi, catalog=catalog)


def decode(bundle):
    return decode_plan(bundle["query"], bundle["M"], bundle["Pi"], bundle["catalog"])


def candidates(source, limit=32, seed=0, atomic=False, native=False):
    if limit < 1:
        raise ValueError("candidate budget must be positive")
    t = QueryTree(compile_query(source, numeric=True))
    rng = random.Random(seed)
    seen = set()
    for attempt in range(limit * 8):
        bundle = Construction(t, rng, attempt == 0, atomic, native).build()
        key = json.dumps([bundle["M"], bundle["catalog"]], sort_keys=True)
        if key not in seen:
            decode(bundle)
            check_backend(bundle, native)
            seen.add(key)
            yield bundle
            if len(seen) == limit:
                return


def check_backend(bundle, native):
    """Reject submissions outside the native lowering contract before model scoring."""
    if native:
        from .curpq import lower

        lower(bundle)


def walk_root(tree, slot):
    """Recover a closed traversal subtree for both learned and hand-written plans."""
    owned = set(slot["components"])
    path = {i for i in owned if tree.kind[i] not in ("=", "≠", "OUT", "AND", "node_label")}
    roots = path - {c for i in path for c in tree.children[i]}
    if roots:
        if len(roots) != 1:
            raise ValueError("this WALK needs an explicit multi-root automaton")
        root = roots.pop()
        if not set(tree.region(root)) <= owned:
            raise ValueError("partial WALK needs explicit transition/port instructions")
    else:
        labels = [i for i in owned if tree.kind[i] == "node_label"]
        root = labels[0] if labels else None
    declared = slot["attributes"].get("path_root", root)
    if declared != root:
        raise ValueError("path_root disagrees with WALK ownership")
    return root


def fused_sequence(tree, slot):
    """Verify that the selected sequence accounts for every owned path occurrence."""
    cfg = slot["attributes"]
    ordered = cfg.get("fused_roots", [])
    if not ordered:
        return []
    if not isinstance(ordered, list) or not all(
        type(i) is int and 0 <= i < len(tree.kind) for i in ordered
    ):
        raise ValueError("invalid fused traversal roots")
    path = {
        i for i in slot["components"] if tree.kind[i] not in ("=", "≠", "OUT", "AND", "node_label")
    }
    roots = path - {c for i in path for c in tree.children[i]}
    directions = cfg.get("directions", [])
    if (
        set(ordered) != roots
        or len(ordered) != len(roots)
        or len(directions) != len(ordered)
        or any(d not in ("forward", "reverse") for d in directions)
        or any(not set(tree.region(i)) <= path for i in ordered)
    ):
        raise ValueError("fused WALK does not implement its assigned paths")
    return ordered
