"""Reproducible workload generation and template-family partition manifests."""
from collections import Counter
import random
from .backend import fingerprint
from .data import template_signature
from .representation import build_layout


# Endpoints alone specify shape: repeated variables, parallel atoms, cycles,
# disconnected components, and projected-away intermediate witnesses.
SHAPES = {
    "rpq": ((0, 1),),
    "chain": ((0, 1), (1, 2), (2, 3)),
    "parallel": ((0, 1), (0, 1)),
    "fork": ((0, 1), (0, 2), (0, 3)),
    "converging": ((0, 2), (1, 2), (2, 3)),
    "cycle": ((0, 1), (1, 2), (2, 0)),
    "diamond": ((0, 1), (0, 2), (1, 3), (2, 3)),
    "diagonal": ((0, 0), (0, 1)),
    "disconnected": ((0, 1), (2, 3)),
}


def generate(meta, count, *, seed=0, max_depth=3, salt="rpq-split-1", variants=2):
    if count < 1 or not 1 <= max_depth <= 12 or variants < 1:
        raise ValueError("invalid query generation budget")
    labels = sorted(meta["label_stats"])
    if not labels:
        raise ValueError("empty edge vocabulary")
    # The query language uses identifier labels; skip keys that cannot be
    # round-tripped, and report exactly how many labels the generator could use.
    usable = []
    for label in labels:
        try:
            l = build_layout(label)
        except (ValueError, RecursionError):
            continue
        if l.kinds == ["LABEL"] and l.labels == [label]:
            usable.append(label)
    if not usable:
        raise ValueError("no usable labels in this vocabulary")
    rng = random.Random(seed)

    def regex(depth):
        if not depth or rng.random() < 0.32:
            return rng.choice(usable)
        op = rng.choice(("/", "|", "*", "+", "?"))
        left = regex(depth - 1)
        if op in ("/", "|"):
            return f"({left}{op}{regex(depth-1)})"
        return f"({left}){op}"

    seen = set()
    families = set()
    records = []
    proposals = 0
    shapes = list(SHAPES)
    while len(families) < count and proposals < max(250, count * 100):
        shape = shapes[proposals % len(shapes)]
        proposals += 1
        pairs = SHAPES[shape]
        expressions = [regex(rng.randint(1, max_depth)) for _ in pairs]
        outputs = list(range(max(v for pair in pairs for v in pair) + 1))
        if shape != "rpq":
            outputs = sorted(rng.sample(outputs, rng.randint(1, len(outputs))))
        atoms = [f"({e})(v{s},v{t})" for e, (s, t) in zip(expressions, pairs)]
        if len(outputs) >= 2 and shape != "rpq" and rng.random() < 0.2:
            a, b = rng.sample(outputs, 2)
            atoms.append(f"v{a}!=v{b}")
        head = ",".join("v" + str(v) for v in outputs)
        q = f"Q({head})=" + " AND ".join(atoms)
        base = build_layout(q)
        family = template_signature(base)
        if family in families:
            continue
        families.add(family)
        draw = int(fingerprint([salt, family])[:16], 16) % 100
        fold = "train" if draw < 70 else "validation" if draw < 85 else "test"
        for k in range(variants):
            if k:
                perm = usable[:]
                rng.shuffle(perm)
                mapping = dict(zip(usable, perm))
                # Substitute only edge-label positions, leaving connector and
                # query variable names untouched even if vocabulary overlaps.
                import re

                parts = [
                    re.sub(r"[^/|()*+?]+", lambda m: mapping[m.group()], e)
                    for e in expressions
                ]
                terms = [
                    f"({e})(v{s},v{t})" for e, (s, t) in zip(parts, pairs)
                ] + atoms[len(pairs) :]
                variant = f"Q({head})=" + " AND ".join(terms)
            else:
                variant = q
            qid = fingerprint(variant)
            if qid in seen:
                continue
            seen.add(qid)
            records.append(
                dict(
                    query=variant, query_id=qid, family=family, shape=shape, split=fold
                )
            )
    if len(families) < count:
        raise ValueError(
            f"only {len(families)} unique families found under this grammar/budget"
        )
    return dict(
        format="rpq-workload-v1",
        graph_id=meta["graph_id"],
        seed=seed,
        salt=salt,
        max_depth=max_depth,
        variants=variants,
        templates=len(families),
        usable_labels=len(usable),
        split_queries=dict(Counter(r["split"] for r in records)),
        records=records,
    )
