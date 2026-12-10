"""Build a single adapter test corpus with executable plans and logical answer oracles."""
import json
from collections import Counter
from copy import deepcopy

from physical_plan.handoff import export_plan
from physical_plan.optimizer.planning import Construction, QueryTree, assemble_bundle, candidates
from query_representation import compile_query
from physical_plan.optimizer.reference import Graph, evaluate_path, join
from physical_plan.semantics import endpoints
from .generate import HERE


def answers(q, graph, result):
    """Evaluate logical atoms independently of the selected slots and channels."""
    t = QueryTree(q)
    body, = t.children[-1]
    atoms = t.children[body] if t.kind[body] == "AND" else [body]
    terms = q["port_columns"]
    tables = []
    for atom in atoms:
        kind = t.kind[atom]
        if kind in ("=", "≠"):
            continue
        if kind == "node_label":
            col = q["port_matrix"][atom].index(5)
            rows = [{col: n} for n in graph.labels[t.labels[q["node_features"][atom][1]]]]
        else:
            u, v = endpoints(q, atom)
            rows = [{u: a, v: b} for a, b in evaluate_path(t, atom, graph, False)
                    if u != v or a == b]
        tables.append([r for r in rows if all(terms[k]["kind"] == "variable" or
                                               terms[k]["value"] == val for k, val in r.items())])
    output = set()
    for row in join(tables):
        def value(col):
            return row.get(col, terms[col]["value"])
        if all((value(a) == value(b)) == (t.kind[i] == "=") for i, a, b in q["comparison_order"]):
            output.add(tuple(value(c) for c in result["columns"]))
    return sorted(map(list, output)) if result["mode"] == "rows" else len(output)


def features(p):
    tags = {"result." + p["result"]["mode"]}
    for op in p["operators"]:
        name, cfg = op["operator"], op["attributes"]
        tags.add(name)
        for key in ("direction", "seed", "access", "implementation", "mode"):
            if key in cfg:
                tags.add(f"{name}.{key}.{cfg[key]}")
        if cfg.get("segments"):
            tags.add("segment.start." + str(cfg["start_segment"]))
            tags.update("segment.reuse." + str(v) for v in cfg["reuse"])
        if cfg.get("fused_roots"):
            tags.add("WALK.multi_atom")
        if name == "FIX":
            tags.add("FIX.identity." + str(op["contract"]["include_identity"]))
    for e in p["channels"]:
        tags.update(("channel." + e["kind"], "completion." + e["completion"]))
        if any(a != b for a, b in e["mapping"]):
            tags.add("column_remap")
    if max(Counter(e["from"] for e in p["channels"]).values(), default=0) > 1:
        tags.add("fanout")
    tags.update("syntax." + s["kind"] for s in p["syntax"])
    return tags


def build():
    fixture = json.loads((HERE / "fixture.json").read_text())
    labels = {"Person": [0, 1, 6]}
    graph = Graph(fixture["edges"], fixture["vertices"], labels)
    cases, covered = [], set()

    def add(bundle, source, force=False, mode="rows"):
        p = export_plan(bundle, source=source, result_mode=mode)
        tags = features(p)
        if force or tags - covered:
            answer = answers(p["query_input"], graph, p["result"])
            cases.append(dict(plan=p, expected=answer, covers=sorted(tags)))
            covered.update(tags)

    for name in ("q9", "crpq"):
        b = json.loads((HERE / f"{name}.matrix.json").read_text())
        add(b, b["source"], True)
        if name == "q9":
            reverse = deepcopy(b)
            heads = reverse["catalog"]["slots"]["0"]
            heads.update(direction=["mixed"], start_segment=[1])
            add(reverse, b["source"])
        else:
            for mode in ("count_projected_distinct", "count_full_bindings"):
                add(b, b["source"], mode=mode)
    for source in (b["source"], "(a/b|c)+", "(a|b)/(a|b)", "a?/c",
                   "Q(x,x)=Person(x) AND d(x,x) AND x=0",
                   "Q()=c(0,1)", 'Q(x)=c(x,"missing")',
                   "Q(x,z)=a(x,y) AND b(w,z)"):
        for idx, bundle in enumerate(candidates(source, limit=128, seed=19)):
            add(bundle, source, force=idx == 0)
    # Correlated point-pair verification followed by a candidate/verifier join.
    source = "H=((a/b)|c)* Q(x,y)=d(x,y) AND H(x,y)"
    t = QueryTree(compile_query(source, numeric=True))
    builder = Construction(t, None, True, False, False)
    body, = t.children[-1]
    d, h = t.children[body]
    xy = list(endpoints(t.q, d))
    provider, verifier = builder.path(d), builder.path(h)
    builder.slots[verifier][2].update(seed="upstream", access="verify_pair", required=xy)
    builder.link(provider, verifier, "pairs", kind="candidate", completion="batch")
    root = builder.slot("JOIN", [body, len(t.kind)-1], xy, implementation="candidate_verify")
    builder.link(provider, root, "candidates", kind="candidate")
    builder.link(verifier, root, "verified", kind="verifier", completion="per_request")
    add(assemble_bundle(t, builder.slots, builder.edges), source, True)

    # Distinct choices that are representable but not proposed by the baseline generator.
    for source, attrs in (("Q(y)=c(0,y)", dict(seed="constant")),
                          ("Q(x)=Person(x)", dict(seed="node_label")),
                          ("a/b", dict(direction="bidirectional"))):
        bundle = next(candidates(source, limit=1))
        bundle["catalog"]["slots"]["0"].update({k:[v] for k,v in attrs.items()})
        add(bundle, source)
    for e in b["catalog"]["edges"]:
        if e["kind"] == "correlated_body_call":
            e["completion"] = "both_union_branches_done_for_request"
        if e["target_port"] == "prefix":
            e["kind"] = "index"
        if e["target_port"] == "e":
            e.update(kind="batch", completion="batch")
    add(b, b["source"])
    # Each body request binds a frontier vertex. Cache its complete response by key.
    source = "c*"
    t = QueryTree(compile_query(source, numeric=True))
    builder = Construction(t, None, True, False, False)
    closure, = t.children[-1]
    child, = t.children[closure]
    u, v = endpoints(t.q, child)
    x, y = endpoints(t.q, closure)
    walk = builder.path(child)
    builder.slots[walk][2].update(seed="frontier")
    cache = builder.materialize(walk, key=u)
    fix = builder.slot("FIX", [closure, len(t.kind)-1], [x,y], seed="all", direction="forward")
    builder.link(cache, fix, "body", kind="correlated_body_call", completion="per_key",
                 request=[x,u], response=[x,v], carry=[x], body_key=u)
    add(assemble_bundle(t, builder.slots, builder.edges), source)

    source = "Q(x,z)=c(x,y) AND a(y,z)"
    t = QueryTree(compile_query(source, numeric=True))
    builder = Construction(t, None, True, False, False)
    body, = t.children[-1]
    first, second = t.children[body]
    a, b = builder.path(first), builder.path(second)
    x, y = endpoints(t.q, first)
    _, z = endpoints(t.q, second)
    builder.slots[a][2].update(access="prefix")
    builder.slots[b][1].extend([body, len(t.kind)-1])
    builder.slots[b][2].update(access="extend", seed="upstream", required=[y], output=[x,y,z])
    builder.link(a, b, "bindings", kind="seed")
    add(assemble_bundle(t, builder.slots, builder.edges), source)
    return dict(format="rpq-adapter-conformance-v1", graph=dict(vertices=fixture["vertices"],
                edges=fixture["edges"], edge_columns=fixture["edge_columns"], labels=labels),
                coverage=sorted(covered), cases=cases)


if __name__ == "__main__":
    corpus = build()
    (HERE / "plan-space.json").write_text(json.dumps(corpus, ensure_ascii=False,
        separators=(",", ":")) + "\n", encoding="utf8")
    print(len(corpus["cases"]), corpus["coverage"])
